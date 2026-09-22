"""批次 1「安全止损」的验收测试。

两件事：
1. **审查禁写**：没有服务端授权记录时，任何评分都不能触发正文写入（低分只给建议）；
2. 验收要**走真实执行链**（真 LangGraph + 内存检查点 + 记录调用的执行器），
   断言"没有发生写入"——不只是检查计划里有没有写工具字段。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import plan_execute
from app.core.plan_execute import PlanExecuteState


def _low_score_review_step(chapter: int = 2) -> dict:
    return {
        "step": 1, "tool": "review_chapter_quality", "description": "质量审查",
        "args": {"chapter_number": chapter}, "status": "completed", "permission_level": 2,
        "result": f"质量审查结果（第 {chapter} 章）：总分 50",
        "receipt_data": {"total_score": 50.0, "dimension_scores": {}, "key_issues": []},
    }


class _RecordingExecutor:
    """记录被派发的工具；不碰文件与数据库。"""

    def __init__(self):
        self.calls: list[str] = []

    async def execute_step(self, project_id, step, plan_context):
        name = step.get("tool") or "<react>"
        self.calls.append(name)
        return {"status": "completed", "result": f"[recording] {name}", "tool_calls": [name]}

    async def _execute_with_react(self, project_id, step, plan_context):
        self.calls.append("<react>")
        return {"status": "completed", "result": "[recording] react", "tool_calls": []}


WRITE_TOOLS = {"save_chapter", "update_chapter_content", "apply_chapter_patch",
               "generate_chapter_content", "delete_chapter", "rollback_chapter"}


def _real_loop(recorder: _RecordingExecutor, monkeypatch):
    """用真实节点与真实路由搭一个执行循环图（只有 LLM 相关节点被排除）。"""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: recorder)

    calls: list[list] = []

    async def _summary_llm(messages):
        # 记录下来：以前这里因 SimpleNamespace 未在模块级导入而抛 NameError，
        # 被汇总节点的 except 吞掉 → 测试实际走的是异常兜底，汇报链路根本没被验证
        calls.append(list(messages))
        return SimpleNamespace(content="汇报：本轮已完成。")

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: SimpleNamespace(
        lc_model=SimpleNamespace(ainvoke=_summary_llm)
    ))

    graph = StateGraph(PlanExecuteState)
    graph.add_node("execute_step", plan_execute.execute_step_node)
    graph.add_node("inject_rewrite", plan_execute.inject_rewrite_node)
    graph.add_node("aggregate_response", plan_execute.aggregate_response_node)
    graph.set_entry_point("execute_step")
    graph.add_conditional_edges("execute_step", plan_execute.route_next_step, {
        "next": "execute_step",
        "rewrite": "inject_rewrite",
        "done": "aggregate_response",
        "budget": "aggregate_response",
        "stopped": "aggregate_response",
        "error": END,
    })
    graph.add_edge("inject_rewrite", "execute_step")
    graph.add_edge("aggregate_response", END)
    return graph.compile(checkpointer=MemorySaver()), calls


async def test_low_score_without_authorization_writes_nothing(monkeypatch):
    """未授权：低分不得追加任何写步骤，也不得派发任何写工具。"""
    from types import SimpleNamespace

    recorder = _RecordingExecutor()
    graph, llm_calls = _real_loop(recorder, monkeypatch)

    state = {
        "project_id": "p", "session_id": "s1", "tool_calls_total": 0, "turn_started_at": 0,
        "plan": [_low_score_review_step(2)], "current_step": 1, "intent": "request_analysis",
    }
    final = await graph.ainvoke(state, {"configurable": {"thread_id": "t-unauth"}})

    tools = [s.get("tool") for s in final["plan"]]
    assert not (set(tools) & WRITE_TOOLS), f"未授权却注入了写步骤: {tools}"
    assert not (set(recorder.calls) & WRITE_TOOLS), f"未授权却派发了写工具: {recorder.calls}"
    # 汇报链路本身必须真的被走到（不能靠异常兜底的默认文案蒙过去）
    assert llm_calls, "汇总用的模型替身没有被调用，说明走的是异常兜底"
    # 措辞只能声明"未追加自动重写"——本轮到底改没改正文要看工具回执
    assert "未追加自动重写" in final["final_response"]
    assert "没有改动正文" not in final["final_response"]


async def test_low_score_with_authorization_does_inject(monkeypatch):
    """授权（服务端置位）时才允许追加重写步骤——证明开关就是那个字段。"""
    recorder = _RecordingExecutor()
    graph, _calls = _real_loop(recorder, monkeypatch)

    state = {
        "project_id": "p", "session_id": "s1", "tool_calls_total": 0, "turn_started_at": 0,
        "plan": [_low_score_review_step(2)], "current_step": 1, "intent": "request_analysis",
        "rewrite_authorized": True,
    }
    final = await graph.ainvoke(state, {"configurable": {"thread_id": "t-auth"}})

    tools = [s.get("tool") for s in final["plan"]]
    assert "generate_chapter_content" in tools, f"已授权却没注入重写步骤: {tools}"
    assert "save_chapter" in tools or "generate_chapter_content" in recorder.calls


async def test_historical_checkpoint_without_flag_is_denied(monkeypatch):
    """旧 checkpoint 没有 rewite_authorized 字段 → 默认拒绝（不能因为"字段缺失"放行）。"""
    state = {"plan": [_low_score_review_step(3)], "current_step": 1}
    assert plan_execute.route_next_step(state) == "done"
    assert "rewrite_authorized" not in state


async def test_reset_turn_defaults_to_unauthorized():
    patch = plan_execute.reset_turn_node({})
    assert patch["rewrite_authorized"] is False


async def test_flag_cannot_come_from_plan_json(monkeypatch):
    """模型在计划里自报 rewrite_authorized 无效：它只从图状态（服务端）读取。"""
    state = {
        "plan": [{
            **_low_score_review_step(2),
            "args": {"chapter_number": 2, "rewrite_authorized": True},  # 模型塞的参数
        }],
        "current_step": 1,
    }
    assert plan_execute.route_next_step(state) == "done"
