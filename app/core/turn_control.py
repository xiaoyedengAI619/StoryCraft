"""运行中打断（用户点"停止"）信号，支持同机多进程协作。

为什么需要：以前只能在**计划确认阶段**拒绝整份计划；一旦开始执行就只能等它跑完。
dsh 式 agent 必须能中途叫停，并且停下时**如实说明**停在哪一步。

同机多进程共用数据库旁的会话锁；停止信号按"本轮唯一轮次标识"投递，
只对当前轮生效，上一轮迟到的停止不会污染下一轮。
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from filelock import FileLock, Timeout
from typing import Any

_stop_requested: set[str] = set()
_lock = threading.Lock()

#: 正在执行的会话（同一会话同一时刻只允许一轮）
_active_turns: set[str] = set()


_process_locks: dict[str, FileLock] = {}


@dataclass(frozen=True)
class _TurnSignal:
    """当前轮次的跨进程信号位置（轮次标识编码在文件名里）。"""

    token: str
    key: str
    directory: Path
    turn_marker: Path
    stop_marker: Path


#: 本进程正在执行的轮次信号（仅 begin_turn 提供了 db_path 时存在）
_turn_signals: dict[str, _TurnSignal] = {}


def _session_key(session_id: str) -> str:
    return sha256(session_id.encode()).hexdigest()


def _signal_location(db_path: str, session_id: str) -> tuple[Path, str]:
    """返回数据库旁的轮次信号目录与会话哈希键。"""
    db_file = Path(db_path).resolve()
    directory = db_file.with_name(db_file.name + ".turns")
    return directory, _session_key(session_id)


def _unlink_quiet(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        # 文件已不存在或被并发清理都不影响语义
        pass


def _cleanup_signal_files(directory: Path, key: str) -> None:
    """清理该会话遗留的轮次/停止标记。

    只在持有会话互斥锁（begin_turn ／ end_turn）时调用，
    避免误删其他进程刚发布的新轮标识。
    """
    for pattern in (f"{key}.turn.*", f"{key}.stop.*"):
        try:
            matches = list(directory.glob(pattern))
        except OSError:
            matches = []
        for path in matches:
            _unlink_quiet(path)


def begin_turn(session_id: str, db_path: str | None = None) -> bool:
    """尝试开始一轮执行；已有轮在执行时返回 False（**不排队**）。

    为什么要互斥：同一会话并发两轮会让同一批步骤各跑一遍——重复写正文、重复注册实体，
    而且两条流都会往同一个 checkpoint 写，最终状态取决于谁后写。
    文件锁由操作系统在进程退出时释放，长任务无需持有 SQLite 写事务。

    持锁成功后发布本轮唯一轮次标识（文件名携带随机令牌），跨进程的
    ``request_stop`` 据此向当前轮投递停止；同时清理上一轮（含异常退出遗留）
    的标记，保证旧轮次的停止不会污染新轮。
    """
    if not session_id:
        return True
    with _lock:
        if session_id in _active_turns:
            return False
        guard: FileLock | None = None
        signal: _TurnSignal | None = None
        if db_path and db_path != ":memory:":
            directory, key = _signal_location(db_path, session_id)
            directory.mkdir(parents=True, exist_ok=True)
            guard = FileLock(directory / f"{key}.lock", timeout=0, thread_local=False)
            try:
                guard.acquire()
            except Timeout:
                return False
            # 已独占该会话：先清掉上一轮可能遗留的轮次/停止标记
            _cleanup_signal_files(directory, key)
            token = uuid.uuid4().hex
            signal = _TurnSignal(
                token=token,
                key=key,
                directory=directory,
                turn_marker=directory / f"{key}.turn.{token}",
                stop_marker=directory / f"{key}.stop.{token}",
            )
            try:
                # 用文件名携带轮次标识，发布后无需再改写内容
                signal.turn_marker.touch()
            except OSError:
                guard.release()
                raise
            _process_locks[session_id] = guard
            _turn_signals[session_id] = signal
        _stop_requested.discard(session_id)
        _active_turns.add(session_id)
        return True


def end_turn(session_id: str) -> None:
    """一轮结束（正常、报错、客户端断开都要调用，否则这个会话再也发不出消息）。"""
    if not session_id:
        return
    with _lock:
        guard = _process_locks.pop(session_id, None)
        signal = _turn_signals.pop(session_id, None)
        _active_turns.discard(session_id)
        _stop_requested.discard(session_id)
        if signal is not None:
            # 必须仍持有会话互斥锁时清理，避免误删下一轮刚发布的标记
            _cleanup_signal_files(signal.directory, signal.key)
        if guard is not None:
            guard.release()


def is_turn_active(session_id: str) -> bool:
    if not session_id:
        return False
    with _lock:
        return session_id in _active_turns


def request_stop(session_id: str, db_path: str | None = None) -> bool:
    """只向取到的轮次投递，投递期间即使换轮也不按会话补发。"""
    if not session_id:
        return False
    if not db_path or db_path == ":memory:":
        with _lock:
            _stop_requested.add(session_id)
        return True

    directory, key = _signal_location(db_path, session_id)
    try:
        markers = [p for p in directory.iterdir() if p.name.startswith(f"{key}.turn.")]
    except FileNotFoundError:
        return False
    if len(markers) != 1:
        return False
    marker = markers[0]
    token = marker.name.rsplit(".", 1)[-1]
    # 崩溃遗留的标记不代表执行仍在进行。能拿到锁说明没有执行者。
    try:
        with FileLock(directory / f"{key}.lock", timeout=0):
            return False
    except Timeout:
        pass
    if not marker.is_file():
        return False
    stop = directory / f"{key}.stop.{token}"
    stop.touch(exist_ok=True)
    if not marker.is_file():
        _unlink_quiet(stop)
        return False
    return True


def is_stop_requested(session_id: str) -> bool:
    if not session_id:
        return False
    with _lock:
        if session_id in _stop_requested:
            return True
        signal = _turn_signals.get(session_id)
    if signal is None:
        return False
    # 只认本轮令牌对应的停止标记；上一轮遗留/迟到的文件不算
    try:
        return signal.stop_marker.exists()
    except OSError:
        return False


def clear_stop(session_id: str) -> None:
    """清除标记（一轮结束后调用，避免影响下一轮）。"""
    if not session_id:
        return
    with _lock:
        _stop_requested.discard(session_id)
        signal = _turn_signals.get(session_id)
        if signal is not None:
            _unlink_quiet(signal.stop_marker)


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
