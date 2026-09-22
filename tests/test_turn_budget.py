"""单轮预算护栏（工具调用次数 / 墙钟）的回归测试。

为什么要它：计划重试和自动重写各自有限次，但"多步计划 × 每步 ReAct 多轮工具"仍能跑很久、
烧很多 token。超限必须停下**并如实告知**（不能把没执行的步骤汇报成全部完成）。
"""
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import plan_execute


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("TURN_MAX_TOOL_CALLS", raising=False)
    monkeypatch.delenv("TURN_MAX_SECONDS", raising=False)


def test_budget_reason_empty_when_within_limits():
    assert plan_execute._budget_exceeded_reason({"turn_started_at": time.time()}, 3) == ""


def test_budget_reason_when_tool_calls_exceeded(monkeypatch):
    monkeypatch.setenv("TURN_MAX_TOOL_CALLS", "5")
    reason = plan_execute._budget_exceeded_reason({"turn_started_at": time.time()}, 6)
    assert "工具调用已达 6 次" in reason and "上限 5 次" in reason


def test_budget_reason_when_wall_clock_exceeded(monkeypatch):
    monkeypatch.setenv("TURN_MAX_SECONDS", "10")
    reason = plan_execute._budget_exceeded_reason({"turn_started_at": time.time() - 30}, 1)
    assert "耗时" in reason and "上限 10 秒" in reason


def test_route_stops_on_budget():
    assert plan_execute.route_next_step({
        "plan": [{"step": 1, "status": "completed"}], "current_step": 1,
        "budget_exceeded": "本轮工具调用已达 99 次（上限 24 次）",
    }) == "budget"
    # 没有超限时照常
    assert plan_execute.route_next_step({
        "plan": [{"step": 1, "status": "completed"}], "current_step": 1, "budget_exceeded": "",
    }) == "done"


async def test_execute_step_accumulates_and_trips_budget(monkeypatch):
    # 注意：环境变量设 0 不会生效——_int_env 对非正值一律回落到默认值（见 read_budget 注释），
    # 所以这里直接替换取值函数。
    monkeypatch.setattr("app.core.read_budget.turn_max_tool_calls", lambda: 0)
    fake = SimpleNamespace(execute_step=AsyncMock(return_value={
        "status": "completed", "result": "done", "tool_calls": ["query_previous_chapters"],
    }))
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: fake)

    state = {
        "project_id": "p", "current_step": 0, "turn_started_at": time.time(),
        "tool_calls_total": 0, "budget_exceeded": "",
        "plan": [{"step": 1, "tool": "query_previous_chapters", "description": "查上下文",
                  "args": {}, "permission_level": 1, "status": "pending"}],
    }
    patch = await plan_execute.execute_step_node(state)

    assert patch["tool_calls_total"] == 1
    assert "工具调用已达" in patch["budget_exceeded"]


async def test_execute_step_stays_quiet_within_budget(monkeypatch):
    fake = SimpleNamespace(execute_step=AsyncMock(return_value={
        "status": "completed", "result": "done", "tool_calls": ["get_project_status"],
    }))
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: fake)

    patch = await plan_execute.execute_step_node({
        "project_id": "p", "current_step": 0, "turn_started_at": time.time(),
        "tool_calls_total": 0, "budget_exceeded": "", "plan": [
            {"step": 1, "tool": "get_project_status", "description": "看进度",
             "args": {}, "permission_level": 1, "status": "pending"}]
    })
    assert patch["tool_calls_total"] == 1
    assert "budget_exceeded" not in patch


async def test_aggregate_reports_budget_pause(monkeypatch):
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(
        return_value=SimpleNamespace(content="已完成全部步骤")
    )))
    monkeypatch.setattr(plan_execute, "_get_llm", lambda: llm)

    result = await plan_execute.aggregate_response_node({
        "plan": [{"step": 1, "tool": "x", "description": "查上下文", "status": "completed", "result": "ok"}],
        "budget_exceeded": "本轮工具调用已达 99 次（上限 24 次）",
    })
    summary_text = result["final_response"]
    assert "预算" in summary_text and "99 次" in summary_text


def test_reset_turn_starts_new_budget_window():
    patch = plan_execute.reset_turn_node({})
    assert patch["tool_calls_total"] == 0
    assert patch["budget_exceeded"] == ""
    assert patch["turn_started_at"] > 0
