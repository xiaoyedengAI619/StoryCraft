"""计划的持久化视图：把 checkpoint 里的 plan 变成跨轮可见的步骤清单。

为什么要有这一层：

- 计划本来就存在 LangGraph checkpoint 里，但过去只在本轮的 SSE 事件里出现过。
  刷新页面、切走再切回来，界面上没有任何"上一轮做到哪一步"的痕迹，用户只能翻聊天记录猜。
- 规划器同样看不到。入口节点 `reset_turn` 会把 `plan` 清空（新消息 = 新一轮），
  于是"上次第 2 步写失败了"这件事在下一轮彻底丢失，模型会重复同一个失败动作。

同一份序列化供两处使用，避免"界面显示一套、模型看到另一套"：

1. `GET /api/v1/conversations/{session_id}/plan` —— 界面跨轮展示；
2. `make_plan_node` 的"上一轮计划"提示 —— 只给状态与描述，不给正文结果。

视图只读，不修改任何状态；步骤结果一律截断（结果里可能是整章正文）。
"""

from __future__ import annotations

from typing import Any

from app.tools.results import human_excerpt, parse_receipt

#: 列表接口里每步结果保留的字符数：结果可能是整章正文（几十万字），
#: 不能把正文当元数据传出去。
RESULT_EXCERPT_CHARS = 500
#: 给规划器的提示里，结果摘要更短：它只需要知道成没成，不需要正文
HINT_RESULT_CHARS = 120
#: 工具入参里单个字符串值的上限：`content` 参数可能是整章正文（几十万字）
ARG_VALUE_CHARS = 200
#: 前后对比在 SSE / 列表接口里的字符上限（超出的行不返回，但保留 truncated 标记）
DIFF_MAX_CHARS = 8000
#: 行内对照最多返回多少对
DIFF_MAX_PAIRS = 30
#: 提示里最多列几步（超过就只给计数，避免上一轮的长计划挤掉本轮任务）
HINT_MAX_STEPS = 6

_PENDING = "pending"
_COMPLETED = "completed"
_ERROR = "error"
_UNVERIFIED = "unverified"

_STATE_ICON = {
    _COMPLETED: "✅",
    _ERROR: "❌",
    _UNVERIFIED: "⚠️",
    _PENDING: "⏳",
}


def _step_state(step: dict) -> str:
    """把执行器写的 status/outcome_status 归一成一个状态。

    `unverified`（写操作可能已落库但没回读到确认）必须与 `completed` 区分：
    界面上它是"待核验"，模型也不能把它当成"没写成，可以重写"。
    """
    # 先判 unverified：执行器对"写可能已发生但核验未通过"返回的是 status=error +
    # outcome_status=unverified；若先判 error，这种状态永远显示成普通失败，
    # 用户会以为"没写进去"而重复写入——那正是这层状态要避免的事。
    if step.get("outcome_status") == _UNVERIFIED:
        return _UNVERIFIED
    if step.get("status") == _ERROR:
        return _ERROR
    if step.get("status") == _COMPLETED:
        return _COMPLETED
    return _PENDING


def _trim_arg_value(value: Any) -> Any:
    """单个参数值的展示裁剪：正文参数（content/edits）可能是整章正文。"""
    if value is None or isinstance(value, (int, float, bool)):
        return value
    text = value if isinstance(value, str) else str(value)
    if len(text) <= ARG_VALUE_CHARS:
        return text
    return f"{text[:ARG_VALUE_CHARS]}…（共 {len(text)} 字符）"


def trace_view(trace: Any) -> list[dict[str, Any]]:
    """工具调用轨迹的只读视图（入参 + 结果摘要 + 改动对比）。

    SSE 的 step_done 与计划列表共用同一份，保证"实时看到的"和"刷新后看到的"一致。
    """
    out: list[dict[str, Any]] = []
    for item in (trace or []):
        if not isinstance(item, dict):
            continue
        raw_result = str(item.get("result") or "")
        receipt = parse_receipt(raw_result)
        entry = {
            "tool": item.get("tool") or "",
            "args": {k: _trim_arg_value(v) for k, v in (item.get("args") or {}).items()}
                    if isinstance(item.get("args"), dict) else {},
            "status": item.get("status") or "done",
            "result_status": receipt.status if receipt else "",
            "result_excerpt": human_excerpt(raw_result, RESULT_EXCERPT_CHARS),
            "result_chars": len(raw_result),
        }
        diff = diff_view((item.get("data") or {}).get("diff"))
        if diff:
            entry["diff"] = diff
        out.append(entry)
    return out


def diff_view(diff: Any) -> dict[str, Any] | None:
    """改动对比的只读视图：只保留展示需要的字段，并再次限量。

    对比可能是整章（几万字）：回执里已裁过一次，这里对 SSE / 列表接口再裁一次，
    避免一屏几十万字；被裁掉时保留 `truncated` 标记，前端可以提示"完整对比见版本对比"。
    """
    if not isinstance(diff, dict):
        return None
    if diff.get("unchanged") and not diff.get("lines"):
        return None
    lines = diff.get("lines") or []
    kept_lines = []
    budget = DIFF_MAX_CHARS
    for line in lines:
        if not isinstance(line, dict):
            continue
        text = str(line.get("text") or "")
        if budget - len(text) < 0:
            break
        budget -= len(text)
        kept_lines.append({"op": line.get("op") or " ", "text": text})
    pairs = []
    for pair in (diff.get("pairs") or [])[:DIFF_MAX_PAIRS]:
        if isinstance(pair, dict):
            pairs.append({
                "old": str(pair.get("old") or "")[:ARG_VALUE_CHARS],
                "new": str(pair.get("new") or "")[:ARG_VALUE_CHARS],
                "segments": pair.get("segments") or [],
            })
    return {
        "before_chars": diff.get("before_chars", 0),
        "after_chars": diff.get("after_chars", 0),
        "added_chars": diff.get("added_chars", 0),
        "removed_chars": diff.get("removed_chars", 0),
        "added_lines": diff.get("added_lines", 0),
        "removed_lines": diff.get("removed_lines", 0),
        "lines": kept_lines,
        "pairs": pairs,
        "truncated": bool(diff.get("truncated")) or len(kept_lines) < len(lines),
    }


def step_view(step: dict, index: int = 0) -> dict[str, Any]:
    """单个步骤的视图（只读，不裁剪原始 plan）。"""
    raw_result = str(step.get("result") or "")
    receipt = parse_receipt(raw_result)
    return {
        "step": step.get("step") or index + 1,
        "tool": step.get("tool") or "",
        "description": step.get("description") or "",
        "permission_level": step.get("permission_level") or 1,
        "state": _step_state(step),
        # 关键参数提示（目标章节等）：确认卡片与跨轮清单都要显示，
        # 否则用户看到的是"对相关章节做局部改写"，根本不知道动的是哪一章
        "arg_hint": step.get("arg_hint") or "",
        "result_status": receipt.status if receipt else "",
        "result_excerpt": human_excerpt(raw_result, RESULT_EXCERPT_CHARS),
        "result_chars": len(raw_result),
        "tool_call_count": len(step.get("tool_calls") or []),
        # 工具调用轨迹（入参 + 结果）：展开后才能看出"传了什么、返回了什么"
        "tool_trace": trace_view(step.get("tool_trace")),
    }


def _count_states(steps: list[dict[str, Any]]) -> dict[str, int]:
    counts = {_PENDING: 0, _COMPLETED: 0, _ERROR: 0, _UNVERIFIED: 0}
    for s in steps:
        counts[s["state"]] = counts.get(s["state"], 0) + 1
    return counts


def plan_view(values: dict | None, *, has_interrupt: bool = False) -> dict[str, Any]:
    """会话当前计划的可序列化视图。

    `has_interrupt` 由调用方从 snapshot.tasks 里读：待确认状态不存在 state 通道里，
    只能从任务的中断信息判断，不能靠 `needs_user_approval` 猜。
    """
    values = values or {}
    plan = values.get("plan") or []
    steps = [step_view(s, i) for i, s in enumerate(plan)]
    counts = _count_states(steps)
    return {
        "has_plan": bool(steps),
        "project_id": values.get("project_id", ""),
        "intent": values.get("intent", ""),
        # 这一轮的用户消息（即发起该计划的那条请求）
        "user_message": values.get("user_message", ""),
        "current_step": values.get("current_step", 0),
        "steps": steps,
        "progress": {"total": len(steps), **counts},
        "unfinished_steps": [
            s["step"] for s in steps if s["state"] in (_PENDING, _UNVERIFIED)
        ],
        "flags": {
            "awaiting_approval": bool(has_interrupt),
            "budget_exceeded": values.get("budget_exceeded") or "",
            "stop_requested": bool(values.get("stop_requested")),
            "plan_degraded": bool(values.get("plan_degraded")),
        },
    }


def unfinished_summary(view: dict[str, Any]) -> str:
    """未完成情况的确定性短句（界面与汇报共用，避免两处各写一套文案）。"""
    flags = view.get("flags") or {}
    progress = view.get("progress") or {}
    parts = []
    if flags.get("budget_exceeded"):
        parts.append(f"因预算暂停：{flags['budget_exceeded']}")
    if flags.get("stop_requested"):
        parts.append("被用户中途停止")
    if progress.get("error"):
        parts.append(f"{progress['error']} 步失败")
    if progress.get("unverified"):
        parts.append(f"{progress['unverified']} 步待核验")
    if progress.get("pending"):
        parts.append(f"{progress['pending']} 步未执行")
    return "；".join(parts)


def previous_plan_hint(values: dict | None) -> str:
    """给规划器的"上一轮计划"提示（确定性文本，不经模型转述）。

    只在**确有未完成或异常步骤**时输出（不是"全部成功"就不提醒）：上一轮全部成功时
    提醒反而会诱导模型重复查询；真正要防的是"上一轮某步失败/被停止/被暂停 →
    这一轮又规划同样的动作再失败一次"。
    """
    values = values or {}
    plan = values.get("previous_plan") or []
    if not plan:
        return ""

    steps = [step_view(s, i) for i, s in enumerate(plan)]
    counts = _count_states(steps)
    if counts[_PENDING] == 0 and counts[_UNVERIFIED] == 0 and counts[_ERROR] == 0:
        return ""

    header = (
        f"上一轮计划共 {len(steps)} 步（已完成 {counts[_COMPLETED]} 步、"
        f"待核验 {counts[_UNVERIFIED]} 步、失败 {counts[_ERROR]} 步、"
        f"未执行 {counts[_PENDING]} 步）"
    )

    lines = [header]
    for s in steps[:HINT_MAX_STEPS]:
        lines.append(
            f"- 步骤{s['step']} {_STATE_ICON.get(s['state'], '')} {s['description']}"
            f"（工具 {s['tool'] or '未记录'}）"
        )
        if s["arg_hint"]:
            lines.append(f"  目标: {s['arg_hint']}")
        if s["result_excerpt"] and s["state"] != _PENDING:
            lines.append(f"  结果: {human_excerpt(s['result_excerpt'], HINT_RESULT_CHARS)}")
    if len(steps) > HINT_MAX_STEPS:
        lines.append(f"（另有 {len(steps) - HINT_MAX_STEPS} 步未列出）")

    lines.append(
        "规划要求：已完成且成功的步骤不要重复执行；未完成的步骤可以继续，"
        "但要在 description 里说明这次是接着上一轮做；"
        "待核验的步骤可能已经写入成功，不要直接重写。"
    )
    return "\n".join(lines)
