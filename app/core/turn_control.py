"""运行中打断（用户点"停止"）的进程内信号。

为什么需要：以前只能在**计划确认阶段**拒绝整份计划；一旦开始执行就只能等它跑完。
dsh 式 agent 必须能中途叫停，并且停下时**如实说明**停在哪一步。

实现取舍：单机自托管应用用进程内注册表即可；多 worker 部署时要换成 Redis/DB
（与 AGENTS.md 里"多 worker 检查点"是同一类待办）。
"""
from __future__ import annotations

import threading
from typing import Any

_stop_requested: set[str] = set()
_lock = threading.Lock()


def request_stop(session_id: str) -> None:
    """标记某个会话需要停止（由 /stop 端点调用）。"""
    if not session_id:
        return
    with _lock:
        _stop_requested.add(session_id)


def is_stop_requested(session_id: str) -> bool:
    if not session_id:
        return False
    with _lock:
        return session_id in _stop_requested


def clear_stop(session_id: str) -> None:
    """清除标记（一轮结束后调用，避免影响下一轮）。"""
    if not session_id:
        return
    with _lock:
        _stop_requested.discard(session_id)


def build_stop_notice(plan: list[dict[str, Any]] | None) -> str:
    """停止时的**确定性**文案：已完成/未执行分别是哪几步。

    必须由服务端生成，不能交给模型转述——否则会出现"我停下了"却说不清停了哪儿。
    """
    plan = plan or []
    if not plan:
        return "已按你的要求停止（本轮还没有步骤开始执行）。"
    done = [str(s.get("step", "?")) for s in plan if s.get("status") == "completed"]
    failed = [str(s.get("step", "?")) for s in plan if s.get("status") == "error"]
    pending = [str(s.get("step", "?")) for s in plan if s.get("status") not in ("completed", "error")]

    parts = ["已按你的要求停止。"]
    if done:
        parts.append(f"已完成 Step {'、'.join(done)}。")
    if failed:
        parts.append(f"Step {'、'.join(failed)} 失败。")
    if pending:
        parts.append(f"Step {'、'.join(pending)} 未执行（下次可以直接让我继续）。")
    else:
        parts.append("本次计划的步骤都已执行完。")
    return "".join(parts)
