"""空占位章与"工具回执被当成回答"的回归测试。

线上工单：用户说"帮我修改正文，感觉有点不连贯"（没指定章节）→ 计划选中了空的第 11 章
（status=writing、0 字）→ 模型读到"没内容可改"后没有形成结论 →
`chat_reply_node` 的兜底把**最后一条消息（工具回执）**原样当回答发给了用户：

    第 11 章「第 11 章」
    状态: writing | 字数: 0
    版本指纹 expected_revision: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
    ---
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.core.react_executor import ReActExecutor
from app.tools.execute_tools import update_chapter_content
from app.tools.patch_tools import apply_chapter_patch
from app.tools.query_tools import get_chapter_detail, set_services
from app.tools.results import parse_receipt

EMPTY_RECEIPT = (
    "第 11 章「第 11 章」\n"
    "状态: writing | 字数: 0\n"
    "版本指纹 expected_revision: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855\n"
    "---\n"
)


def _empty_chapter_generator():
    gen = SimpleNamespace()
    gen.get_chapter_by_number = AsyncMock(return_value={
        "chapter_id": "chapter_empty",
        "chapter_number": 11,
        "title": "第 11 章",
        "word_count": 0,
        "content": "",
        "status": "writing",
    })
    gen.update_chapter = AsyncMock(return_value={"word_count": 0})
    return gen


async def test_chapter_detail_marks_empty_body():
    set_services({"chapter_generator": _empty_chapter_generator()})
    try:
        result = await get_chapter_detail.ainvoke({"project_id": "p", "chapter_number": 11})
    finally:
        set_services({})
    assert "正文为空（0 字）" in result
    assert "请先在写作区生成" in result


async def test_patch_refuses_empty_chapter():
    set_services({"chapter_generator": _empty_chapter_generator()})
    try:
        result = await apply_chapter_patch.ainvoke({
            "project_id": "p", "chapter_number": 11,
            "edits": "<<<<<<< SEARCH\n某句\n=======\n新句\n>>>>>>> REPLACE",
            "expected_revision": "deadbeef",
        })
    finally:
        set_services({})
    receipt = parse_receipt(result)
    assert receipt is not None and receipt.status == "error"
    assert "还没有正文" in receipt.message


async def test_update_content_refuses_empty_chapter():
    set_services({"chapter_generator": _empty_chapter_generator()})
    try:
        result = await update_chapter_content.ainvoke({
            "project_id": "p", "chapter_number": 11,
            "content": "全新正文", "expected_revision": "deadbeef",
        })
    finally:
        set_services({})
    receipt = parse_receipt(result)
    assert receipt is not None and receipt.status == "error"
    assert "还没有正文" in receipt.message


async def test_chat_reply_never_echoes_tool_receipt(monkeypatch):
    """模型只调工具、没给结论时，兜底不能把工具回执当回答。"""
    from app.core import plan_execute

    class _Agent:
        async def ainvoke(self, payload):
            return {"messages": [
                AIMessage(content="", tool_calls=[{"id": "t1", "name": "get_chapter_detail", "args": {}}]),
                ToolMessage(content=EMPTY_RECEIPT, tool_call_id="t1"),
            ]}

    class _Executor:
        def _build_agent(self, permission_level=1, **kwargs):
            return _Agent()

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: _Executor())

    result = await plan_execute.chat_reply_node({
        "user_message": "帮我修改一下正文",
        "project_id": "proj_x",
        "novel_context": {"title": "某书"},
        "messages": [],
    })

    reply = result["final_response"]
    assert "没能给出结论" in reply, "没有文字结论时必须明说，而不是复述回执"
    assert not reply.strip().startswith("第 11 章「第 11 章」"), "回执原文不能成为回答"
    assert "版本指纹" not in reply


async def test_react_step_marks_observation_as_no_conclusion():
    """步骤同样：模型只调工具没结论时，不能把回执当步骤结果。"""
    messages = [
        AIMessage(content="", tool_calls=[{"id": "t1", "name": "get_chapter_detail", "args": {}}]),
        ToolMessage(content=EMPTY_RECEIPT, tool_call_id="t1"),
    ]
    executor = ReActExecutor(None)
    executor._build_agent = lambda *args, **kwargs: SimpleNamespace(
        ainvoke=AsyncMock(return_value={"messages": messages})
    )
    result = await executor._execute_with_react("p", {"tool": "get_chapter_detail", "permission_level": 1}, "")
    assert "模型未给出结论" in result["result"]
    assert "版本指纹" not in result["result"] or "模型未给出结论" in result["result"]
