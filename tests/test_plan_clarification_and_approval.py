"""计划消歧与审批可见性的回归测试。

线上工单：用户说"帮我修改一下正文，感觉有点不连贯"（没指定章节）
→ 规划器猜中空的第 11 章（0 字占位章）→ 审批卡片只显示"对相关章节做局部改写"，
用户看不出目标是哪一章。这套测试锁住三层：进度上下文 / 审批卡片参数 / 空章拒绝。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import plan_execute
from app.tools.query_tools import set_services


def _chapter_generator(chapters):
    """chapters: {章节号: 正文}"""
    gen = SimpleNamespace()

    async def list_chapters(project_id):
        return [
            {"chapter_number": n, "title": f"第 {n} 章", "word_count": len(c)}
            for n, c in sorted(chapters.items())
        ]

    async def get_chapter_by_number(project_id, number):
        content = chapters.get(number)
        if content is None:
            return None
        return {
            "chapter_id": f"chapter_{number}", "chapter_number": number,
            "title": f"第 {number} 章", "word_count": len(content), "content": content,
        }

    gen.list_chapters = AsyncMock(side_effect=list_chapters)
    gen.get_chapter_by_number = AsyncMock(side_effect=get_chapter_by_number)
    return gen


def test_describe_step_args_renders_targets():
    assert plan_execute.describe_step_args({"chapter_number": 11}) == "第 11 章"
    assert plan_execute.describe_step_args({"character_name": "墨笑", "chapter_number": 3}) == "第 3 章｜角色 墨笑"
    assert plan_execute.describe_step_args(None) == ""
    assert plan_execute.describe_step_args({"project_id": "p"}) == ""


async def test_approval_card_shows_target_parameters(monkeypatch):
    """审批卡片必须显示目标章节，否则用户看不出改错章。"""
    captured = {}
    monkeypatch.setattr(plan_execute, "interrupt", lambda payload: captured.update(payload) or {"approved": True})

    state = {"plan": [{
        "step": 1, "tool": "apply_chapter_patch", "description": "对相关章节做局部改写",
        "args": {"chapter_number": 11}, "permission_level": 2, "status": "pending",
    }]}
    result = await plan_execute.request_approval_node(state)

    assert captured["plan"][0]["arg_hint"] == "第 11 章"
    assert any("第 11 章" in line for line in captured["summary"]), captured["summary"]
    assert result["user_approved"] is True


async def test_progress_hint_includes_current_chapter():
    """规划器要能看到"用户当前在看第几章"——这是"改正文"没指明章节时的消歧依据。"""
    hint = await plan_execute._project_progress_hint({
        "current_chapter": 1,
        "novel_context": {"recent_chapters": [{"number": 1, "word_count": 3650}]},
    })
    assert "用户当前正在查看: 第 1 章" in hint
    assert "第1章(3650字)" in hint


async def test_progress_hint_marks_empty_placeholders():
    set_services({"chapter_generator": _chapter_generator({1: "正文", 11: ""})})
    try:
        hint = await plan_execute._project_progress_hint({"project_id": "p"})
    finally:
        set_services({})
    assert "已有正文的章节: 第1章" in hint
    assert "空占位章（没有正文，不能作为修改目标）: 第11章" in hint


@pytest.mark.parametrize("tool", ["apply_chapter_patch", "update_chapter_content"])
async def test_plan_targeting_empty_chapter_is_rejected(tool):
    """正文修改指向空占位章 → 计划被拒（而不是让工具跑完再报错）。"""
    set_services({"chapter_generator": _chapter_generator({1: "正文正文", 11: ""})})
    try:
        result = await plan_execute.validate_plan_node({
            "project_id": "p", "plan_retry_count": 0,
            "user_message": "帮我改一下第 11 章",
            "plan": [{
                "step": 1, "tool": tool, "description": "局部改写",
                "args": {"chapter_number": 11}, "permission_level": 2,
            }],
        })
    finally:
        set_services({})
    assert result["plan_valid"] is False
    assert "没有正文" in result["plan_rejection_reason"]


async def test_plan_targeting_written_chapter_passes():
    set_services({"chapter_generator": _chapter_generator({1: "正文正文"})})
    try:
        result = await plan_execute.validate_plan_node({
            "project_id": "p", "plan_retry_count": 0,
            "user_message": "帮我改一下第 1 章的正文",
            "plan": [{
                "step": 1, "tool": "apply_chapter_patch", "description": "局部改写",
                "args": {"chapter_number": 1}, "permission_level": 2,
            }],
        })
    finally:
        set_services({})
    assert result["plan_valid"] is True
    assert not result.get("clarification_needed")


# ── 没指名章节 → 必须先反问（不能替他挑）──


def _write_plan(chapter_number: int = 1) -> list[dict]:
    return [{
        "step": 1, "tool": "apply_chapter_patch", "description": "局部改写正文",
        "args": {"project_id": "p", "chapter_number": chapter_number},
        "permission_level": 2, "status": "pending",
    }]


async def test_unnamed_chapter_write_becomes_clarification():
    """线上事故的正面测试：用户说"帮我修改一些正文"，模型想动第 1 章 → 换成一步反问。"""
    set_services({"chapter_generator": _chapter_generator({1: "正文正文", 7: "", 11: ""})})
    try:
        result = await plan_execute.validate_plan_node({
            "project_id": "p", "plan_retry_count": 0,
            "user_message": "你好，可以帮我修改一些正文吗，感觉有点不连贯",
            "current_chapter": 11,
            "plan": _write_plan(1),
        })
    finally:
        set_services({})

    assert result["plan_valid"] is True
    assert result["clarification_needed"] is True
    plan = result["plan"]
    assert len(plan) == 1 and plan[0]["tool"] == "get_project_status"
    description = plan[0]["description"]
    assert "请你确认要修改哪一章" in description
    # 反问里要带上"你在看的那一章"和可选项，用户才好回答
    assert "第 11 章" in description
    assert "已有正文的章节: 第1章" in description
    assert "空占位章" in description


async def test_unnamed_write_keeps_plan_when_user_said_all_chapters():
    set_services({"chapter_generator": _chapter_generator({1: "正文正文"})})
    try:
        result = await plan_execute.validate_plan_node({
            "project_id": "p", "plan_retry_count": 0,
            "user_message": "把所有章节的正文都润色一遍",
            "plan": _write_plan(1),
        })
    finally:
        set_services({})
    assert not result.get("clarification_needed")


@pytest.mark.parametrize("message", [
    "帮我改一下第3章的正文", "帮我改一下第 3 章", "帮我改一下第三章", "改一下 @3章 的正文",
])
async def test_named_chapter_is_not_asked_again(message):
    set_services({"chapter_generator": _chapter_generator({1: "正文正文", 3: "第3章正文"})})
    try:
        result = await plan_execute.validate_plan_node({
            "project_id": "p", "plan_retry_count": 0,
            "user_message": message, "plan": _write_plan(3),
        })
    finally:
        set_services({})
    assert result["plan_valid"] is True
    assert not result.get("clarification_needed"), message


async def test_previous_plan_chapter_counts_as_explicit():
    """用户接着说"继续"时不该再问一遍：上一轮已经在改某一章了。"""
    set_services({"chapter_generator": _chapter_generator({1: "正文正文"})})
    try:
        result = await plan_execute.validate_plan_node({
            "project_id": "p", "plan_retry_count": 0,
            "user_message": "继续", "plan": _write_plan(1),
            "previous_plan": _write_plan(1),
        })
    finally:
        set_services({})
    assert not result.get("clarification_needed")


async def test_read_only_plan_without_chapter_is_not_asked():
    """纯查询（比如"看看现在写了多少字"）不需要问章节。"""
    set_services({"chapter_generator": _chapter_generator({1: "正文正文"})})
    try:
        result = await plan_execute.validate_plan_node({
            "project_id": "p", "plan_retry_count": 0,
            "user_message": "看看现在项目进度", "current_chapter": 1,
            "plan": [{"step": 1, "tool": "get_project_status", "description": "看进度",
                      "args": {"project_id": "p"}, "permission_level": 1}],
        })
    finally:
        set_services({})
    assert not result.get("clarification_needed")


async def test_clarification_is_reported_as_no_change(monkeypatch):
    """反问这一轮必须说清"什么都没改"，不能让用户以为改完了。"""
    class _LLM:
        class lc_model:
            @staticmethod
            async def ainvoke(messages):
                return SimpleNamespace(content="已经帮你确认好了。")

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: _LLM)
    result = await plan_execute.aggregate_response_node({
        "plan": [{"step": 1, "tool": "get_project_status",
                  "description": "请你确认要修改哪一章", "status": "completed", "result": "进度"}],
        "clarification_needed": True,
    })
    assert "没有修改任何内容" in result["final_response"]
