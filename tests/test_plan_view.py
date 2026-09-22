"""计划持久化展示的回归测试。

背景：计划本来就存在 LangGraph checkpoint 里，但过去只在本轮的 SSE 事件里出现过——
刷新页面、切走再回来，界面上没有任何"上一轮做到哪一步"的痕迹；而且入口节点
`reset_turn` 会在下一条消息到来时清空 `plan`，连规划器都对上一轮失忆，
会把同一个失败动作再规划一遍。

这里覆盖三件事：
1. `plan_view` 的序列化（状态归一 / 结果截断 / 未完成统计 / 待确认标志）；
2. `reset_turn` 留档上一轮计划，`make_plan` 把它注入提示词；
3. `GET /conversations/{session_id}/plan` 接口的返回与错误路径。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.core import plan_execute, plan_view


# ── plan_view 序列化 ──


def test_step_view_normalizes_state_and_receipt():
    from app.tools.results import tool_receipt

    view = plan_view.plan_view({
        "plan": [
            {"step": 1, "tool": "get_chapter_detail", "description": "读正文",
             "status": "completed", "result": "第 3 章正文……"},
            {"step": 2, "tool": "apply_chapter_patch", "description": "改写",
             "status": "error", "result": tool_receipt("error", "找不到匹配文本")},
            {"step": 3, "tool": "save_chapter", "description": "保存",
             "status": "completed", "outcome_status": "unverified",
             "result": tool_receipt("unverified", "写入后回读失败")},
            {"step": 4, "tool": "extract_entities", "description": "注册实体"},
        ],
        "project_id": "p1", "current_step": 2,
    })

    states = [s["state"] for s in view["steps"]]
    assert states == ["completed", "error", "unverified", "pending"]
    # 机器回执的 status 与展示文字分开取，界面不需要看 JSON
    assert view["steps"][1]["result_status"] == "error"
    assert view["steps"][1]["result_excerpt"] == "找不到匹配文本"
    assert view["progress"] == {
        "total": 4, "pending": 1, "completed": 1, "error": 1, "unverified": 1,
    }
    # 待核验的写操作也算"未完成"，不能算成功
    assert view["unfinished_steps"] == [3, 4]


def test_plan_view_truncates_long_result():
    """结果里可能是整章正文：列表接口不能把正文当元数据传出去。"""
    view = plan_view.plan_view({
        "plan": [{"step": 1, "tool": "get_chapter_detail", "description": "读正文",
                  "status": "completed", "result": "正" * 200_000}],
    })
    step = view["steps"][0]
    assert len(step["result_excerpt"]) == plan_view.RESULT_EXCERPT_CHARS
    assert step["result_chars"] == 200_000


def test_plan_view_empty_and_flags():
    empty = plan_view.plan_view(None)
    assert empty["has_plan"] is False and empty["steps"] == []
    assert empty["flags"]["awaiting_approval"] is False

    view = plan_view.plan_view(
        {"plan": [{"step": 1, "tool": "x", "description": "d"}], "budget_exceeded": "已超时"},
        has_interrupt=True,
    )
    assert view["flags"]["awaiting_approval"] is True
    assert view["flags"]["budget_exceeded"] == "已超时"
    assert plan_view.unfinished_summary(view) == "因预算暂停：已超时；1 步未执行"


# ── 上一轮计划：留档 + 注入规划器 ──


def test_reset_turn_keeps_previous_plan():
    state = {
        "plan": [{"step": 1, "tool": "save_chapter", "description": "保存第 3 章",
                  "status": "error", "result": "写入失败"}],
        "user_message": "保存第 3 章",
    }
    patch = plan_execute.reset_turn_node(state)
    assert patch["plan"] == []
    assert patch["previous_plan"] == state["plan"]


def test_reset_turn_without_plan_clears_history():
    """纯聊天轮之后不该残留更早的计划（否则规划器会看到过期上下文）。"""
    patch = plan_execute.reset_turn_node({"previous_plan": [{"step": 1}]})
    assert patch["plan"] == [] and patch["previous_plan"] == []


def test_previous_plan_hint_only_when_unfinished():
    assert plan_view.previous_plan_hint({}) == ""
    assert plan_view.previous_plan_hint({"previous_plan": []}) == ""

    done = {"previous_plan": [
        {"step": 1, "tool": "save_chapter", "description": "保存", "status": "completed", "result": "ok"},
    ]}
    assert plan_view.previous_plan_hint(done) == ""

    # 全成功但"尽力了却半途"的情况：待核验不算成功，必须提醒
    unverified = {"previous_plan": [
        {"step": 1, "tool": "save_chapter", "description": "保存", "status": "completed",
         "outcome_status": "unverified", "result": "回读失败"},
    ]}
    hint = plan_view.previous_plan_hint(unverified)
    assert "待核验 1 步" in hint and "不要直接重写" in hint

    # 只失败一步（且是最后一步，没有剩余步骤）也必须提醒：
    # 这一轮不能把"上一轮那次写失败"当成已经做过了
    failed = {"previous_plan": [
        {"step": 1, "tool": "save_chapter", "description": "保存", "status": "error", "result": "写入失败"},
    ]}
    assert "失败 1 步" in plan_view.previous_plan_hint(failed)


def test_previous_plan_hint_lists_failed_steps_with_target():
    hint = plan_view.previous_plan_hint({"previous_plan": [
        {"step": 1, "tool": "get_chapter_detail", "description": "读第 3 章", "status": "completed",
         "result": "ok"},
        {"step": 2, "tool": "apply_chapter_patch", "description": "改写结尾", "status": "error",
         "arg_hint": "chapter_number=3", "result": "找不到匹配的原文"},
        {"step": 3, "tool": "save_chapter", "description": "保存"},
    ]})
    assert "共 3 步" in hint and "失败 1 步" in hint
    assert "步骤2 ❌ 改写结尾" in hint
    # 关键参数必须带上：否则模型不知道上一轮动的是哪一章
    assert "目标: chapter_number=3" in hint
    assert "已完成且成功的步骤不要重复执行" in hint


def test_previous_plan_hint_caps_listed_steps():
    hint = plan_view.previous_plan_hint({"previous_plan": [
        {"step": i, "tool": "t", "description": f"第{i}步"} for i in range(1, 11)
    ]})
    assert hint.count("- 步骤") == plan_view.HINT_MAX_STEPS
    assert "另有 4 步未列出" in hint


async def test_make_plan_prompt_includes_previous_plan(monkeypatch):
    """上一轮执行情况必须进规划器提示词：否则模型对"上次没做完"完全失忆。"""
    captured = {}

    class _Structured:
        async def ainvoke(self, messages):
            captured["messages"] = messages
            raise RuntimeError("stop here")  # 只需拿到提示词

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: SimpleNamespace(
        lc_model=SimpleNamespace(with_structured_output=lambda schema: _Structured())
    ))

    state = {
        "intent": "request_generation", "user_message": "继续改第 3 章",
        "project_id": "p", "plan_rejection_reason": "",
        "previous_plan": [{"step": 1, "tool": "apply_chapter_patch",
                           "description": "改写结尾", "status": "error", "result": "失败"}],
    }
    try:
        await plan_execute.make_plan_node(state)
    except Exception:
        pass
    prompt = captured["messages"][-1][1]
    assert "上一轮执行情况" in prompt and "改写结尾" in prompt


async def test_make_plan_prompt_omits_hint_when_nothing_left(monkeypatch):
    captured = {}

    class _Structured:
        async def ainvoke(self, messages):
            captured["messages"] = messages
            raise RuntimeError("stop here")

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: SimpleNamespace(
        lc_model=SimpleNamespace(with_structured_output=lambda schema: _Structured())
    ))
    try:
        await plan_execute.make_plan_node({
            "intent": "request_generation", "user_message": "再写一章",
            "project_id": "p", "plan_rejection_reason": "",
            "previous_plan": [{"step": 1, "tool": "t", "description": "写完了",
                               "status": "completed", "result": "ok"}],
        })
    except Exception:
        pass
    assert "上一轮执行情况" not in captured["messages"][-1][1]


async def test_reset_turn_channel_persists_previous_plan():
    """previous_plan 必须是真实存在的 state 通道。

    如果 TypedDict 里漏了这个键，LangGraph 会**静默丢掉**这个更新：
    测试全绿、界面永远空着，属于最难查的一类问题。
    """
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, StateGraph

    graph = StateGraph(plan_execute.PlanExecuteState)
    graph.add_node("reset_turn", plan_execute.reset_turn_node)
    graph.set_entry_point("reset_turn")
    graph.add_edge("reset_turn", END)
    compiled = graph.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "t1"}}

    await compiled.aupdate_state(config, {"plan": [
        {"step": 1, "tool": "save_chapter", "description": "保存第 3 章", "status": "error"},
    ]})
    await compiled.ainvoke({"user_message": "继续"}, config)
    state = await compiled.aget_state(config)

    assert state.values["plan"] == []
    assert state.values["previous_plan"][0]["description"] == "保存第 3 章"


# ── 接口 ──


def _request_with_graph(graph):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(conversation_graph=graph)))


async def test_plan_endpoint_returns_checkpointed_plan():
    from app.api import conversation_routes

    snapshot = SimpleNamespace(
        values={"plan": [{"step": 1, "tool": "save_chapter", "description": "保存第 3 章",
                          "status": "completed", "result": "已保存"}],
                "user_message": "保存第 3 章"},
        tasks=[],
    )
    graph = SimpleNamespace(aget_state=AsyncMock(return_value=snapshot))
    conversation_routes._sessions["s1"] = SimpleNamespace(project_id="p")
    try:
        result = await conversation_routes.get_plan("s1", request=_request_with_graph(graph))
    finally:
        conversation_routes._sessions.pop("s1", None)

    assert result["success"] is True
    data = result["data"]
    assert data["has_plan"] is True and data["user_message"] == "保存第 3 章"
    assert data["steps"][0]["state"] == "completed"
    # thread_id 必须是会话 id（与聊天路径共用同一份 checkpoint）
    assert graph.aget_state.await_args.args[0] == {"configurable": {"thread_id": "s1"}}


async def test_plan_endpoint_reports_pending_approval():
    from app.api import conversation_routes

    snapshot = SimpleNamespace(
        values={"plan": [{"step": 1, "tool": "save_chapter", "description": "保存"}]},
        tasks=[SimpleNamespace(interrupts=[object()])],
    )
    graph = SimpleNamespace(aget_state=AsyncMock(return_value=snapshot))
    conversation_routes._sessions["s1"] = SimpleNamespace(project_id="p")
    try:
        result = await conversation_routes.get_plan("s1", request=_request_with_graph(graph))
    finally:
        conversation_routes._sessions.pop("s1", None)
    assert result["data"]["flags"]["awaiting_approval"] is True


async def test_plan_endpoint_unknown_session_raises_404():
    from app.api import conversation_routes

    with pytest.raises(HTTPException) as exc:
        await conversation_routes.get_plan("nope", request=_request_with_graph(None))
    assert exc.value.status_code == 404


async def test_plan_endpoint_without_graph_raises_503():
    from app.api import conversation_routes

    conversation_routes._sessions["s1"] = SimpleNamespace(project_id="p")
    try:
        with pytest.raises(HTTPException) as exc:
            await conversation_routes.get_plan("s1", request=_request_with_graph(None))
    finally:
        conversation_routes._sessions.pop("s1", None)
    assert exc.value.status_code == 503


async def test_plan_endpoint_survives_checkpoint_error():
    """checkpoint 读不出来时给 503，不能让接口 500 把前端卡死。"""
    from app.api import conversation_routes

    graph = SimpleNamespace(aget_state=AsyncMock(side_effect=RuntimeError("db locked")))
    conversation_routes._sessions["s1"] = SimpleNamespace(project_id="p")
    try:
        with pytest.raises(HTTPException) as exc:
            await conversation_routes.get_plan("s1", request=_request_with_graph(graph))
    finally:
        conversation_routes._sessions.pop("s1", None)
    assert exc.value.status_code == 503
