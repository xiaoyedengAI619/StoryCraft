"""
对话 Agent 的运行指标 —— 把"静默失败"变成可观测的数字。

为什么需要单独一个模块
----------------------
项目里最危险的问题不是报错，而是**看起来成功**：

  - 工具用字符串表达失败（`return "错误：xxx 未注入"`），被计成"步骤完成"；
  - 步骤失败了，但汇总回复仍然说"已完成 / 执行完成"；
  - 规划失败被降级成默认计划，用户以为是自己要的那份计划跑完了。

这些都不会抛异常、不会进错误日志，只能靠确定性信号计数才看得见。
指标本身也是回归评测的基线：修复前后跑同一批会话，对比这些数字是否收敛到 0。

用法：
    from app.core.agent_metrics import record_step_result, snapshot

指标是进程内计数（自托管单进程足够），通过 `snapshot()` 读取、`reset()` 清零。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable

_COUNTER: Counter = Counter()

# 回复里命中即视为"宣称完成"。
# 用正则而不是简单列表：模型的说法很多（"已为你完成""已帮你搞定""已经处理完成"），
# 但必须排除否定式（"未完成""无法完成""还没完成"）。
COMPLETION_CLAIM_PATTERN = re.compile(
    r"(已完成|已成功|执行完成|执行成功|全部完成|已经完成|已[^。；;\n]{0,10}完成|搞定了|已处理好)"
)

METRIC_PLAN_RUNS = "plan_runs"                       # 计划执行次数
METRIC_PLAN_FAILED_RUNS = "plan_runs_with_failures"  # 含失败步骤的计划次数
METRIC_STEPS_COMPLETED = "steps_completed"
METRIC_STEPS_FAILED = "steps_failed"
METRIC_STEPS_SKIPPED = "steps_skipped_replay"        # 重放保护跳过的步骤
METRIC_SILENT_FAILURES = "silent_failures"           # 宣称完成但其实有失败步骤
METRIC_FALSE_COMPLETIONS = "false_completions"       # 一步都没写，却宣称"已完成/已生成"
METRIC_TOOL_ERROR_STRINGS = "tool_error_strings"     # 工具用字符串返回失败的次数

# 固定键集：快照必须把这些键都返回（哪怕为 0），否则消费方读不到键会 KeyError
_BASE_KEYS = (
    "steps_total",
    METRIC_STEPS_COMPLETED,
    METRIC_STEPS_FAILED,
    METRIC_STEPS_SKIPPED,
    METRIC_PLAN_RUNS,
    METRIC_PLAN_FAILED_RUNS,
    METRIC_SILENT_FAILURES,
    METRIC_FALSE_COMPLETIONS,
    METRIC_TOOL_ERROR_STRINGS,
    "last_plan_total_steps",
)


def record_step_result(*, tool: str, status: str) -> None:
    """记录单步执行结果。"""
    _COUNTER["steps_total"] += 1
    if status == "completed":
        _COUNTER[METRIC_STEPS_COMPLETED] += 1
    elif status == "error":
        _COUNTER[METRIC_STEPS_FAILED] += 1
        _COUNTER[f"step_failed:{tool or 'unknown'}"] += 1


def record_step_skipped_replay(*, tool: str) -> None:
    """记录因重放保护而跳过的步骤（>0 说明发生过恢复/重放）。"""
    _COUNTER[METRIC_STEPS_SKIPPED] += 1
    _COUNTER[f"step_skipped:{tool or 'unknown'}"] += 1


def record_tool_error_string(*, tool: str) -> None:
    """工具以字符串形式报告失败（而不是抛异常）。"""
    _COUNTER[METRIC_TOOL_ERROR_STRINGS] += 1
    _COUNTER[f"tool_error:{tool or 'unknown'}"] += 1


def claims_completion(text: str) -> bool:
    """回复是否在宣称"完成"（排除"未完成/无法完成"这类否定式）。"""
    return bool(COMPLETION_CLAIM_PATTERN.search(str(text or "")))


def record_plan_run(*, final_response: str, failed_steps: Iterable[str] = (), total_steps: int = 0) -> bool:
    """记录一次计划执行；返回是否构成"静默失败"（宣称完成但确有失败步骤）。

    这是本项目最关键的自查指标：它一旦 >0，说明用户在被告知"完成"的同时，
    有些步骤其实没成功 —— 正是"我把失败说成成功"那类问题。
    """
    failed = [tool for tool in failed_steps]
    _COUNTER[METRIC_PLAN_RUNS] += 1
    if failed:
        _COUNTER[METRIC_PLAN_FAILED_RUNS] += 1

    silent = bool(failed) and claims_completion(final_response)
    if silent:
        _COUNTER[METRIC_SILENT_FAILURES] += 1
    _COUNTER["last_plan_total_steps"] = total_steps
    return silent


def record_false_completion(*, user_message: str = "") -> None:
    """记录一次"假完成"：本轮**没有任何写入操作**，回复却宣称已完成/已生成/已更新。

    与 `silent_failures` 的区别：那条要求"有失败步骤"，而这类问题**一步都没失败**——
    只是计划里根本没有写操作（线上实测：用户说"重写这一章"，模型只查了状态就回报
    "任务已完成 ✅"，用户反复"没看到修改"）。所以它必须单独计数。
    """
    _COUNTER[METRIC_FALSE_COMPLETIONS] += 1
    if user_message:
        _COUNTER[f"false_completion_hint:{user_message[:20]}"] += 1


def snapshot() -> Dict[str, Any]:
    """当前指标快照（固定键 + 动态 per-tool 统计，可直接写日志或调试接口）。"""
    data: Dict[str, Any] = {key: _COUNTER.get(key, 0) for key in _BASE_KEYS}
    for key, value in _COUNTER.items():
        if key not in data:
            data[key] = value
    data["silent_failure_rate"] = (
        round(_COUNTER[METRIC_SILENT_FAILURES] / _COUNTER[METRIC_PLAN_RUNS], 4)
        if _COUNTER[METRIC_PLAN_RUNS]
        else 0.0
    )
    data["false_completion_rate"] = (
        round(_COUNTER[METRIC_FALSE_COMPLETIONS] / _COUNTER[METRIC_PLAN_RUNS], 4)
        if _COUNTER[METRIC_PLAN_RUNS]
        else 0.0
    )
    return data


def reset() -> None:
    """清零（测试与运行期基线重置用）。"""
    _COUNTER.clear()
