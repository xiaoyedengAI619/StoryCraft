"""HITL 重复执行防护（审计 S6 + 研究里点名的头号坑）。

LangGraph 的 checkpoint 只保证"状态可恢复"，不保证副作用只执行一次：
从最后一个 checkpoint 重放时会重新进入节点。若该步骤上次已经写成功，重放就是"写两遍"。
另外同一份计划若被两次入队（列表里两个 pending），用户各点一次确认也会执行两遍。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api.conversation_routes import _merge_proposals, _proposal_key
from app.core import plan_execute
from app.pydantic_models.conversation_models import TaskProposal


def _proposal(title: str, plan: list) -> TaskProposal:
    return TaskProposal(intent="request_generation", title=title, description="写第3章", params={"plan": plan})


PLAN = [
    {"step": 1, "tool": "get_outline", "args": {"project_id": "p"}, "status": "pending"},
    {"step": 2, "tool": "save_chapter", "args": {"project_id": "p", "chapter_number": 3}, "status": "pending"},
]


# ── 计划指纹与去重 ──

def test_same_plan_has_same_fingerprint_even_with_different_titles():
    a = _proposal("写第3章正文", PLAN)
    b = _proposal("生成第3章", [dict(step) for step in PLAN])   # 标题不同、计划相同
    assert _proposal_key(a) == _proposal_key(b)


def test_different_plan_has_different_fingerprint():
    other = [dict(PLAN[0]), {**PLAN[1], "args": {"project_id": "p", "chapter_number": 4}}]
    assert _proposal_key(_proposal("写第3章", PLAN)) != _proposal_key(_proposal("写第4章", other))


def test_merge_keeps_one_copy_per_plan():
    existing = [_proposal("写第3章正文", PLAN)]
    incoming = [_proposal("生成第3章", [dict(step) for step in PLAN])]
    merged = _merge_proposals(existing, incoming)
    assert len(merged) == 1, "同一份计划不应入队两次（否则确认两遍＝执行两遍）"


def test_merge_adds_genuinely_new_plan():
    existing = [_proposal("写第3章", PLAN)]
    other = [dict(PLAN[0]), {**PLAN[1], "args": {"project_id": "p", "chapter_number": 5}}]
    merged = _merge_proposals(existing, [_proposal("写第5章", other)])
    assert len(merged) == 2


def test_merge_drops_finished_proposals():
    done = _proposal("写第3章", PLAN)
    done.status = "executed"
    merged = _merge_proposals([done], [])
    assert merged == []


# ── 步骤重放保护 ──

async def test_completed_step_is_not_replayed(monkeypatch):
    """已完成的步骤在重放时必须跳过 —— 否则写操作会执行两遍。"""
    executor = SimpleNamespace(
        execute_step=AsyncMock(side_effect=AssertionError("已完成的步骤不应再次执行")),
        _execute_with_react=AsyncMock(),
    )
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: executor)

    plan = [{**PLAN[1], "status": "completed", "result": "第 3 章已保存"}]
    result = await plan_execute.execute_step_node({"plan": plan, "current_step": 0, "project_id": "p"})

    assert result["current_step"] == 1
    executor.execute_step.assert_not_awaited()


async def test_pending_step_still_executes(monkeypatch):
    executor = SimpleNamespace(
        execute_step=AsyncMock(return_value={"status": "completed", "result": "ok"}),
        _execute_with_react=AsyncMock(),
    )
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: executor)

    plan = [dict(PLAN[0])]
    result = await plan_execute.execute_step_node({"plan": plan, "current_step": 0, "project_id": "p"})

    executor.execute_step.assert_awaited_once()
    assert result["current_step"] == 1


# ── 任务执行入口：无中断时不得走 resume（会整图重跑）──

def test_execute_task_source_does_not_resume_without_interrupt():
    import inspect

    from app.api import conversation_routes

    source = inspect.getsource(conversation_routes)
    # "没有挂起的 interrupt" 之后应该走直接执行，而不是再调 resume
    marker = source.find("无 pending interrupt")
    assert marker != -1
    tail = source[marker:marker + 800]
    assert "resume_with_approval" not in tail.split("最终回退")[0]


def test_execute_task_rejects_non_pending_status():
    """已执行/已取消的提案不能再次执行（防 UI 双击）。"""
    import inspect

    from app.api import conversation_routes

    source = inspect.getsource(conversation_routes.execute_task)
    assert 'proposal.status not in ("pending", "approved")' in source
