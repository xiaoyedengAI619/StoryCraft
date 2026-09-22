"""补丁式改写的回归测试。

背景：让模型"整章重写"时，输出一旦被 max_tokens 截断就会丢掉后半段
（线上事故：5562 字 → 3658 字、结尾断在半句话中间）。补丁方式只让模型输出
被改动的部分，服务端负责落地，结构上不可能截断。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.tools.patch_tools import apply_chapter_patch, apply_edit_blocks, parse_edit_blocks
from app.tools.query_tools import set_services
from app.tools.registry import TOOL_REGISTRY, get_level
from app.core.read_budget import chapter_revision

ORIGINAL = "第一段落，窗外下着雨。\n\n第二段落，墨笑看着窗外。\n\n第三段落，他笑了一下。\n"


def _patch(search: str, replace: str) -> str:
    return f"<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


def _chapter_generator(content: str = ORIGINAL):
    gen = SimpleNamespace()
    gen.get_chapter_by_number = AsyncMock(return_value={
        "chapter_id": "chapter_1",
        "chapter_number": 1,
        "title": "第 1 章",
        "word_count": len(content),
        "content": content,
        "status": "completed",
    })
    gen.update_chapter = AsyncMock(
        side_effect=lambda chapter_id, content, **kw: {"chapter_id": chapter_id, "word_count": len(content)}
    )
    return gen


def test_parse_multiple_blocks_and_code_fence():
    edits = "```\n" + _patch("A", "a") + _patch("B", "b") + "```\n"
    blocks = parse_edit_blocks(edits)
    assert blocks == [("A", "a"), ("B", "b")]


def test_apply_blocks_in_order_and_deletion():
    text, notes = apply_edit_blocks("甲乙丙", [("甲", "A"), ("丙", "")])
    assert text == "A乙"
    assert len(notes) == 2


def test_apply_blocks_rejects_missing_search():
    text, notes = apply_edit_blocks("甲乙丙", [("不存在", "X")])
    assert text is None
    assert "找不到" in notes[0]


def test_apply_blocks_rejects_ambiguous_search():
    text, notes = apply_edit_blocks("同上，同上。", [("同上", "X")])
    assert text is None
    assert "2 次" in notes[0]


def test_apply_blocks_second_block_sees_first_result():
    """第二块匹配的是第一块改完之后的文本。"""
    text, _ = apply_edit_blocks("甲乙", [("甲", "丙"), ("丙乙", "好")])
    assert text == "好"


async def test_patch_applies_and_saves():
    gen = _chapter_generator()
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p",
            "chapter_number": 1,
            "edits": _patch("窗外下着雨。", "窗外正下着瓢泼大雨，雷声压在屋顶上。"),
            "expected_revision": chapter_revision(ORIGINAL),
        })
    finally:
        set_services({})
    assert "补丁应用结果" in result and "已保存" in result
    saved = gen.update_chapter.await_args.kwargs["content"]
    assert "瓢泼大雨" in saved
    assert "第二段落" in saved and "第三段落" in saved  # 未改动部分原样保留


async def test_patch_rejects_when_search_missing():
    gen = _chapter_generator()
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p",
            "chapter_number": 1,
            "edits": _patch("正文里根本没有这句", "X"),
        })
    finally:
        set_services({})
    assert "已拒绝应用补丁" in result
    gen.update_chapter.assert_not_awaited()  # 正文一个字都没动


async def test_patch_rejects_ambiguous_search():
    gen = _chapter_generator("同样是雨。\n\n同样是雨。\n")
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p",
            "chapter_number": 1,
            "edits": _patch("同样是雨。", "X"),
        })
    finally:
        set_services({})
    assert "已拒绝应用补丁" in result and "次" in result
    gen.update_chapter.assert_not_awaited()


async def test_patch_dry_run_does_not_save():
    gen = _chapter_generator()
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p",
            "chapter_number": 1,
            "edits": _patch("第三段落", "第四段落"),
            "dry_run": True,
        })
    finally:
        set_services({})
    assert "未保存" in result
    gen.update_chapter.assert_not_awaited()


async def test_patch_rejects_when_content_shrinks_a_lot():
    """补丁路径也必须拒绝大幅删减。"""
    gen = _chapter_generator("正文" * 500)
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p",
            "chapter_number": 1,
            "edits": _patch("正文" * 500, "短"),
        })
    finally:
        set_services({})
    assert "已拒绝保存" in result
    gen.update_chapter.assert_not_awaited()


@pytest.mark.parametrize("tail", ["<<<<<<< SEARCH\nC\n=======\nD", "<<<<<<< SEARCH\n<<<<<<< SEARCH", "=======", ">>>>>>> REPLACE"])
def test_malformed_patch_rejects_entire_document(tail):
    with pytest.raises(ValueError):
        parse_edit_blocks(_patch("A", "B") + tail)


def test_overlapping_matches_are_ambiguous():
    content, notes = apply_edit_blocks("aaaa", [("aaa", "b")])
    assert content is None
    assert "无法确定" in notes[0]


async def test_patch_requires_read_revision_before_save():
    gen = _chapter_generator()
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p", "chapter_number": 1,
            "edits": _patch("第三段落", "第四段落"),
        })
    finally:
        set_services({})
    assert "expected_revision" in result
    gen.update_chapter.assert_not_awaited()


async def test_incomplete_trailing_block_never_saves_first_block():
    gen = _chapter_generator()
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p", "chapter_number": 1,
            "edits": _patch("第三段落", "第四段落") + "<<<<<<< SEARCH\n第一段落\n=======\n",
            "expected_revision": chapter_revision(ORIGINAL),
        })
    finally:
        set_services({})
    assert "已拒绝" in result
    gen.update_chapter.assert_not_awaited()


async def test_multiline_save_failure_keeps_explicit_status():
    from app.core.react_executor import _looks_like_tool_error
    from app.tools.results import parse_receipt

    gen = _chapter_generator()
    gen.update_chapter.side_effect = RuntimeError("数据库连接失败\n连接已关闭")
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p", "chapter_number": 1,
            "edits": _patch("第三段落", "第四段落"),
            "expected_revision": chapter_revision(ORIGINAL),
        })
    finally:
        set_services({})
    # 多行异常文本不能让"失败"状态丢失：现在由机器回执承载状态，展示文字仍以失败开头
    receipt = parse_receipt(result)
    assert receipt is not None and receipt.status == "error"
    assert receipt.message.startswith("保存失败:")
    assert "连接已关闭" in receipt.message
    assert _looks_like_tool_error("apply_chapter_patch", result)


async def test_patch_reports_unparsable_input():
    gen = _chapter_generator()
    set_services({"chapter_generator": gen})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p",
            "chapter_number": 1,
            "edits": "把第二段改得更有画面感",
        })
    finally:
        set_services({})
    assert "未解析到任何编辑块" in result
    gen.update_chapter.assert_not_awaited()


def test_patch_tool_registered_at_level_2():
    assert "apply_chapter_patch" in TOOL_REGISTRY
    assert get_level("apply_chapter_patch") == 2
