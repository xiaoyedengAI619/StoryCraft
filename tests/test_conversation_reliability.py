"""对话检查点、确认边界与会话隔离回归测试。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import StateGraph, END
from langgraph.types import interrupt, Command
from typing import TypedDict

from app.core import plan_execute
from app.agents.conversation import ConversationAgent
from app.pydantic_models.conversation_models import TaskProposal


class ApprovalState(TypedDict, total=False):
    answer: bool


async def test_checkpoint_can_resume_after_reopening(monkeypatch):
    with TemporaryDirectory(prefix="sc_checkpoint_") as directory:
        path = Path(directory) / "checkpoints.db"
        monkeypatch.setenv("CHECKPOINT_DB_PATH", str(path))
        monkeypatch.setenv("CHROMA_PATH", str(Path(directory) / "chroma"))
        graph = StateGraph(ApprovalState)
        graph.add_node("approval", lambda state: {"answer": interrupt("确认？")})
        graph.set_entry_point("approval")
        graph.add_edge("approval", END)
        config = {"configurable": {"thread_id": "session-a"}}
        async with plan_execute.get_checkpointer() as saver:
            result = await graph.compile(checkpointer=saver).ainvoke({}, config)
            assert "__interrupt__" in result
        async with plan_execute.get_checkpointer() as saver:
            compiled = graph.compile(checkpointer=saver)
            assert not (await compiled.aget_state({"configurable": {"thread_id": "session-b"}})).values
            result = await compiled.ainvoke(Command(resume=True), config)
            assert result["answer"] is True
        with pytest.raises(ValueError):
            await saver.conn.execute("SELECT 1")


async def test_chat_prompt_exposes_real_project_id(monkeypatch):
    """讨论路径必须把真实 project_id 交给模型。

    否则模型只能拿"书名"去填工具的 project_id 参数，工具回执变成
    "项目 <书名> 暂无章节"，模型再把这句回执原样当回答交给用户（线上真实工单）。
    """
    captured = {}

    class _Agent:
        async def ainvoke(self, payload):
            captured["messages"] = payload["messages"]
            return {"messages": [AIMessage(content="你好，有什么可以帮你的？")]}

    class _Executor:
        def _build_agent(self, permission_level=1, **kwargs):
            captured["scope"] = {"permission_level": permission_level, **kwargs}
            return _Agent()

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: _Executor())

    result = await plan_execute.chat_reply_node({
        "user_message": "你好",
        "project_id": "proj_e4650a35",
        "novel_context": {"title": "作为恶人也要拯救世界", "genre": "都市"},
        "messages": [],
    })

    system_prompt = captured["messages"][0][1]
    assert "proj_e4650a35" in system_prompt, "模型拿不到真实 ID 就只能编参数"
    assert "寒暄" in system_prompt, "寒暄不应触发查询工具"
    # 讨论路径也要把项目范围交给守卫：否则模型用猜的 ID 会查到**其他真实项目**的数据
    assert captured["scope"].get("project_id") == "proj_e4650a35"
    assert result["final_response"] == "你好，有什么可以帮你的？"


@pytest.mark.parametrize("message,approved", [("确认", True), ("取消执行", False), ("不要执行", False)])
async def test_confirmation_keeps_session_and_does_not_accept_rejection(message, approved):
    agent = ConversationAgent(None)
    agent.set_graph(SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[SimpleNamespace(interrupts=[True])], values={})),
        ainvoke=AsyncMock(return_value={"final_response": "已处理"}),
    ))
    await agent.chat_via_graph("project-a", message, novel_context={"title": "书名"}, session_id="session-a")
    command, config = agent._graph.ainvoke.call_args.args
    assert command.resume == {"approved": approved}
    assert config["configurable"]["thread_id"] == "session-a"


async def test_ambiguous_confirmation_does_not_execute():
    agent = ConversationAgent(None)
    agent.set_graph(SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(
            tasks=[SimpleNamespace(interrupts=[True])],
            values={"plan": [{"description": "改写正文"}]},
        )),
        ainvoke=AsyncMock(return_value={"final_response": "已处理"}),
    ))
    await agent.chat_via_graph("project-a", "可以先解释再执行吗", novel_context={"title": "书名"}, session_id="session-a")
    agent._graph.ainvoke.assert_not_called()


async def test_graph_chat_accepts_tuple_history_from_route():
    agent = ConversationAgent(None)
    graph = SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[])),
        ainvoke=AsyncMock(return_value={"final_response": "回答", "plan": []}),
    )
    agent.set_graph(graph)

    response = await agent.chat_via_graph(
        "p", "继续", history=[("system", "早期摘要"), ("user", "上一问")],
        novel_context={"title": "书名"}, session_id="s", intent="discuss",
    )

    assert response.message.content == "回答"
    graph_input = graph.ainvoke.await_args.args[0]
    assert graph_input["messages"] == [("system", "早期摘要"), ("user", "上一问")]


async def test_graph_chat_preserves_summary_outside_regular_history_window():
    agent = ConversationAgent(None)
    graph = SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[])),
        ainvoke=AsyncMock(return_value={"final_response": "回答", "plan": []}),
    )
    agent.set_graph(graph)
    history = [("system", "早期摘要")] + [
        ("user" if index % 2 == 0 else "assistant", f"消息{index}")
        for index in range(12)
    ]

    await agent.chat_via_graph(
        "p", "继续", history=history,
        novel_context={"title": "书名"}, session_id="s", intent="discuss",
    )

    graph_input = graph.ainvoke.await_args.args[0]
    assert graph_input["messages"][0] == ("system", "早期摘要")
    assert graph_input["messages"][1:] == history[-10:]


async def test_chat_reply_uses_history_and_full_project_constraints(monkeypatch):
    from app.core import react_executor
    monkeypatch.setattr(react_executor, "get_react_executor", lambda: None)
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="回答"))))
    monkeypatch.setattr(plan_execute, "_plan_llm", llm)
    await plan_execute.chat_reply_node({
        "project_id": "p", "user_message": "他为什么这样做？",
        "messages": [("user", "主角叫阿青"), ("assistant", "已记住")],
        "novel_context": {"project_constraints": "总纲" * 1000 + "禁止复活"},
    })
    messages = llm.lc_model.ainvoke.call_args.args[0]
    assert "禁止复活" in messages[0][1]
    assert ("user", "主角叫阿青") in messages


async def test_new_turn_does_not_reuse_failed_plan(monkeypatch):
    monkeypatch.setattr(plan_execute, "chat_reply_node", AsyncMock(return_value={"final_response": "回答"}))
    graph = plan_execute.build_conversation_graph()
    config = {"configurable": {"thread_id": "turn-reset"}}
    await graph.aupdate_state(config, {"plan": [{"status": "error"}], "current_step": 8, "user_approved": True, "plan_retry_count": 2})
    result = await graph.ainvoke({"user_message": "你好", "project_id": "p", "messages": []}, config)
    assert result["plan"] == []
    assert result["current_step"] == 0
    assert result["user_approved"] is None


async def test_confirm_consumes_pending_proposal():
    agent = ConversationAgent(None)
    agent.set_graph(SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[SimpleNamespace(interrupts=[True])], values={})),
        ainvoke=AsyncMock(return_value={"final_response": "已完成", "plan": [{"status": "completed"}]}),
    ))
    proposal = TaskProposal(intent="request_generation", title="写作", description="写第1章")
    await agent.chat_via_graph("p", "确认", novel_context={"title": "书名"}, session_id="s", pending_proposals=[proposal])
    assert proposal.status == "executed"


async def test_failed_resume_reports_failed_execution():
    agent = ConversationAgent(None)
    agent.set_graph(SimpleNamespace(ainvoke=AsyncMock(side_effect=ValueError("模型不可用"))))
    result = await agent.resume_with_approval("p", session_id="s")
    assert result.message.metadata["execution_status"] == "failed"


async def test_plan_rejection_does_not_overwrite_session_history():
    """计划校验失败不能往 state["messages"] 里写——它没有归约器，会覆盖本轮会话历史。

    回归背景：validate_plan_node 曾返回 "messages"，而 messages 的 operator.add 已被移除
    （避免跨轮累加），于是重试失败后走到 chat_reply 的分支只剩那条提示、丢掉上下文。
    """
    out = await plan_execute.validate_plan_node({
        "plan": [{"tool": "不存在的工具", "permission_level": 1}],
        "plan_retry_count": 0,
        "messages": [("user", "历史消息")],
    })
    assert "messages" not in out
    assert "不存在" in out["plan_rejection_reason"]


async def test_chat_reply_surfaces_plan_rejection_reason(monkeypatch):
    from app.core import react_executor

    monkeypatch.setattr(react_executor, "get_react_executor", lambda: None)
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="回答"))))
    monkeypatch.setattr(plan_execute, "_plan_llm", llm)
    await plan_execute.chat_reply_node({
        "project_id": "p",
        "user_message": "那现在怎么办",
        "messages": [],
        "novel_context": {},
        "plan_rejection_reason": "计划校验失败: Step 1: 工具 'x' 不存在",
    })
    system_prompt = llm.lc_model.ainvoke.call_args.args[0][0][1]
    assert "工具 'x' 不存在" in system_prompt


async def test_stream_chat_uses_session_id_and_history_once(monkeypatch):
    from app.api import conversation_routes as routes
    from app.pydantic_models.conversation_models import ConversationSession, ChatRequest, Message
    session = ConversationSession(session_id="s", project_id="p", messages=[Message(role="user", content="历史消息")])
    monkeypatch.setattr(routes, "_sessions", {"s": session})
    monkeypatch.setattr(routes, "_save_session", lambda session: None)
    captured = []
    async def stream(graph_input, config, **kwargs):
        captured.append((graph_input, config))
        yield {"chat_reply": {"final_response": "回答"}}
    agent = ConversationAgent(None)
    agent.assemble_context = AsyncMock(return_value={"title": "书名", "project_constraints": "最新总纲"})
    agent.classify_intent = AsyncMock(return_value=SimpleNamespace(intent="discuss", confidence=1))
    agent.set_graph(SimpleNamespace(astream=stream, aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[]))))
    response = await routes.send_message_stream("s", ChatRequest(message="新问题"), agent)
    events = [event async for event in response.body_iterator]
    assert events
    graph_input, config = captured[0]
    assert config["configurable"]["thread_id"] == "s"
    assert graph_input["messages"] == [("user", "历史消息")]
    assert graph_input["novel_context"]["project_constraints"] == "最新总纲"
