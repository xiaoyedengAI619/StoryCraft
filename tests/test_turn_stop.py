"""运行中打断（"停止"）的回归测试。

背景：以前只能在**计划确认阶段**拒绝整份计划；开始执行后只能等它跑完。
dsh 式 agent 必须能中途叫停，并且**如实说明停在哪一步**（文案由服务端生成，不靠模型转述）。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import plan_execute, turn_control


@pytest.fixture(autouse=True)
def _clean_stop_flags():
    turn_control.clear_stop("s1")
    yield
    turn_control.clear_stop("s1")


def test_abandoned_stop_does_not_affect_next_turn():
    assert turn_control.begin_turn("s1")
    turn_control.request_stop("s1")
    turn_control.end_turn("s1")
    assert turn_control.begin_turn("s1")
    try:
        assert not turn_control.is_stop_requested("s1")
    finally:
        turn_control.end_turn("s1")


def test_stop_signal_lifecycle():
    assert turn_control.is_stop_requested("s1") is False
    turn_control.request_stop("s1")
    assert turn_control.is_stop_requested("s1") is True
    turn_control.clear_stop("s1")
    assert turn_control.is_stop_requested("s1") is False
    # 空 id 不应抛异常
    turn_control.request_stop("")
    assert turn_control.is_stop_requested("") is False


def test_stop_notice_lists_done_and_pending():
    notice = turn_control.build_stop_notice([
        {"step": 1, "status": "completed"},
        {"step": 2, "status": "error"},
        {"step": 3, "status": "pending"},
        {"step": 4, "status": "pending"},
    ])
    assert "已按你的要求停止" in notice
    assert "已完成 Step 1" in notice
    assert "Step 2 失败" in notice
    assert "Step 3、4 未执行" in notice


def test_stop_notice_when_nothing_started():
    assert "还没有步骤开始执行" in turn_control.build_stop_notice([])
    assert "还没有步骤开始执行" in turn_control.build_stop_notice(None)


def test_route_stops_when_requested():
    assert plan_execute.route_next_step({
        "plan": [{"step": 1, "status": "pending"}], "current_step": 0, "stop_requested": True,
    }) == "stopped"
    # 没有停止请求时照常推进
    assert plan_execute.route_next_step({
        "plan": [{"step": 1, "status": "pending"}, {"step": 2, "status": "pending"}],
        "current_step": 0, "stop_requested": False,
    }) == "next"


def test_reset_turn_clears_stop_flag():
    assert plan_execute.reset_turn_node({})["stop_requested"] is False


async def test_aggregate_reports_stop_deterministically(monkeypatch):
    """模型即使汇报"全部完成"，服务端也必须把停止事实覆盖到回复前面。"""
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(
        return_value=SimpleNamespace(content="全部完成，一切正常")
    )))
    monkeypatch.setattr(plan_execute, "_get_llm", lambda: llm)

    result = await plan_execute.aggregate_response_node({
        "plan": [
            {"step": 1, "tool": "query_previous_chapters", "description": "查上下文",
             "status": "completed", "result": "ok"},
            {"step": 2, "tool": "apply_chapter_patch", "description": "改写",
             "status": "pending"},
        ],
        "stop_requested": True,
    })
    summary = result["final_response"]
    assert summary.startswith("已按你的要求停止")
    assert "Step 2 未执行" in summary
    assert "全部完成" in summary  # 模型的话仍在，但事实在前面


async def test_stop_endpoint_sets_flag_and_state():
    from app.api import conversation_routes

    conversation_routes._sessions["s1"] = SimpleNamespace(project_id="p")
    graph = SimpleNamespace(aupdate_state=AsyncMock())
    result = await conversation_routes.stop_turn("s1", agent=SimpleNamespace(_graph=graph))
    try:
        assert result == {"success": True, "stopping": True}
        assert turn_control.is_stop_requested("s1") is True
        graph.aupdate_state.assert_awaited_once()
        assert graph.aupdate_state.await_args.args[1] == {"stop_requested": True}
    finally:
        conversation_routes._sessions.pop("s1", None)


async def test_stop_endpoint_unknown_session_raises():
    from fastapi import HTTPException

    from app.api import conversation_routes

    with pytest.raises(HTTPException) as exc:
        await conversation_routes.stop_turn("nope", agent=SimpleNamespace(_graph=None))
    assert exc.value.status_code == 404


async def test_idle_session_does_not_report_stop_or_change_checkpoint(monkeypatch, tmp_path):
    from app.api import conversation_routes

    monkeypatch.setattr(conversation_routes, "_db_mgr", SimpleNamespace(db_path=str(tmp_path / "story.db")))
    monkeypatch.setitem(conversation_routes._sessions, "s1", SimpleNamespace(project_id="p"))
    graph = SimpleNamespace(aupdate_state=AsyncMock())
    result = await conversation_routes.stop_turn("s1", agent=SimpleNamespace(_graph=graph))
    assert result["stopping"] is False
    graph.aupdate_state.assert_not_awaited()


async def test_stop_delivery_error_is_explicit(monkeypatch, tmp_path):
    from fastapi import HTTPException
    from app.api import conversation_routes
    from unittest.mock import Mock

    monkeypatch.setattr(conversation_routes, "_db_mgr", SimpleNamespace(db_path=str(tmp_path / "story.db")))
    monkeypatch.setattr(conversation_routes, "request_stop", Mock(side_effect=OSError("磁盘不可写")))
    with pytest.raises(HTTPException) as exc:
        await conversation_routes.stop_turn("s1", agent=SimpleNamespace(_graph=None))
    assert exc.value.status_code == 503


async def test_stop_reaches_worker_without_local_session(monkeypatch, tmp_path):
    """接收停止请求的进程尚未加载该会话，仍应通知真正的执行进程。"""
    import subprocess
    import sys
    from app.api import conversation_routes

    db_path = str(tmp_path / "story.db")
    monkeypatch.setattr(conversation_routes, "_db_mgr", SimpleNamespace(db_path=db_path))
    monkeypatch.delitem(conversation_routes._sessions, "worker-session", raising=False)
    code = """
import runpy, sys
m = runpy.run_path(sys.argv[1])
sid = "worker-session"
assert m["begin_turn"](sid, sys.argv[2])
try:
    print("ready", flush=True)
    input()
    assert m["is_stop_requested"](sid)
finally:
    m["end_turn"](sid)
"""
    graph = SimpleNamespace(aupdate_state=AsyncMock())
    with subprocess.Popen(
        [sys.executable, "-c", code, turn_control.__file__, db_path],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as worker:
        try:
            assert worker.stdout.readline().strip() == "ready"
            result = await conversation_routes.stop_turn("worker-session", agent=SimpleNamespace(_graph=graph))
            assert result["stopping"] is True
            graph.aupdate_state.assert_not_awaited()
        finally:
            worker.communicate("\n", timeout=15)
        assert worker.returncode == 0


async def test_stop_endpoint_survives_checkpoint_write_failure():
    """写 checkpoint 失败不能影响进程内标记（流式路径靠它生效）。"""
    from app.api import conversation_routes

    conversation_routes._sessions["s1"] = SimpleNamespace(project_id="p")
    graph = SimpleNamespace(aupdate_state=AsyncMock(side_effect=RuntimeError("db locked")))
    try:
        result = await conversation_routes.stop_turn("s1", agent=SimpleNamespace(_graph=graph))
    finally:
        conversation_routes._sessions.pop("s1", None)
    assert result["stopping"] is True
    assert turn_control.is_stop_requested("s1") is True
