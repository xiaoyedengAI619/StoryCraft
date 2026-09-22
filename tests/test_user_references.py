"""@ 引用上下文（@第3章 / @角色名）的解析与注入回归测试。

线上背景：用户说"修改正文"没指明章节 → 规划器猜中空的第 11 章。
@ 引用让"改哪一章/哪个角色"变成显式信息，并且**找不到时必须能说出来**。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import plan_execute
from app.core.user_references import (
    format_reference_block,
    parse_references,
    resolve_references,
)
from app.tools.query_tools import set_services


@pytest.mark.parametrize("message,chapters,entities", [
    ("把 @第3章 的开头改得更有画面感", [3], []),
    ("@第 3 章 有点拖沓", [3], []),
    ("@3章 和 @第5章 都太长了", [3, 5], []),
    ("让 @墨笑 说句话", [], ["墨笑"]),
    ("@第2章 里 @墨笑 的反应不对", [2], ["墨笑"]),
    ("普通消息没有引用", [], []),
])
def test_parse_references(message, chapters, entities):
    assert parse_references(message) == (chapters, entities)


def _chapter_generator(chapters):
    gen = SimpleNamespace()

    async def get_chapter_by_number(project_id, number):
        content = chapters.get(number)
        if content is None:
            return None
        return {"chapter_id": f"c{number}", "chapter_number": number,
                "title": f"第 {number} 章", "word_count": len(content), "content": content}

    async def list_chapters(project_id):
        return [{"chapter_number": n, "title": f"第 {n} 章", "word_count": len(c)}
                for n, c in sorted(chapters.items())]

    gen.get_chapter_by_number = AsyncMock(side_effect=get_chapter_by_number)
    gen.list_chapters = AsyncMock(side_effect=list_chapters)
    return gen


async def test_resolve_chapter_reference():
    set_services({"chapter_generator": _chapter_generator({3: "第三章正文内容"})})
    try:
        result = await resolve_references("把 @第3章 改一下", "p")
    finally:
        set_services({})
    assert [c["number"] for c in result["chapters"]] == [3]
    assert result["chapters"][0]["empty"] is False
    assert "第三章正文内容" in result["chapters"][0]["excerpt"]
    assert "第 3 章「第 3 章」" in result["prompt_block"]
    assert result["missing"] == []


async def test_resolve_marks_empty_chapter():
    set_services({"chapter_generator": _chapter_generator({11: ""})})
    try:
        result = await resolve_references("@第11章 帮我改改", "p")
    finally:
        set_services({})
    assert result["chapters"][0]["empty"] is True
    assert "正文为空" in result["prompt_block"]


async def test_resolve_reports_missing_with_existing_chapters():
    """找不到时必须能说出来，并给出真实存在的章节，方便改正引用。"""
    set_services({"chapter_generator": _chapter_generator({1: "正文"})})
    try:
        result = await resolve_references("@第9章 改一下", "p")
    finally:
        set_services({})
    assert result["chapters"] == []
    assert len(result["missing"]) == 1
    assert "第 9 章" in result["missing"][0] and "现有章节: 第1章" in result["missing"][0]
    assert "没有找到" in result["prompt_block"]


async def test_resolve_entity_reference():
    manager = SimpleNamespace(find_entity_by_name=AsyncMock(return_value=SimpleNamespace(
        name="墨笑", entity_type="character", description="主角，总是挂着笑",
    )))
    set_services({"entity_manager": manager})
    try:
        result = await resolve_references("@墨笑 这段写得不像他", "p")
    finally:
        set_services({})
    assert result["entities"][0]["name"] == "墨笑"
    assert "主角，总是挂着笑" in result["prompt_block"]


async def test_no_reference_returns_empty_block():
    result = await resolve_references("随便聊聊", "p")
    assert result["prompt_block"] == ""
    assert result["missing"] == []


def test_format_block_states_explicit_precedence():
    block = format_reference_block({"chapters": [], "entities": [], "missing": ["@张三（实体不存在）"]})
    assert "显式引用" in block and "不要自行替换" in block


def test_missing_notice_is_deterministic():
    """引用没找到时要有确定性提示（不靠模型转述）。"""
    from app.core.user_references import missing_notice

    notice = missing_notice({"user_references": {"missing": ["第 9 章（不存在；现有章节: 第1章）"]}})
    assert "没有找到" in notice and "第 9 章" in notice
    assert missing_notice({"user_references": {"missing": []}}) == ""
    assert missing_notice(None) == ""


async def test_chat_reply_prepends_missing_reference_notice(monkeypatch):
    class _Agent:
        async def ainvoke(self, payload):
            from langchain_core.messages import AIMessage

            return {"messages": [AIMessage(content="好的，我来处理。")]}

    class _Executor:
        def _build_agent(self, permission_level=1, **kwargs):
            return _Agent()

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: _Executor())
    result = await plan_execute.chat_reply_node({
        "user_message": "把 @第9章 改一下",
        "project_id": "p",
        "novel_context": {"user_references": {"missing": ["第 9 章（不存在）"]}},
        "messages": [],
    })
    assert result["final_response"].startswith("⚠️ 你引用的以下内容没有找到")
    assert "第 9 章" in result["final_response"]


async def test_planner_prompt_includes_reference(monkeypatch):
    """引用必须进规划器的提示词——它是"改哪一章"的硬约束。"""
    captured = {}

    class _Structured:
        async def ainvoke(self, messages):
            captured["messages"] = messages
            raise RuntimeError("stop here")  # 只需拿到提示词

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: SimpleNamespace(
        lc_model=SimpleNamespace(with_structured_output=lambda schema: _Structured())
    ))

    state = {
        "intent": "request_generation", "user_message": "把 @第3章 改一下",
        "project_id": "p", "plan_rejection_reason": "",
        "novel_context": {"user_references": {"prompt_block": "用户本轮**显式引用**了以下内容：第 3 章"}},
    }
    try:
        await plan_execute.make_plan_node(state)
    except Exception:
        pass
    user_message = captured["messages"][-1][1]
    assert "第 3 章" in user_message and "显式引用" in user_message
