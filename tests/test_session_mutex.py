"""会话互斥：同一会话同一时刻只跑一轮（Codex 遗留项"会话互斥"）。

不变量：
1. 第二轮在同会话执行中时被明确拒绝（不排队、不静默并行）；
2. 一轮结束后（正常/报错/断开）立刻能发下一条——不能把会话锁死；
3. 不同会话互不影响；
4. 路由层真的接了这个闸：`/chat/stream` 在一轮进行中返回 409。
"""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import conversation_routes
from app.core import turn_control


@pytest.fixture(autouse=True)
def _reset():
    for sid in ("s1", "s2", "s3"):
        turn_control.end_turn(sid)
    yield
    for sid in ("s1", "s2", "s3"):
        turn_control.end_turn(sid)


def test_second_worker_cannot_enter_same_session(monkeypatch):
    import tempfile
    from pathlib import Path
    from filelock import FileLock
    from fastapi import HTTPException
    with tempfile.TemporaryDirectory(dir="data") as tmp:
        monkeypatch.setattr(conversation_routes, "_db_mgr", SimpleNamespace(db_path=str(Path(tmp)/"story.db")))
        conversation_routes._require_turn("s1")
        try:
            locks = list(Path(tmp).rglob("*.lock"))
            assert len(locks) == 1
            from filelock import Timeout
            with pytest.raises(Timeout):
                with FileLock(locks[0], timeout=0):
                    pass
        finally:
            turn_control.end_turn("s1")
        with FileLock(locks[0], timeout=0):
            with pytest.raises(HTTPException) as exc:
                conversation_routes._require_turn("s1")
            assert exc.value.status_code == 409
        conversation_routes._require_turn("s1")
        turn_control.end_turn("s1")


async def test_resume_exception_never_replays_directly(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    _client_with_session()
    agent = _FakeAgent()
    agent._graph = SimpleNamespace(aget_state=AsyncMock(return_value=SimpleNamespace(
        tasks=[SimpleNamespace(interrupts=["确认"])])))
    agent.resume_with_approval = AsyncMock(side_effect=RuntimeError("写完断流"))
    agent.execute_task = AsyncMock(return_value={"status":"executed"})
    monkeypatch.setattr(conversation_routes, "_save_session", lambda s: None)
    try:
        with pytest.raises(HTTPException):
            await conversation_routes.execute_task("s3", "t1", None, agent)
        agent.execute_task.assert_not_awaited()
    finally:
        conversation_routes._sessions.pop("s3", None)


async def test_task_receipt_survives_lost_response(monkeypatch):
    from unittest.mock import AsyncMock
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db.models import Base
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(conversation_routes, "_db_mgr", SimpleNamespace(
        get_session=sessionmaker(bind=engine).begin))
    monkeypatch.setattr(conversation_routes, "_save_session", lambda s: None)
    agent = _FakeAgent()
    agent.execute_task = AsyncMock(return_value={"status":"executed","message":"已完成"})
    try:
        _client_with_session()
        first = await conversation_routes.execute_task("s3", "t1", None, agent)
        _client_with_session()
        assert await conversation_routes.execute_task("s3", "t1", None, agent) == first
        assert conversation_routes._sessions["s3"].task_proposals[0].status == "executed"
        from fastapi import HTTPException
        req = conversation_routes.ExecuteTaskRequest(params={"chapter": 99})
        with pytest.raises(HTTPException) as exc:
            await conversation_routes.execute_task("s3", "t1", req, agent)
        assert exc.value.status_code == 409
        agent.execute_task.assert_awaited_once()
    finally:
        conversation_routes._sessions.pop("s3", None)
        engine.dispose()


async def test_task_retry_hashes_effective_params_including_proposal(monkeypatch):
    """提案自带参数也参与哈希：先带相同参数执行、再不带参重试，应返回同一回执。"""
    from unittest.mock import AsyncMock
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db.models import Base
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(conversation_routes, "_db_mgr", SimpleNamespace(
        get_session=sessionmaker(bind=engine).begin))
    monkeypatch.setattr(conversation_routes, "_save_session", lambda s: None)
    agent = _FakeAgent()
    agent.execute_task = AsyncMock(return_value={"status": "executed", "message": "已完成"})
    try:
        _client_with_session()
        conversation_routes._sessions["s3"].task_proposals[0].params = {"chapter": 1}
        req = conversation_routes.ExecuteTaskRequest(params={"chapter": 1})
        first = await conversation_routes.execute_task("s3", "t1", req, agent)
        assert await conversation_routes.execute_task("s3", "t1", None, agent) == first
        agent.execute_task.assert_awaited_once()
    finally:
        conversation_routes._sessions.pop("s3", None)
        engine.dispose()


async def test_unknown_result_blocks_replay(monkeypatch):
    from fastapi import HTTPException
    from unittest.mock import AsyncMock
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db.models import Base
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(conversation_routes, "_db_mgr", SimpleNamespace(
        get_session=sessionmaker(bind=engine).begin))
    agent = _FakeAgent()
    agent.execute_task = AsyncMock(side_effect=RuntimeError("写入后断开"))
    try:
        for code in (500, 409):
            _client_with_session()
            with pytest.raises(HTTPException) as exc:
                await conversation_routes.execute_task("s3", "t1", None, agent)
            assert exc.value.status_code == code
        agent.execute_task.assert_awaited_once()
    finally:
        conversation_routes._sessions.pop("s3", None)
        engine.dispose()


def test_same_session_cannot_start_two_turns():
    assert turn_control.begin_turn("s1") is True
    assert turn_control.begin_turn("s1") is False       # 第二轮被拒
    assert turn_control.is_turn_active("s1") is True

    # 不同会话互不影响
    assert turn_control.begin_turn("s2") is True


def test_ending_a_turn_releases_the_session():
    assert turn_control.begin_turn("s1") is True
    turn_control.end_turn("s1")

    assert turn_control.is_turn_active("s1") is False
    assert turn_control.begin_turn("s1") is True        # 不会被锁死


def test_begin_turn_without_session_id_is_always_allowed():
    """没有会话 ID（例如内部调用）不该被这个闸挡住。"""
    assert turn_control.begin_turn("") is True
    assert turn_control.begin_turn("") is True


def test_stream_route_rejects_concurrent_turn():
    """路由层：一轮进行中再发 /chat/stream → 409，并提示可以先停止。"""
    app = FastAPI()
    app.state.conversation_agent = SimpleNamespace(_graph=None)   # 只测互斥闸，不跑真图
    app.include_router(conversation_routes.router)                # router 自带前缀
    client = TestClient(app)

    from app.pydantic_models.conversation_models import ConversationSession

    conversation_routes._sessions["s3"] = ConversationSession(
        session_id="s3", project_id="p", title="t"
    )
    try:
        turn_control.begin_turn("s3")                   # 模拟"上一轮还在跑"
        resp = client.post("/api/v1/conversations/s3/chat/stream", json={"message": "你好"})
        assert resp.status_code == 409, resp.text
        assert "还在执行中" in resp.json()["detail"]

        # 上一轮结束 → 这个会话立刻可以再用（不会锁死）
        turn_control.end_turn("s3")
        assert turn_control.begin_turn("s3") is True
    finally:
        conversation_routes._sessions.pop("s3", None)


# ── 其余执行入口也必须过同一道互斥闸（Codex 2026-09 遗留项"执行入口只有 stream 有锁"）──

class _FakeAgent:
    """只做形状替身：路由只用到这些属性/方法。"""
    _graph = None

    async def chat_via_graph(self, **kwargs):
        from app.pydantic_models.conversation_models import ChatResponse, Message
        return ChatResponse(session_id="", message=Message(role="agent", content="ok"))

    async def resume_with_approval(self, **kwargs):
        from app.pydantic_models.conversation_models import ChatResponse, Message
        return ChatResponse(session_id="", message=Message(role="agent", content="resumed"))

    async def resume_with_approval_stream(self, **kwargs):
        yield {"type": "result", "data": {"content": "resumed", "execution_status": "executed"}}

    async def execute_task(self, **kwargs):
        return {"status": "executed"}


def _client_with_session(session_id="s3"):
    from app.pydantic_models.conversation_models import ConversationSession, TaskProposal

    app = FastAPI()
    app.state.conversation_agent = _FakeAgent()
    app.include_router(conversation_routes.router)
    session = ConversationSession(session_id=session_id, project_id="p", title="t")
    # 给一个待执行的提案：并发拦截要发生在"提案校验通过之后"，否则 404 会先出来
    session.task_proposals.append(
        TaskProposal(task_id="t1", intent="modify_setting", title="x", description="y")
    )
    conversation_routes._sessions[session_id] = session
    return TestClient(app)


async def test_result_is_saved_before_client_disconnect(monkeypatch):
    saved = []
    monkeypatch.setattr(conversation_routes, "_save_session", lambda s: saved.append(s.messages[-1].content))
    _client_with_session()
    try:
        response = await conversation_routes.resume_graph_stream("s3", _FakeAgent(), True)
        event = await anext(response.body_iterator)
        await response.body_iterator.aclose()
        assert "resumed" in event
        assert saved == ["resumed"]
        assert conversation_routes._sessions["s3"].task_proposals[0].status == "executed"
        assert not turn_control.is_turn_active("s3")
    finally:
        conversation_routes._sessions.pop("s3", None)


async def test_disconnect_before_stream_start_releases_turn():
    from starlette.requests import ClientDisconnect
    from unittest.mock import AsyncMock
    _client_with_session()
    try:
        response = await conversation_routes.resume_graph_stream("s3", _FakeAgent(), True)
        with pytest.raises((OSError, ClientDisconnect)):
            await response({"type": "http", "asgi": {"spec_version": "2.4"}},
                           AsyncMock(), AsyncMock(side_effect=OSError("连接已关闭")))
        assert not turn_control.is_turn_active("s3")
    finally:
        conversation_routes._sessions.pop("s3", None)


def test_all_execution_entries_reject_concurrent_turn(monkeypatch):
    """`/chat`、`/resume`、`/resume/stream`、`/tasks/{id}/execute` 在会话执行中也必须 409。

    只有 `/chat/stream` 上锁的话，用户点一次"确认执行"（走 resume）就能和正在跑的那一轮
    并发——同一批步骤各跑一遍，重复写正文/重复注册实体（Codex 2026-09 P1 方向）。
    """
    monkeypatch.setattr(conversation_routes, "_save_session", lambda s: None)
    client = _client_with_session("s3")
    try:
        turn_control.begin_turn("s3")   # 模拟"有一轮还在执行"
        cases = [
            ("post", "/api/v1/conversations/s3/chat", {"message": "改一下第 1 章"}),
            ("post", "/api/v1/conversations/s3/resume", {"approved": True}),
            ("post", "/api/v1/conversations/s3/resume/stream", {"approved": True}),
            ("post", "/api/v1/conversations/s3/tasks/t1/execute", {}),
        ]
        for method, url, body in cases:
            resp = client.post(url, json=body)
            assert resp.status_code == 409, f"{url} 没有拦住并发执行: {resp.status_code} {resp.text}"
            assert "还在执行中" in resp.json()["detail"]
    finally:
        conversation_routes._sessions.pop("s3", None)


def test_completed_entries_release_the_turn(monkeypatch):
    """正常走完一轮后必须放锁，否则这个会话再也发不出消息。"""
    monkeypatch.setattr(conversation_routes, "_save_session", lambda s: None)
    client = _client_with_session("s3")
    try:
        resp = client.post("/api/v1/conversations/s3/chat", json={"message": "你好"})
        assert resp.status_code == 200, resp.text
        assert turn_control.is_turn_active("s3") is False

        resp = client.post("/api/v1/conversations/s3/resume", json={"approved": True})
        assert resp.status_code == 200, resp.text
        assert turn_control.is_turn_active("s3") is False

        resp = client.post("/api/v1/conversations/s3/resume/stream", json={"approved": True})
        assert resp.status_code == 200, resp.text
        assert turn_control.is_turn_active("s3") is False
    finally:
        conversation_routes._sessions.pop("s3", None)


# ── 双击"执行任务"不能把同一份提案执行两遍（执行 ID 幂等）──

async def test_double_click_execute_task_runs_once(monkeypatch):
    """两次 execute 请求同时到达时，只能有一次真正调用 `agent.execute_task`。

    旧实现先把状态置成 `approved`、再 await 执行，而入口判断允许 `pending/approved`
    ——两次请求都能通过检查，同一批写操作跑两遍（Codex 2026-09 遗留项"执行 ID 幂等"）。
    """
    import asyncio

    from app.pydantic_models.conversation_models import ConversationSession, TaskProposal

    monkeypatch.setattr(conversation_routes, "_save_session", lambda s: None)
    calls: list[str] = []
    gate = asyncio.Event()

    class _SlowAgent:
        _graph = None

        async def execute_task(self, project_id, task):
            calls.append(task.task_id)
            await gate.wait()
            return {"status": "executed"}

    session = ConversationSession(session_id="s3", project_id="p", title="t")
    proposal = TaskProposal(
        task_id="task_a", intent="modify_setting", title="x", description="y",
    )
    session.task_proposals.append(proposal)
    conversation_routes._sessions["s3"] = session
    try:
        first = asyncio.create_task(
            conversation_routes.execute_task("s3", "task_a", None, agent=_SlowAgent())
        )
        await asyncio.sleep(0.01)          # 第一次请求已进入 execute_task 并挂起
        assert calls == ["task_a"]

        second = asyncio.create_task(
            conversation_routes.execute_task("s3", "task_a", None, agent=_SlowAgent())
        )
        await asyncio.sleep(0.01)          # 让第二次请求有机会通过入口检查
        entered = len(calls)               # 两次并发都进来过就说明入口不是单飞的

        gate.set()
        results = await asyncio.gather(first, second, return_exceptions=True)

        assert entered == 1, f"同一份提案被并发执行了 {entered} 次"
        assert isinstance(results[1], BaseException), "第二次请求应被拒绝（409）"
        assert results[0]["data"]["status"] == "executed"
        assert turn_control.is_turn_active("s3") is False
    finally:
        gate.set()
        turn_control.end_turn("s3")
        conversation_routes._sessions.pop("s3", None)
