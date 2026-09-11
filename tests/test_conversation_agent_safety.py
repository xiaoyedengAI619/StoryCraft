"""对话 Agent 高危问题回归测试（权限分级 / 恢复前置校验 / 章纲前置 / 失败不当成功 / 持久化）。

每条都对应一次真实审计发现，注释里写明"以前怎么错的"。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.plan_execute import _plan_requires_approval, request_approval_node


# ── 权限分级：确认与否必须由工具注册表决定，不能信模型自报 ──

def test_l2_tool_requires_approval_even_if_model_claims_l1():
    """模型把 L2 写工具标成 permission_level=1 时，仍必须走确认。"""
    plan = [
        {"step": 1, "tool": "update_character", "permission_level": 1, "description": "改角色"},
    ]
    needs, guarded = _plan_requires_approval(plan)
    assert needs is True
    assert any("update_character" in item for item in guarded)


def test_pure_l1_plan_is_auto_approved():
    plan = [
        {"step": 1, "tool": "get_outline", "permission_level": 1},
        {"step": 2, "tool": "query_character", "permission_level": 1},
    ]
    needs, guarded = _plan_requires_approval(plan)
    assert needs is False and guarded == []


def test_l3_tool_also_guarded():
    plan = [{"step": 1, "tool": "delete_chapter", "permission_level": 1}]
    needs, guarded = _plan_requires_approval(plan)
    assert needs is True
    assert any("delete_chapter" in item for item in guarded)


async def test_request_approval_interrupts_for_l2(monkeypatch):
    """含 L2 工具时必须真的 interrupt（而不是直接返回自动批准）。"""
    called = {}

    def fake_interrupt(payload):
        called["payload"] = payload
        return {"approved": True}

    monkeypatch.setattr("app.core.plan_execute.interrupt", fake_interrupt)
    result = await request_approval_node({
        "plan": [{"step": 1, "tool": "update_world_setting", "permission_level": 1}],
    })
    assert "payload" in called
    assert result["user_approved"] is True


async def test_request_approval_skips_interrupt_for_l1(monkeypatch):
    def boom(payload):  # pragma: no cover - 不该被调用
        raise AssertionError("全 L1 计划不应 interrupt")

    monkeypatch.setattr("app.core.plan_execute.interrupt", boom)
    result = await request_approval_node({
        "plan": [{"step": 1, "tool": "get_outline", "permission_level": 1}],
    })
    assert result == {"user_approved": True, "needs_user_approval": False}


# ── 恢复前置校验：没有挂起 interrupt 时不能"恢复"（否则整图重跑＝重复执行）──

async def test_resume_without_interrupt_is_refused():
    from app.agents.conversation import ConversationAgent

    agent = ConversationAgent(None)
    graph = SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[])),
        ainvoke=AsyncMock(side_effect=AssertionError("不应触发重跑")),
    )
    agent.set_graph(graph)
    response = await agent.resume_with_approval("p", session_id="s")

    assert response.message.metadata["execution_status"] == "failed"
    assert "没有待确认的计划" in response.message.content
    graph.ainvoke.assert_not_awaited()


async def test_resume_stream_without_interrupt_yields_error():
    from app.agents.conversation import ConversationAgent

    agent = ConversationAgent(None)
    agent.set_graph(SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[])),
        astream=lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应重跑")),
    ))
    events = [event async for event in agent.resume_with_approval_stream("p", session_id="s")]
    assert events and events[0]["type"] == "error"
    assert "没有待确认的计划" in events[0]["data"]["message"]


async def test_resume_with_interrupt_proceeds():
    from app.agents.conversation import ConversationAgent

    agent = ConversationAgent(None)
    graph = SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(
            tasks=[SimpleNamespace(interrupts=[object()])],
        )),
        ainvoke=AsyncMock(return_value={"final_response": "已执行", "plan": [{"status": "completed"}]}),
    )
    agent.set_graph(graph)
    response = await agent.resume_with_approval("p", session_id="s")

    graph.ainvoke.assert_awaited_once()
    assert response.message.metadata["execution_status"] == "executed"


# ── 取消/失败的措辞不能是"执行完成。" ──

async def test_cancelled_resume_reports_cancelled(monkeypatch):
    from app.agents.conversation import ConversationAgent

    agent = ConversationAgent(None)
    agent.set_graph(SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[SimpleNamespace(interrupts=[object()])])),
        astream=None,
    ))

    async def fake_astream(*args, **kwargs):
        yield {"request_approval": {"user_approved": False}}

    agent._graph.astream = fake_astream
    events = [e async for e in agent.resume_with_approval_stream("p", approved=False, session_id="s")]
    result = [e for e in events if e["type"] == "result"][-1]
    assert result["data"]["execution_status"] == "cancelled"
    assert "已取消" in result["data"]["content"]


# ── 工具用字符串表达失败时不能算"步骤完成" ──

def test_tool_error_strings_are_detected():
    from app.core.react_executor import _looks_like_tool_error

    # 服务未注入 / 显式错误：无论工具级别都算失败
    assert _looks_like_tool_error("get_outline", "错误：entity_manager 未注入")
    assert _looks_like_tool_error("get_outline", "错误：没有要更新的字段")
    # 写操作返回失败/未找到算失败
    assert _looks_like_tool_error("update_character", "未找到角色 '墨笑'")
    assert _looks_like_tool_error("save_chapter", "保存失败: 磁盘已满")
    # 查询类工具的"未找到"是正常结果，不能误判
    assert not _looks_like_tool_error("query_character", "未找到角色 '墨笑'")
    assert not _looks_like_tool_error("get_outline", "主题: 契约与代价")


async def test_execute_single_tool_marks_error_status(monkeypatch):
    from app.core import react_executor as mod

    fake_tool = SimpleNamespace(ainvoke=AsyncMock(return_value="错误：chapter_generator 未注入"))
    monkeypatch.setattr(mod, "get_tool", lambda name: fake_tool)
    from app.tools.query_tools import set_services

    set_services({})
    try:
        executor = mod.ReActExecutor.__new__(mod.ReActExecutor)
        result = await executor._execute_single_tool("p", {"tool": "save_chapter", "permission_level": 2})
    finally:
        set_services({})
    assert result["status"] == "error"


# ── 章纲前置：对话路径也必须遵守"大纲即法律" ──

async def test_generate_chapter_content_requires_outline():
    from app.tools.execute_tools import generate_chapter_content
    from app.tools.query_tools import set_services

    class FakeQuery:
        def filter_by(self, **kwargs):
            return self
        def first(self):
            return SimpleNamespace(chapter_outline=None)

    class FakeSession:
        def query(self, *args, **kwargs):
            return FakeQuery()
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    db = SimpleNamespace(get_session=lambda: FakeSession())
    set_services({
        "db": db,
        # 与真实对象一致地带上 context_agent（这里给 None，避免真的去调模型）
        "chapter_generator": SimpleNamespace(upsert_chapter=AsyncMock(), context_agent=None),
        "llm_client": SimpleNamespace(chat=AsyncMock(side_effect=AssertionError("无章纲时不应调用模型"))),
    })
    try:
        result = await generate_chapter_content.ainvoke({
            "project_id": "p", "chapter_number": 12, "genre": "玄幻",
        })
    finally:
        set_services({})
    assert "还没有章纲" in result
    assert "generate_chapter_outline" in result


# ── 会话持久化：历史不能被"删了重写最后 N 条"抹掉 ──

def test_session_save_keeps_earlier_messages():
    from app.api import conversation_routes as routes
    from app.pydantic_models.conversation_models import ConversationSession, Message

    stored = []

    class FakeMsgRow:
        def __init__(self, role, content, timestamp, metadata_):
            self.role = role
            self.content = content
            self.timestamp = timestamp
            self.metadata_ = metadata_

    class FakeRow:
        def __init__(self):
            self.messages = []
            self.title = ""
            self.novel_context = {}
            self.updated_at = None

    class FakeQuery:
        def __init__(self, row):
            self.row = row
        def filter_by(self, **kwargs):
            return self
        def first(self):
            return self.row
        def all(self):
            return list(self.row.messages)
        def delete(self):
            raise AssertionError("不应删除历史消息")

    class FakeSession:
        def __init__(self, row):
            self.row = row
        def query(self, model, *args):
            return FakeQuery(self.row)
        def add(self, obj):
            stored.append(obj)
        def commit(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    row = FakeRow()

    class FakeDB:
        def get_session(self):
            return FakeSession(row)

    session = ConversationSession(session_id="s1", project_id="p1", title="t")
    session.messages = [
        Message(role="user", content=f"第{i}轮提问") for i in range(1, 60)
    ]

    old = routes._db_mgr
    routes._db_mgr = FakeDB()
    try:
        routes._save_session(session)
    finally:
        routes._db_mgr = old

    assert len(row.messages) == 59, "60 轮会话不应只写最后 50 条"


def test_set_db_manager_triggers_load(monkeypatch):
    """注入 DB 后必须立刻重新加载会话（否则库里会话永远读不出来）。"""
    from app.api import conversation_routes as routes

    calls = []
    monkeypatch.setattr(routes, "_load_sessions", lambda: calls.append(1))
    routes.set_db_manager(object())
    assert calls == [1]
