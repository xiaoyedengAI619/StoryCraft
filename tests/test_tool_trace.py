"""工具调用轨迹（入参 + 结果）的回归测试。

背景：执行器过去只回传工具**名字**列表（`tool_calls=["save_chapter"]`），前端的
`ToolCallTrace` 面板因此从来拿不到数据——用户看不到"传了什么参数、返回了什么"，
出问题只能翻后端日志。这里覆盖轨迹的构造、裁剪、随计划落库与 SSE 上报。
"""
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, ToolMessage

from app.core import plan_execute, plan_view, react_executor
from app.tools.results import tool_receipt


def _ai_call(call_id: str, name: str, args: dict) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"id": call_id, "name": name, "args": args}])


# ── 轨迹构造 ──


def test_build_trace_joins_call_and_result_by_id():
    messages = [
        _ai_call("c1", "get_chapter_detail", {"chapter_number": 3}),
        ToolMessage(content="第 3 章正文……", tool_call_id="c1", name="get_chapter_detail"),
        _ai_call("c2", "save_chapter", {"chapter_number": 3, "content": "新正文"}),
        ToolMessage(content="已保存第 3 章", tool_call_id="c2", name="save_chapter"),
    ]
    trace = react_executor._build_tool_trace(messages)

    assert [t["tool"] for t in trace] == ["get_chapter_detail", "save_chapter"]
    assert trace[0]["args"] == {"chapter_number": 3}
    assert trace[0]["result"] == "第 3 章正文……"
    assert trace[0]["status"] == "done"
    # 同一批里第二条调用不能被第一条的回执覆盖
    assert trace[1]["result"] == "已保存第 3 章"


def test_build_trace_marks_failures_and_unverified():
    messages = [
        _ai_call("c1", "apply_chapter_patch", {"chapter_number": 3}),
        ToolMessage(content=tool_receipt("error", "找不到匹配的原文"), tool_call_id="c1",
                    name="apply_chapter_patch"),
        _ai_call("c2", "save_chapter", {"chapter_number": 4}),
        ToolMessage(content=tool_receipt("unverified", "写入后回读失败", write_may_have_occurred=True),
                    tool_call_id="c2", name="save_chapter"),
    ]
    trace = react_executor._build_tool_trace(messages)

    assert [t["status"] for t in trace] == ["error", "unverified"]


def test_build_trace_keeps_orphan_result():
    """没有对应调用的回执也要留下，不能因为对不上 ID 就丢掉这次执行。"""
    trace = react_executor._build_tool_trace([
        ToolMessage(content="孤立回执", tool_call_id="unknown", name="query_character"),
    ])
    assert len(trace) == 1
    assert trace[0]["tool"] == "query_character" and trace[0]["result"] == "孤立回执"


async def test_single_tool_path_records_args(monkeypatch):
    """直接调用单个工具（不经 ReAct）时也必须带轨迹。"""
    args_seen = {}

    class _Tool:
        async def ainvoke(self, args):
            args_seen.update(args)
            return "已保存第 3 章"

    monkeypatch.setattr(react_executor, "get_tool", lambda name: _Tool())
    monkeypatch.setattr(react_executor, "get_level", lambda name: 2)

    executor = react_executor.ReActExecutor.__new__(react_executor.ReActExecutor)
    result = await executor._execute_single_tool(
        "proj_1",
        {"tool": "save_chapter", "args": {"chapter_number": 3}, "permission_level": 2},
    )

    assert result["status"] == "completed"
    entry = result["tool_trace"][0]
    assert entry["tool"] == "save_chapter" and entry["status"] == "done"
    assert entry["result"] == "已保存第 3 章"
    # 轨迹里的入参要与真正传给工具的入参一致（含注入的 project_id）
    assert entry["args"] == args_seen == {"chapter_number": 3, "project_id": "proj_1"}


async def test_single_tool_failure_records_trace(monkeypatch):
    monkeypatch.setattr(react_executor, "get_level", lambda name: 1)
    monkeypatch.setattr(react_executor, "get_tool", lambda name: None)

    executor = react_executor.ReActExecutor.__new__(react_executor.ReActExecutor)
    result = await executor._execute_single_tool("p", {"tool": "not_a_tool", "args": {}})

    assert result["status"] == "error"
    assert result["tool_trace"][0]["status"] == "error"
    assert "工具不存在" in result["tool_trace"][0]["result"]


# ── 视图裁剪 ──


def test_trace_view_trims_long_args_and_results():
    view = plan_view.trace_view([{
        "tool": "update_chapter_content",
        "args": {"chapter_number": 3, "content": "正" * 100_000},
        "result": "已保存" * 1000,
        "status": "done",
    }])
    entry = view[0]
    assert entry["args"]["chapter_number"] == 3
    # content 是整章正文：列表接口不能把它整段传出去，但要说明原本有多长
    assert len(entry["args"]["content"]) < plan_view.ARG_VALUE_CHARS + 40
    assert "共 100000 字符" in entry["args"]["content"]
    assert len(entry["result_excerpt"]) == plan_view.RESULT_EXCERPT_CHARS
    assert entry["result_chars"] == 3000


def test_trace_view_unwraps_receipt():
    view = plan_view.trace_view([{
        "tool": "save_chapter", "args": {}, "status": "done",
        "result": tool_receipt("success", "第 3 章已保存（4120 字）"),
    }])
    assert view[0]["result_status"] == "success"
    assert view[0]["result_excerpt"] == "第 3 章已保存（4120 字）"


def test_step_view_exposes_tool_trace():
    view = plan_view.plan_view({
        "plan": [{
            "step": 1, "tool": "save_chapter", "description": "保存", "status": "completed",
            "tool_calls": ["save_chapter"],
            "tool_trace": [{"tool": "save_chapter", "args": {"chapter_number": 3},
                            "result": "已保存", "status": "done"}],
        }],
    })
    trace = view["steps"][0]["tool_trace"]
    assert view["steps"][0]["tool_call_count"] == 1
    assert trace[0]["tool"] == "save_chapter" and trace[0]["args"] == {"chapter_number": 3}


def test_trace_view_tolerates_missing_or_broken_data():
    assert plan_view.trace_view(None) == []
    assert plan_view.trace_view(["不是字典"]) == []
    assert plan_view.trace_view([{"tool": "x", "args": "不是字典", "result": None}]) == [
        {"tool": "x", "args": {}, "status": "done", "result_status": "",
         "result_excerpt": "", "result_chars": 0}
    ]


# ── 落地：随计划进 checkpoint ──


async def test_execute_step_stores_trace_in_plan(monkeypatch):
    trace = [{"tool": "save_chapter", "args": {"chapter_number": 3},
              "result": "已保存", "status": "done"}]

    class _Executor:
        async def execute_step(self, project_id, step, plan_context):
            return {"status": "completed", "result": "已保存",
                    "tool_calls": ["save_chapter"], "tool_trace": trace}

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: _Executor())

    result = await plan_execute.execute_step_node({
        "project_id": "p", "tool_calls_total": 0,
        "plan": [{"step": 1, "tool": "save_chapter", "description": "保存", "permission_level": 2}],
        "current_step": 0,
    })

    assert result["plan"][0]["tool_trace"] == trace
    assert result["current_step"] == 1


def test_chat_stream_reports_trace_in_step_done():
    """SSE 的 step_done 必须带上轨迹。

    这是接线检查：事件是在路由的 async generator 里拼出来的，
    单独跑图拿不到这一步，所以只断言发送语句里带了 tool_trace
    （值本身的行为已由上面的 trace_view 测试覆盖）。
    """
    from app.api import conversation_routes

    source = inspect.getsource(conversation_routes.send_message_stream)
    assert "'tool_trace': trace_view(step.get('tool_trace'))" in source


def test_resume_stream_reports_trace_in_step_done():
    from app.agents.conversation import ConversationAgent

    source = inspect.getsource(ConversationAgent.resume_with_approval_stream)
    assert '"tool_trace": trace_view(step.get("tool_trace"))' in source
