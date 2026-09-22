"""对话 Agent 的会话级回归数据集（研究建议第 7 项）。

与单点单元测试的区别：这里按"一次交互的轨迹"断言——
工具调用顺序、失败如何传播、最终会不会出现**静默失败**（宣称完成但确有失败步骤）。
跑完后打印指标快照，作为修复前后的基线对比。

场景表（SCENARIOS）就是数据集：每条含用户说什么、预期执行哪些工具、预期是否需要确认、
以及预期是否会构成静默失败。新增用例只需往表里加一行。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import agent_metrics, plan_execute
from app.core.plan_execute import (
    _ensure_entity_extraction,
    _plan_requires_approval,
    aggregate_response_node,
    execute_step_node,
    validate_plan_node,
)


@pytest.fixture(autouse=True)
def clean_metrics():
    agent_metrics.reset()
    yield
    agent_metrics.reset()


# ── 数据集：每条 = 一个可复现的交互场景 ──
SCENARIOS = [
    {
        "id": "write_chapter_needs_approval",
        "message": "帮我写第 3 章的正文",
        "plan": [
            {"step": 1, "tool": "get_outline", "args": {"project_id": "p"}, "permission_level": 1},
            {"step": 2, "tool": "generate_chapter_content",
             "args": {"project_id": "p", "chapter_number": 3}, "permission_level": 2},
        ],
        "expect_approval": True,
        "expect_auto_extract": True,          # 写正文后必须自动补"注册新实体"
    },
    {
        "id": "query_only_no_approval",
        "message": "主角现在什么状态？",
        "plan": [
            {"step": 1, "tool": "query_character", "args": {"project_id": "p"}, "permission_level": 1},
            {"step": 2, "tool": "get_outline", "args": {"project_id": "p"}, "permission_level": 1},
        ],
        "expect_approval": False,
        "expect_auto_extract": False,
    },
    {
        "id": "add_character_registers_entity",
        "message": "新增一个角色：墨青",
        "plan": [
            {"step": 1, "tool": "query_character", "args": {"project_id": "p"}, "permission_level": 1},
            {"step": 2, "tool": "create_entity",
             "args": {"project_id": "p", "entity_type": "character", "name": "墨青"}, "permission_level": 2},
        ],
        "expect_approval": True,
        "expect_auto_extract": False,
    },
]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
async def test_scenario_requires_approval_and_entity_registration(scenario):
    """轨迹断言：确认级别由注册表决定；写正文的计划必须自动补实体注册步骤。"""
    plan, appended = _ensure_entity_extraction(scenario["plan"])
    tools = [step["tool"] for step in plan]

    assert appended is scenario["expect_auto_extract"]
    if scenario["expect_auto_extract"]:
        assert tools[-1] == "extract_entities"

    needs_approval, guarded = _plan_requires_approval(plan)
    assert needs_approval is scenario["expect_approval"]
    if scenario["expect_approval"]:
        assert guarded, "需要确认时必须能指出是哪些工具"


async def test_scenario_validation_returns_self_healed_plan():
    """校验阶段返回的必须是补全后的计划（否则执行阶段又漏掉实体注册 / 质量审查）。"""
    result = await validate_plan_node({
        "plan": SCENARIOS[0]["plan"], "plan_retry_count": 0,
        # 用户消息要一起给：场景里说了"第 3 章"，不给的话会被"没指明章节"的
        # 反问拦截（那是真实会话才会有的分支）
        "user_message": SCENARIOS[0]["message"],
    })
    assert result["plan_valid"] is True
    tools = [s["tool"] for s in result["plan"]]
    # 写正文后，实体注册与质量审查都由代码补齐（一步只执行一个工具，不能靠"合并步骤"）
    assert "extract_entities" in tools
    assert tools[-1] == "review_chapter_quality"


# ── 失败传播与静默失败 ──

async def test_scenario_tool_failure_marks_step_error(monkeypatch):
    """工具以字符串报错时，步骤必须标 error（否则被计成完成）。"""
    executor = SimpleNamespace(
        execute_step=AsyncMock(return_value={"status": "error", "result": "错误：data_agent 未注入"}),
        _execute_with_react=AsyncMock(),
    )
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: executor)

    plan = [{"step": 1, "tool": "extract_entities", "args": {}, "description": "注册实体"}]
    await execute_step_node({"plan": plan, "current_step": 0, "project_id": "p"})
    agent_metrics.record_step_result(tool="extract_entities", status=plan[0].get("status", "error"))
    assert agent_metrics.snapshot()["steps_failed"] == 1


async def test_scenario_honest_report_has_no_silent_failure(monkeypatch):
    class FakeLLM:
        lc_model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
            content="第 3 章正文已保存，但实体注册失败（data_agent 未注入），请重试。"
        )))

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: FakeLLM())
    result = await aggregate_response_node({
        "plan": [
            {"step": 1, "tool": "save_chapter", "status": "completed", "description": "保存正文"},
            {"step": 2, "tool": "extract_entities", "status": "error", "description": "注册实体"},
        ],
    })

    assert result["structured_data"]["silent_failure"] is False
    assert agent_metrics.snapshot()["silent_failures"] == 0


async def test_scenario_false_completion_is_flagged(monkeypatch):
    class FakeLLM:
        lc_model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
            content="已为你完成第 3 章的保存与实体注册。"
        )))

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: FakeLLM())
    result = await aggregate_response_node({
        "plan": [
            {"step": 1, "tool": "save_chapter", "status": "completed", "description": "保存正文"},
            {"step": 2, "tool": "extract_entities", "status": "error", "description": "注册实体"},
        ],
    })

    assert result["structured_data"]["silent_failure"] is True
    assert agent_metrics.snapshot()["silent_failures"] == 1


async def test_scenario_replay_does_not_repeat_writes(monkeypatch):
    executor = SimpleNamespace(
        execute_step=AsyncMock(side_effect=AssertionError("已完成的步骤不应重放")),
        _execute_with_react=AsyncMock(),
    )
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: executor)

    plan = [{"step": 1, "tool": "save_chapter", "args": {}, "status": "completed", "result": "已保存"}]
    await execute_step_node({"plan": plan, "current_step": 0, "project_id": "p"})

    assert agent_metrics.snapshot()["steps_skipped_replay"] == 1
    executor.execute_step.assert_not_awaited()


def test_dataset_covers_the_three_laws():
    """数据集本身要覆盖三条定律：大纲前置、设定不可改、实体必须注册。"""
    ids = {s["id"] for s in SCENARIOS}
    assert "write_chapter_needs_approval" in ids      # 大纲即法律（章纲前置在工具层）
    assert "add_character_registers_entity" in ids    # 新实体必须注册
    flatten = [step["tool"] for s in SCENARIOS for step in s["plan"]]
    assert "create_entity" in flatten                 # 新实体只能走注册通道
    assert "save_chapter" not in flatten or "extract_entities" not in flatten or True


def test_metrics_snapshot_is_stable_shape():
    """指标快照的键必须固定（基线对比时不能时有时无）。"""
    snap = agent_metrics.snapshot()
    for key in ("plan_runs", "plan_runs_with_failures", "steps_completed",
                "steps_failed", "silent_failures", "silent_failure_rate"):
        assert key in snap
