"""读取要给全文、保存要拦"被截断的短稿"——丢稿问题的回归测试。

线上真实工单：5562 字的第 1 章被改写后只剩 3658 字，结尾断在半句话中间。
两个成因：① 读取工具把正文砍到 3000/1500/300 字，模型只看见前半段就照着重写；
② 落库前没有任何长度校验，半截稿静默覆盖原文。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.read_budget import pack_full_chapters, chapter_revision
from app.tools.execute_tools import update_chapter_content
from app.tools.query_tools import (
    get_chapter_detail,
    query_previous_chapters,
    set_services,
)

LONG = "正文" * 3000  # 6000 字


def _chapter_generator(chapters):
    """chapters: {章节号: (标题, 正文)}——只实现本用例用到的方法。"""
    gen = SimpleNamespace()

    async def list_chapters(project_id):
        return [
            {"chapter_number": n, "title": t, "word_count": len(c)}
            for n, (t, c) in sorted(chapters.items())
        ]

    async def get_chapter_by_number(project_id, number):
        title, content = chapters[number]
        return {
            "chapter_number": number,
            "title": title,
            "word_count": len(content),
            "content": content,
            "status": "completed",
            "chapter_id": f"chapter_{number}",
        }

    async def update_chapter(chapter_id, content, **kwargs):
        return {"chapter_id": chapter_id, "word_count": len(content)}

    gen.list_chapters = AsyncMock(side_effect=list_chapters)
    gen.get_chapter_by_number = AsyncMock(side_effect=get_chapter_by_number)
    gen.update_chapter = AsyncMock(side_effect=update_chapter)
    return gen


async def test_get_chapter_detail_returns_full_text():
    """改写前读原文必须拿到全文，不能再砍到 3000 字。"""
    set_services({"chapter_generator": _chapter_generator({1: ("第 1 章", LONG)})})
    try:
        text = await get_chapter_detail.ainvoke({"project_id": "p", "chapter_number": 1})
    finally:
        set_services({})
    assert LONG in text
    assert "已截断" not in text


async def test_get_chapter_detail_preview_is_explicit():
    """显式要预览时才截断，且必须标注省略了多少。"""
    set_services({"chapter_generator": _chapter_generator({1: ("第 1 章", LONG)})})
    try:
        text = await get_chapter_detail.ainvoke(
            {"project_id": "p", "chapter_number": 1, "max_chars": 100}
        )
    finally:
        set_services({})
    assert "已截断" in text and "max_chars=0" in text
    assert LONG not in text


def test_pack_full_chapters_never_splits_a_chapter():
    """预算不足时整章丢弃，绝不从章节中间切一刀（切掉的正是剧情结尾）。"""
    items = [(n, f"第 {n} 章", "乙" * 1000) for n in (1, 2, 3)]
    text, omitted, used = pack_full_chapters(items, budget_chars=2500)
    assert omitted == [3]
    assert text.count("乙" * 1000) == 2
    assert used < 2500


async def test_multi_chapter_full_read_reports_omissions(monkeypatch):
    """一次读多章时超预算要显式说明省略了哪些章，而不是每章砍一半。"""
    monkeypatch.setenv("CHAPTER_READ_BUDGET_CHARS", "8000")
    chapters = {n: (f"第 {n} 章", "甲" * 3000) for n in range(1, 6)}
    set_services({"chapter_generator": _chapter_generator(chapters)})
    try:
        text = await query_previous_chapters.ainvoke(
            {"project_id": "p", "chapter_range": "1-5"}
        )
    finally:
        set_services({})
    assert "整章" in text
    assert "省略" in text and "3、4、5" in text
    assert text.count("甲" * 3000) == 2  # 8000 字预算装得下 2 章整章


async def test_update_chapter_content_rejects_shrunk_rewrite():
    """新稿明显变短时拒绝保存（而不是静默覆盖原文）。"""
    gen = _chapter_generator({1: ("第 1 章", "原" * 6000)})
    set_services({"chapter_generator": gen})
    try:
        refusal = await update_chapter_content.ainvoke(
            {"project_id": "p", "chapter_number": 1, "content": "新" * 2000}
        )
    finally:
        set_services({})
    assert "已拒绝保存" in refusal
    assert "6000" in refusal and "2000" in refusal
    gen.update_chapter.assert_not_awaited()


async def test_model_cannot_authorize_shrink():
    """模型自行传 allow_shrink=true 不能跳过保护。"""
    gen = _chapter_generator({1: ("第 1 章", "原" * 6000)})
    set_services({"chapter_generator": gen})
    try:
        result = await update_chapter_content.ainvoke({
            "project_id": "p",
            "chapter_number": 1,
            "content": "新" * 2000,
            "allow_shrink": True,
        })
    finally:
        set_services({})
    assert "已拒绝保存" in result
    gen.update_chapter.assert_not_awaited()


async def test_normal_edit_still_saves():
    """正常增删（没有大幅变短）不该被护栏拦住。"""
    gen = _chapter_generator({1: ("第 1 章", "原" * 3000)})
    set_services({"chapter_generator": gen})
    try:
        result = await update_chapter_content.ainvoke(
            {"project_id": "p", "chapter_number": 1, "content": "新" * 2500, "expected_revision": chapter_revision("原" * 3000)}
        )
    finally:
        set_services({})
    assert "已更新" in result


def test_first_oversized_chapter_is_omitted():
    text, omitted, used = pack_full_chapters([(1, "长章", "甲" * 100)], 20)
    assert (text, omitted, used) == ("", [1], 0)


def test_budget_includes_separators():
    items = [(1, "甲", "正文"), (2, "乙", "正文")]
    text, _, used = pack_full_chapters(items, 100)
    assert used == len(text)
    limited, omitted, used = pack_full_chapters(items, len(text) - 1)
    assert omitted == [2]
    assert used == len(limited)
