"""跨进程停止信号回归测试。"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import turn_control as tc

HERE = Path(tc.__file__).resolve().parent


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    return tmp_path


# ---------------------------------------------------------------------------
# 子进程脚本：用真实 Python 进程验证跨进程投递与文件锁互斥
# ---------------------------------------------------------------------------

# 另一进程只负责根据当前轮次投递停止
_CHILD_REQUEST_STOP = """
import sys
import turn_control as tc

tc.request_stop(sys.argv[1], sys.argv[2])
print("REQUESTED", flush=True)
"""

# 子进程持有一轮，等待父进程发来换行后检查自己是否看到停止信号
_CHILD_HOLD = """
import sys
import turn_control as tc

session_id, db_path = sys.argv[1], sys.argv[2]
assert tc.begin_turn(session_id, db_path) is True
print("READY", flush=True)
sys.stdin.readline()
print("STOPPED" if tc.is_stop_requested(session_id) else "RUNNING", flush=True)
tc.end_turn(session_id)
"""

# 子进程开始一轮并给自己投递停止，然后不走 end_turn 直接异常退出
# 用来模拟进程崩溃：锁由操作系统释放，但轮次/停止标记文件遗留
_CHILD_CRASH = """
import os
import sys
import turn_control as tc

session_id, db_path = sys.argv[1], sys.argv[2]
assert tc.begin_turn(session_id, db_path) is True
tc.request_stop(session_id, db_path)
print("READY", flush=True)
os._exit(0)
"""


def _run_child(code: str, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code, *(str(a) for a in args)],
        cwd=str(HERE),
        capture_output=True,
        text=True,
        timeout=30,
    )


def _start_holder(session_id: str, db_path: Path) -> subprocess.Popen[str]:
    proc = subprocess.Popen(
        [sys.executable, "-u", "-c", _CHILD_HOLD, session_id, str(db_path)],
        cwd=str(HERE),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    ready = proc.stdout.readline().strip()
    if ready != "READY":
        stderr = ""
        if proc.poll() is not None:
            stderr = proc.stderr.read()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        raise AssertionError(f"持有轮次的子进程未就绪: {ready!r} {stderr!r}")
    return proc


def _stop_holder(proc: subprocess.Popen[str]) -> str:
    """让子进程结束等待并返回它的观察结果。"""
    proc.stdin.write("\n")
    proc.stdin.flush()
    result = proc.stdout.readline().strip()
    proc.wait(timeout=10)
    return result


def _signal_location(db_path: Path, session_id: str) -> tuple[Path, str]:
    directory = db_path.with_name(db_path.name + ".turns")
    key = hashlib.sha256(session_id.encode()).hexdigest()
    return directory, key


# ---------------------------------------------------------------------------
# 跨进程停止
# ---------------------------------------------------------------------------


def test_other_process_can_stop_current_round(workdir: Path) -> None:
    db = workdir / "story.db"
    session = "sess-cross-basic"
    assert tc.begin_turn(session, str(db)) is True
    try:
        done = _run_child(_CHILD_REQUEST_STOP, session, db)
        assert done.returncode == 0, done.stderr
        assert done.stdout.strip() == "REQUESTED"
        assert tc.is_stop_requested(session) is True
    finally:
        tc.end_turn(session)

    assert tc.is_stop_requested(session) is False
    # end_turn 必须清理本轮信号文件
    directory, _ = _signal_location(db, session)
    assert list(directory.glob("*.turn.*")) == []
    assert list(directory.glob("*.stop.*")) == []


def test_owner_process_observes_stop_from_another_process(workdir: Path) -> None:
    db = workdir / "story.db"
    session = "sess-cross-owner"
    proc = _start_holder(session, db)
    try:
        # 持有轮次的是子进程，父进程只负责投递停止
        tc.request_stop(session, str(db))
        result = _stop_holder(proc)
        assert result == "STOPPED", result
        assert proc.returncode == 0, proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


# ---------------------------------------------------------------------------
# 会话隔离
# ---------------------------------------------------------------------------


def test_stop_is_isolated_between_sessions(workdir: Path) -> None:
    db = workdir / "story.db"
    first, second = "sess-iso-a", "sess-iso-b"
    assert tc.begin_turn(first, str(db)) is True
    assert tc.begin_turn(second, str(db)) is True
    try:
        done = _run_child(_CHILD_REQUEST_STOP, first, db)
        assert done.returncode == 0, done.stderr
        assert tc.is_stop_requested(first) is True
        assert tc.is_stop_requested(second) is False
    finally:
        tc.end_turn(first)
        tc.end_turn(second)


# ---------------------------------------------------------------------------
# 轮次隔离：上一轮迟到的停止不能污染新轮
# ---------------------------------------------------------------------------


def test_previous_round_stop_does_not_leak_into_next_round(workdir: Path) -> None:
    db = workdir / "story.db"
    session = "sess-round"
    directory, key = _signal_location(db, session)
    turn_prefix = f"{key}.turn."

    assert tc.begin_turn(session, str(db)) is True
    markers = list(directory.glob(f"{turn_prefix}*"))
    assert len(markers) == 1
    old_token = markers[0].name[len(turn_prefix):]
    done = _run_child(_CHILD_REQUEST_STOP, session, db)
    assert done.returncode == 0, done.stderr
    assert tc.is_stop_requested(session) is True
    tc.end_turn(session)
    assert tc.is_stop_requested(session) is False

    assert tc.begin_turn(session, str(db)) is True
    try:
        markers = list(directory.glob(f"{turn_prefix}*"))
        assert len(markers) == 1
        new_token = markers[0].name[len(turn_prefix):]
        assert new_token
        assert new_token != old_token
        assert tc.is_stop_requested(session) is False

        # 模拟上一轮迟到的停止：带着旧轮次令牌创建停止文件
        (directory / f"{key}.stop.{old_token}").touch()
        assert tc.is_stop_requested(session) is False

        # 本轮真正的跨进程停止仍然生效
        done2 = _run_child(_CHILD_REQUEST_STOP, session, db)
        assert done2.returncode == 0, done2.stderr
        assert tc.is_stop_requested(session) is True
    finally:
        tc.end_turn(session)
    assert tc.is_stop_requested(session) is False


# ---------------------------------------------------------------------------
# clear_stop
# ---------------------------------------------------------------------------


def test_clear_stop_removes_cross_process_signal(workdir: Path) -> None:
    db = workdir / "story.db"
    session = "sess-clear"
    assert tc.begin_turn(session, str(db)) is True
    try:
        done = _run_child(_CHILD_REQUEST_STOP, session, db)
        assert done.returncode == 0, done.stderr
        assert tc.is_stop_requested(session) is True

        tc.clear_stop(session)
        assert tc.is_stop_requested(session) is False

        # 清除后仍可再次跨进程投递，并可再次清除
        done2 = _run_child(_CHILD_REQUEST_STOP, session, db)
        assert done2.returncode == 0, done2.stderr
        assert tc.is_stop_requested(session) is True
        tc.clear_stop(session)
        assert tc.is_stop_requested(session) is False
    finally:
        tc.end_turn(session)


# ---------------------------------------------------------------------------
# 无 db_path 的旧行为
# ---------------------------------------------------------------------------


def test_no_db_path_keeps_in_process_behavior() -> None:
    session = "sess-no-db"
    tc.end_turn(session)

    assert tc.begin_turn(session) is True
    assert tc.begin_turn(session) is False
    assert tc.is_turn_active(session) is True
    assert tc.is_stop_requested(session) is False

    tc.request_stop(session)
    assert tc.is_stop_requested(session) is True

    tc.clear_stop(session)
    assert tc.is_stop_requested(session) is False

    tc.request_stop(session)
    tc.end_turn(session)
    assert tc.is_turn_active(session) is False
    assert tc.is_stop_requested(session) is False

    # 旧行为：无活动轮次时 request_stop 也会记录，但新轮 begin_turn 会清掉
    tc.request_stop(session)
    assert tc.is_stop_requested(session) is True
    assert tc.begin_turn(session) is True
    assert tc.is_stop_requested(session) is False
    tc.end_turn(session)


# ---------------------------------------------------------------------------
# FileLock 互斥与异常退出
# ---------------------------------------------------------------------------


def test_file_lock_mutex_blocks_other_process(workdir: Path) -> None:
    db = workdir / "story.db"
    session = "sess-mutex"
    proc = _start_holder(session, db)
    try:
        # 子进程持有 FileLock 时，本进程拿不到同一会话
        assert tc.begin_turn(session, str(db)) is False

        # 其他会话不受影响
        other = "sess-mutex-other"
        assert tc.begin_turn(other, str(db)) is True
        tc.end_turn(other)

        result = _stop_holder(proc)
        assert result == "RUNNING", result
        assert proc.returncode == 0, proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    # 子进程结束释放锁后，本进程可以开始同一会话的新轮
    assert tc.begin_turn(session, str(db)) is True
    tc.end_turn(session)


def test_abnormal_exit_does_not_block_or_pollute_next_round(workdir: Path) -> None:
    db = workdir / "story.db"
    session = "sess-crash"
    done = _run_child(_CHILD_CRASH, session, db)
    assert done.returncode == 0, done.stderr
    assert tc.request_stop(session, str(db)) is False

    # 异常退出：操作系统释放锁；新轮清理遗留标记并发布自己的轮次标识
    assert tc.begin_turn(session, str(db)) is True
    try:
        assert tc.is_turn_active(session) is True
        assert tc.is_stop_requested(session) is False

        done2 = _run_child(_CHILD_REQUEST_STOP, session, db)
        assert done2.returncode == 0, done2.stderr
        assert tc.is_stop_requested(session) is True
    finally:
        tc.end_turn(session)


def test_turn_changes_during_delivery(workdir, monkeypatch):
    """读取到旧轮次后才换轮，不能对新轮次补发会话级停止。"""
    db = str(workdir / "story.db")
    session = "switch"
    original = Path.touch

    def switch_before_delivery(path, *args, **kwargs):
        if ".stop." in path.name:
            tc.end_turn(session)
            assert tc.begin_turn(session, db)
        return original(path, *args, **kwargs)

    assert tc.begin_turn(session, db)
    try:
        monkeypatch.setattr(Path, "touch", switch_before_delivery)
        assert tc.request_stop(session, db) is False
        assert not tc.is_stop_requested(session)
    finally:
        tc.end_turn(session)
