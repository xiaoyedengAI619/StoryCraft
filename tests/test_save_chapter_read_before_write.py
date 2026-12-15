"""AI 整章重写通道（save_chapter）的"先读后写"（Codex 2026-09 遗留项）。

不变量：**目标章节已有正文时，没有（或过期的）版本指纹就不许写**。
`update_chapter_content` / `apply_chapter_patch` 早就有这条协议，`save_chapter` 没有，
于是 AI 一次整章重写就能盖掉编辑器刚保存的稿子。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.core.read_budget import chapter_revision
from app.tools.execute_tools import save_chapter
from app.tools.query_tools import set_services
from app.tools.results import parse_receipt

EXISTING = "编辑器刚保存的正文"


def _generator(existing):
    gen = SimpleNamespace(
        get_chapter_by_number=AsyncMock(return_value=existing),
        upsert_chapter=AsyncMock(return_value="chapter_x"),
    )
    return gen


async def _run(gen, **kwargs):
    set_services({"chapter_generator": gen})
    try:
        return await save_chapter.ainvoke({
            "project_id": "p", "chapter_number": 3, "title": "第 3 章",
            "content": "AI 想写的新正文", **kwargs,
        })
    finally:
        set_services({})


async def test_zero_count_cannot_bypass_existing_text():
    gen = _generator({"chapter_number": 3, "word_count": 0, "content": EXISTING})
    assert parse_receipt(await _run(gen)).status == "error"
    gen.upsert_chapter.assert_not_awaited()


async def test_existing_chapter_without_revision_is_refused():
    """已有正文 + 没带指纹 → 拒绝写入，并把当前指纹回给模型让它先读。"""
    gen = _generator({"chapter_number": 3, "word_count": 9, "content": EXISTING})

    text = await _run(gen)

    receipt = parse_receipt(text)
    assert receipt is not None and receipt.status == "error", text
    assert "已有正文" in receipt.message and "expected_revision" in receipt.message
    assert receipt.data.get("expected_revision") == chapter_revision(EXISTING)
    gen.upsert_chapter.assert_not_awaited()


async def test_stale_revision_is_refused():
    """指纹对不上（读之后又被改过）→ 拒绝写入。"""
    gen = _generator({"chapter_number": 3, "word_count": 9, "content": EXISTING})

    text = await _run(gen, expected_revision="过期的指纹")

    receipt = parse_receipt(text)
    assert receipt is not None and receipt.status == "error", text
    assert "又被改过" in receipt.message
    gen.upsert_chapter.assert_not_awaited()


async def test_matching_revision_saves():
    """指纹正确 → 正常保存（保护不能变成"AI 永远写不进去"）。"""
    gen = _generator({"chapter_number": 3, "word_count": 9, "content": EXISTING})

    text = await _run(gen, expected_revision=chapter_revision(EXISTING))

    assert "已保存" in text and "错误" not in text, text
    gen.upsert_chapter.assert_awaited_once()


async def test_new_chapter_needs_no_revision():
    """全新章节（没有正文）不需要基准，照常保存。"""
    gen = _generator({"chapter_number": 3, "word_count": 0, "content": ""})

    text = await _run(gen)

    assert "已保存" in text, text
    gen.upsert_chapter.assert_awaited_once()


# ── 落库那一刻的基准（写前检查与落库之间的窗口）──


def _save_kwargs(gen):
    return gen.upsert_chapter.await_args.kwargs if gen.upsert_chapter.await_args else {}


async def test_save_carries_base_into_store():
    """写前检查通过不算完：基准必须一起进落库，由存储层在同一事务里再校验一次。

    只做"写前检查"的话，检查与落库之间（生成正文可能要几分钟）别人写进来的新稿
    会被整章盖掉——这个窗口光靠调用方比对指纹挡不住。
    """
    gen = _generator({"chapter_number": 3, "word_count": 9, "content": EXISTING})

    await _run(gen, expected_revision=chapter_revision(EXISTING))

    kwargs = _save_kwargs(gen)
    assert kwargs.get("expected_revision") == chapter_revision(EXISTING)
    assert kwargs.get("expect_new") is False


async def test_new_chapter_save_requires_still_absent():
    """"读到不存在"也要传下去：落库时若已被创建，存储层拒绝覆盖别人新建的正文。"""
    gen = _generator({"chapter_number": 3, "word_count": 0, "content": ""})

    await _run(gen)

    assert _save_kwargs(gen).get("expect_new") is False, "空占位章已存在，不该要求「必须不存在」"


async def test_save_carries_expect_new_when_chapter_missing():
    gen = _generator(None)

    await _run(gen)

    kwargs = _save_kwargs(gen)
    assert kwargs.get("expect_new") is True, "章节当时不存在，落库时必须仍然不存在"
    assert kwargs.get("expected_revision") is None
