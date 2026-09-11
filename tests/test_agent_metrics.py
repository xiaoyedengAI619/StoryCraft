"""静默失败指标的回归测试（研究建议的第 7 项落地）。

项目里最危险的问题不是报错，而是"看起来成功"：工具用字符串表达失败、步骤被计成完成、
汇报却说"已为你完成"。这类问题不抛异常、不进错误日志，只能靠确定性计数发现。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import agent_metrics
from app.core.agent_metrics import (
    claims_completion,
    record_plan_run,
    record_step_result,
    record_step_skipped_replay,
    record_tool_error_string,
    reset,
    snapshot,
)


@pytest.fixture(autouse=True)
def clean_metrics():
    reset()
    yield
    reset()


# ── "宣称完成"的识别 ──

@pytest.mark.parametrize("text", [
    "已完成",
    "已为你完成第 3 章的保存与实体抽取",
    "执行完成",
    "全部完成，请检查",
    "搞定了",
])
def test_completion_claims_are_detected(text):
    assert claims_completion(text) is True


@pytest.mark.parametrize("text", [
    "有 2 步失败，请重试",
    "还没有完成，请稍候",
    "无法完成本次操作",
    "需要你确认后才能继续",
])
def test_negated_or_unfinished_replies_are_not_claims(text):
    assert claims_completion(text) is False


# ── 计数器 ──

def test_silent_failure_is_counted_only_when_failing_step_is_claimed_done():
    assert record_plan_run(
        final_response="已为你完成第 3 章的保存。", failed_steps=["extract_entities"], total_steps=2,
    ) is True
    assert snapshot()["silent_failures"] == 1
    assert snapshot()["plan_runs_with_failures"] == 1

    assert record_plan_run(
        final_response="有 1 步失败：实体抽取未完成，请重试。", failed_steps=["extract_entities"], total_steps=2,
    ) is False
    assert snapshot()["silent_failures"] == 1        # 没有增加：如实汇报不算静默失败


def test_successful_run_is_not_a_silent_failure():
    assert record_plan_run(final_response="已完成全部步骤。", failed_steps=[], total_steps=3) is False
    assert snapshot()["silent_failures"] == 0
    assert snapshot()["plan_runs"] == 1


def test_step_results_are_counted_per_status_and_tool():
    record_step_result(tool="save_chapter", status="completed")
    record_step_result(tool="extract_entities", status="error")
    record_step_result(tool="extract_entities", status="error")
    snap = snapshot()

    assert snap["steps_completed"] == 1
    assert snap["steps_failed"] == 2
    assert snap["step_failed:extract_entities"] == 2


def test_replay_skip_and_tool_error_strings_are_counted():
    record_step_skipped_replay(tool="save_chapter")
    record_tool_error_string(tool="update_character")

    snap = snapshot()
    assert snap["steps_skipped_replay"] == 1
    assert snap["step_skipped:save_chapter"] == 1
    assert snap["tool_error_strings"] == 1
    assert snap["tool_error:update_character"] == 1


def test_snapshot_reports_rate_and_reset_clears():
    record_plan_run(final_response="已为你完成。", failed_steps=["x"], total_steps=1)
    assert snapshot()["silent_failure_rate"] == 1.0

    reset()
    snap = snapshot()
    assert snap["plan_runs"] == 0
    assert snap["silent_failure_rate"] == 0.0


# ── 与汇总节点的接线 ──

async def test_aggregate_response_flags_silent_failure(monkeypatch):
    """汇总节点必须在"有失败步骤却宣称完成"时把标记写进结构化数据并计数。"""
    from app.core import plan_execute

    class FakeLLM:
        lc_model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="已为你完成第 3 章的保存。")))

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: FakeLLM())
    result = await plan_execute.aggregate_response_node({
        "plan": [
            {"step": 1, "tool": "save_chapter", "status": "completed", "description": "保存正文"},
            {"step": 2, "tool": "extract_entities", "status": "error", "description": "注册实体"},
        ],
    })

    assert result["structured_data"]["silent_failure"] is True
    assert agent_metrics.snapshot()["silent_failures"] == 1


async def test_aggregate_response_does_not_flag_honest_report(monkeypatch):
    from app.core import plan_execute

    class FakeLLM:
        lc_model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="保存成功，但实体抽取失败，请重试。")))

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: FakeLLM())
    result = await plan_execute.aggregate_response_node({
        "plan": [{"step": 1, "tool": "extract_entities", "status": "error", "description": "注册实体"}],
    })

    assert result["structured_data"]["silent_failure"] is False
    assert agent_metrics.snapshot()["silent_failures"] == 0
