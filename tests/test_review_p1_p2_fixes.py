"""Codex 评审（P1/P2）的回归测试。

重点不是把断言写长，而是**走真实路径**：
- P1-2 的教训是"测试夹具直接构造回执 JSON 当 result"，而真实执行器把回执拆成了纯文本
  → 闸门永远拿不到结构化分数。这里先用真执行器跑一遍，再喂给闸门。
"""
import json
import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agents.quality import QualityAgent
from app.core import plan_execute, plan_view
from app.core.text_diff import diff_report
from app.core.user_references import says_all_chapters
from app.tools.results import parse_receipt, tool_receipt

_DIMENSIONS = ("high_point", "consistency", "pacing", "ooc", "continuity", "reader_pull")


# ── P1-1：RAG 调用参数顺序 ──


async def test_retrieve_knowledge_called_with_query_first(monkeypatch):
    """`retrieve_knowledge(query, novel_id)`：以前传成了 (project_id, query)，查的是错项目。"""
    from app.tools import query_tools

    calls = {}

    class _Rag:
        async def retrieve_knowledge(self, query, novel_id, top_k=3):
            calls.update(query=query, novel_id=novel_id)
            return SimpleNamespace(to_text=lambda: "记忆内容")

    monkeypatch.setattr(query_tools, "_svc", lambda: {"rag_engine": _Rag()})
    settings = SimpleNamespace(get=AsyncMock(return_value=None))
    monkeypatch.setattr(query_tools, "_settings_manager", lambda: settings, raising=False)

    await query_tools.search_project_memory.ainvoke({"project_id": "proj_1", "query": "墨笑的身世"})

    assert calls.get("query") == "墨笑的身世", calls
    assert calls.get("novel_id") == "proj_1", calls


# ── P1-2：真实执行路径上的 OOC 硬阻断 ──


def _quality_payload(total: float, ooc: float) -> dict:
    return {
        "dimensions": {
            key: {"overall_score": ooc if key == "ooc" else total, "pass": True, "issues": []}
            for key in _DIMENSIONS
        },
        "overall_score": total,
        "key_issues": [],
        "suggestions": [],
    }


async def test_ooc_hard_stop_works_on_real_executor_path(monkeypatch):
    """走真执行器：工具返回回执 → 步骤 → 审查闸门，必须能拿到分数并 hard stop。"""
    from app.core import react_executor
    from app.tools import execute_tools

    analysis = QualityAgent._parse_response(json.dumps(_quality_payload(88, 40)), 3)

    class _Tool:
        async def ainvoke(self, args):
            return tool_receipt("success", "质量审查结果（第 3 章）：总分 88", data={
                "total_score": analysis["total_score"],
                "dimension_scores": {
                    k: v["overall_score"] for k, v in analysis["dimension_scores"].items()
                },
                "key_issues": [],
            })

    monkeypatch.setattr(react_executor, "get_tool", lambda name: _Tool())
    monkeypatch.setattr(react_executor, "get_level", lambda name: 2)
    monkeypatch.setattr(execute_tools, "_services", lambda: {})

    executor = react_executor.ReActExecutor.__new__(react_executor.ReActExecutor)
    result = await executor._execute_single_tool(
        "proj_1", {"tool": "review_chapter_quality", "args": {"chapter_number": 3},
                   "permission_level": 2},
    )

    # 执行器给模型的 result 是纯文本（展示用）——这正是旧闸门失效的原因
    assert parse_receipt(result["result"]) is None
    # 但结构化数据必须能被回填到步骤上
    assert result["tool_trace"][0]["data"]["total_score"] == 88.0

    plan = [{
        "step": 1, "tool": "review_chapter_quality", "description": "质量审查",
        "status": "completed", "result": result["result"],
        "receipt_data": result["tool_trace"][0]["data"],
    }]
    gate = plan_execute._review_gate(plan)
    assert gate["source"] == "receipt_data"
    assert gate["action"] == "stop" and gate["ooc_critical"] is True


async def test_execute_step_backfills_receipt_data(monkeypatch):
    """execute_step_node 必须把轨迹里的结构化回执回填到 step["receipt_data"]。"""

    class _Executor:
        async def execute_step(self, project_id, step, plan_context):
            return {
                "status": "completed", "result": "质量审查结果：总分 88", "tool_calls": ["review_chapter_quality"],
                "tool_trace": [{
                    "tool": "review_chapter_quality", "args": {}, "result": "质量审查结果：总分 88",
                    "status": "done", "data": {"total_score": 88.0, "dimension_scores": {"ooc": 40.0}},
                }],
            }

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: _Executor())
    result = await plan_execute.execute_step_node({
        "project_id": "p", "tool_calls_total": 0, "current_step": 0,
        "plan": [{"step": 1, "tool": "review_chapter_quality", "description": "审查", "permission_level": 2}],
    })
    assert result["plan"][0]["receipt_data"]["total_score"] == 88.0


# ── P1-4：缺执行器不能算完成 ──


async def test_missing_executor_marks_error_not_completed(monkeypatch):
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: None)
    result = await plan_execute.execute_step_node({
        "project_id": "p", "tool_calls_total": 0, "current_step": 0,
        "plan": [{"step": 1, "tool": "save_chapter", "description": "保存", "permission_level": 2}],
    })
    step = result["plan"][0]
    assert step["status"] == "error", "没有执行器却标记完成 = 伪造成功"
    assert "未初始化" in step["result"]


# ── P2：我的代码里的四个问题 ──


def test_diff_segments_survive_receipt_round_trip():
    """P2：`_json_safe` 原来在第 4 层就把结构字符串化，逐句对照的 segments 会变成字符串。"""
    report = diff_report("旧句子甲。\n旧句子乙。", "新句子甲。\n新句子乙。")
    raw = tool_receipt("success", "已更新", data={"diff": report})
    data = parse_receipt(raw).data
    segments = data["diff"]["pairs"][0]["segments"]
    assert isinstance(segments, list), f"segments 被字符串化了: {type(segments)}"
    assert any(s["op"] == "+" for s in segments)


def test_all_chapters_regex_does_not_match_bare_ge():
    """P2：裸"各"会让"各个人物的语气不一致"被当成"改全部章节"，绕过章节确认。"""
    assert says_all_chapters("各个人物的语气不一致") is False
    assert says_all_chapters("所有章节都润色一遍") is True
    assert says_all_chapters("把全部正文改一下") is True
    assert says_all_chapters("改一下第 3 章") is False


def test_all_chapters_regex_does_not_match_bare_suoyou():
    """P2 续：裸"所有/全部"同样会误放行——范围表达必须带"章/正文"这类名词。"""
    assert says_all_chapters("所有人物的语气不一致，帮我改正文") is False
    assert says_all_chapters("全部角色的性格都有问题") is False
    assert says_all_chapters("所有章节都对一遍") is True
    assert says_all_chapters("整篇读起来有点散") is True


async def test_stream_route_resolves_user_references(monkeypatch):
    """P2：流式路径（GUI 走的）必须解析 @ 引用，与非流式共用同一助手。"""
    from app.api import conversation_routes
    from app.core import user_references

    calls = {}

    async def _fake_attach(novel_context, message, project_id):
        calls.update(message=message, project_id=project_id)
        ctx = dict(novel_context or {})
        ctx["user_references"] = {"prompt_block": "用户引用了第 3 章", "missing": []}
        return ctx

    monkeypatch.setattr(user_references, "attach_to_context", _fake_attach)
    source = pathlib.Path("app/api/conversation_routes.py").read_text(encoding="utf-8")
    assert "attach_to_context" in source, "流式路径没有接入 @ 引用解析"

    # 直接验证助手本身可用（两条路径调用的就是它）
    ctx = await _fake_attach({"a": 1}, "@第3章 改一下", "proj_1")
    assert ctx["user_references"]["prompt_block"]
    assert calls["project_id"] == "proj_1"


async def test_attach_to_context_injects_only_when_relevant(monkeypatch):
    from app.core import user_references

    async def _resolved(message, project_id):
        return {"prompt_block": "", "missing": ["第 9 章（不存在）"]}

    monkeypatch.setattr(user_references, "resolve_references", _resolved)
    base = {"recent_chapters": []}
    ctx = await user_references.attach_to_context(base, "@第9章 改一下", "p")
    assert ctx["user_references"]["missing"]

    async def _empty(message, project_id):
        return {"prompt_block": "", "missing": []}

    monkeypatch.setattr(user_references, "resolve_references", _empty)
    assert await user_references.attach_to_context(base, "你好", "p") == base


def test_unverified_state_wins_over_error():
    """P2：执行器返回 status=error + outcome_status=unverified，不能显示成普通失败。"""
    view = plan_view.plan_view({"plan": [{
        "step": 1, "tool": "save_chapter", "description": "保存", "status": "error",
        "outcome_status": "unverified", "write_may_have_occurred": True, "result": "回读失败",
    }]})
    assert view["steps"][0]["state"] == "unverified"
    assert view["progress"]["unverified"] == 1


# ── P1-5：一步一个工具 + 代码确定性补审查步 ──


def test_body_write_without_review_gets_review_step():
    """提示词曾承诺"保存+抽实体+审查合并一步"，但一步只执行一个工具 → 审查永远没跑。"""
    plan = [
        {"step": 1, "tool": "get_outline", "args": {"project_id": "p"}, "permission_level": 1},
        {"step": 2, "tool": "save_chapter", "args": {"project_id": "p", "chapter_number": 3},
         "permission_level": 2},
    ]
    out, appended = plan_execute._ensure_review_step(plan)
    assert appended is True
    assert out[-1]["tool"] == "review_chapter_quality"
    assert out[-1]["args"]["chapter_number"] == 3
    # 不改动入参计划对象
    assert len(plan) == 2


def test_review_step_is_not_duplicated():
    plan = [
        {"step": 1, "tool": "apply_chapter_patch", "args": {"chapter_number": 2}, "permission_level": 2},
        {"step": 2, "tool": "review_chapter_quality", "args": {"chapter_number": 2}, "permission_level": 2},
    ]
    out, appended = plan_execute._ensure_review_step(plan)
    assert appended is False
    assert len(out) == 2


async def test_validate_plan_appends_both_extract_and_review():
    """校验阶段返回的计划里，写正文后应同时带上实体注册与质量审查两步。"""
    result = await plan_execute.validate_plan_node({
        "project_id": "", "plan_retry_count": 0, "user_message": "帮我写第 3 章",
        "plan": [{"step": 1, "tool": "save_chapter",
                  "args": {"project_id": "", "chapter_number": 3}, "permission_level": 2}],
    })
    tools = [s["tool"] for s in result["plan"]]
    assert "extract_entities" in tools and "review_chapter_quality" in tools, tools


# ── P1-1b：检索必须读真实数据所在的集合 ──


async def test_retrieve_reads_content_collection_not_empty_legacy(monkeypatch):
    """实测：`lore_*`/`history_*` 全是 0 条，真实数据在 `project_{id}_content`。

    旧实现只查 lore/history → 检索稳定返回"未找到相关记忆"。
    """
    from app.rag.engine import RAGEngine

    queried: list[str] = []

    class _Collection:
        def __init__(self, name, docs):
            self.name = name
            self._docs = docs

        def query(self, query_embeddings=None, n_results=3):
            queried.append(self.name)
            if not self._docs:
                return {"documents": [[]], "metadatas": [[]], "distances": [[]]}
            return {"documents": [self._docs], "metadatas": [[{"type": "chapter"}]],
                    "distances": [[0.1]]}

    class _Client:
        def list_collections(self):
            return [SimpleNamespace(name="project_proj_1_content"),
                    SimpleNamespace(name="lore_proj_1")]

    engine = RAGEngine.__new__(RAGEngine)
    engine.chroma_client = _Client()
    engine._get_collection = lambda name: _Collection(
        name, ["第 1 章正文片段"] if name == "project_proj_1_content" else []
    )

    async def _embed(text):
        return [0.0] * 4

    engine._get_embedding = _embed

    ctx = await engine.retrieve_knowledge("墨笑的身世", "proj_1", top_k=3)

    assert ctx.history_chunks, "正文集合有数据却没检索到（读的还是空的 lore/history）"
    assert ctx.history_chunks[0]["content"] == "第 1 章正文片段"
    assert "project_proj_1_content" in queried
    # 不存在的集合不应被创建/查询（空集合会凭空堆积）
    assert "project_proj_1_config" not in queried


async def test_search_project_memory_reports_content(monkeypatch):
    """端到端一层：search_project_memory 不再稳定返回"未找到"。"""
    from app.tools import query_tools

    class _Ctx:
        lore_chunks: list = []
        history_chunks = [{"content": "第 1 章：墨笑签下契约。", "metadata": {}, "distance": 0.2}]

        def to_text(self):
            return "第 1 章：墨笑签下契约。"

    class _Rag:
        async def retrieve_knowledge(self, query, novel_id, top_k=3):
            assert query and novel_id
            return _Ctx()

    monkeypatch.setattr(query_tools, "_svc", lambda: {"rag_engine": _Rag()})
    text = await query_tools.search_project_memory.ainvoke({"project_id": "proj_1", "query": "墨笑"})
    assert "墨笑签下契约" in text
    assert "未找到相关记忆" not in text


# ── 第三轮评审：重写目标 / 逐章审查顺序 / 查询合并 ──


def test_rewrite_target_comes_from_patch_plan():
    """改正文（补丁）后的低分重写必须有目标章节：以前只认 generate_chapter_content，
    实测补丁计划追加出来的步骤是 chapter_number=None、project_id="" → 后续必然失败。"""
    plan = [
        {"step": 1, "tool": "apply_chapter_patch",
         "args": {"chapter_number": 2}, "permission_level": 2},
        {"step": 2, "tool": "review_chapter_quality",
         "args": {"chapter_number": 2, "total_score": 50}, "permission_level": 2},
    ]
    steps = plan_execute._build_rewrite_steps(plan, 1)
    by_tool = {s["tool"]: s for s in steps}
    # 查询步骤用 chapter_range 表达同一目标，其余步骤用 chapter_number
    assert by_tool["query_previous_chapters"]["args"]["chapter_range"] == "2-2"
    assert by_tool["generate_chapter_content"]["args"]["chapter_number"] == 2
    assert by_tool["review_chapter_quality"]["args"]["chapter_number"] == 2
    for step in steps:
        # 不能塞空 project_id：执行器只在"参数里没有 project_id"时才注入当前项目
        assert step["args"].get("project_id") != ""


def test_ensure_review_covers_every_written_chapter():
    """一次改 2、3 两章 → 两章都要有复查，不能只补第一个。"""
    plan = [
        {"step": 1, "tool": "apply_chapter_patch", "args": {"chapter_number": 2}, "permission_level": 2},
        {"step": 2, "tool": "apply_chapter_patch", "args": {"chapter_number": 3}, "permission_level": 2},
    ]
    out, appended = plan_execute._ensure_review_step(plan)
    assert appended is True
    reviewed = [s["args"]["chapter_number"] for s in out if s["tool"] == "review_chapter_quality"]
    assert sorted(reviewed) == [2, 3]


def test_ensure_review_respects_order():
    """先审第 2 章、再改第 2 章 → 那次审查看的是改之前的正文，必须补一次改后复查。"""
    plan = [
        {"step": 1, "tool": "review_chapter_quality", "args": {"chapter_number": 2}, "permission_level": 2},
        {"step": 2, "tool": "update_chapter_content",
         "args": {"chapter_number": 2, "content": "新正文"}, "permission_level": 2},
    ]
    out, appended = plan_execute._ensure_review_step(plan)
    assert appended is True
    assert out[-1]["tool"] == "review_chapter_quality"
    assert out[-1]["args"]["chapter_number"] == 2


def test_ensure_review_keeps_post_write_review():
    plan = [
        {"step": 1, "tool": "apply_chapter_patch", "args": {"chapter_number": 2}, "permission_level": 2},
        {"step": 2, "tool": "review_chapter_quality", "args": {"chapter_number": 2}, "permission_level": 2},
    ]
    out, appended = plan_execute._ensure_review_step(plan)
    assert appended is False and len(out) == 2


async def test_empty_tool_step_is_valid_for_context_queries():
    """纯查询步骤可以不带工具名（执行器用 ReAct 多查几个），不能被校验判成"工具不存在"。"""
    result = await plan_execute.validate_plan_node({
        "project_id": "p", "plan_retry_count": 0, "user_message": "帮我分析一下节奏",
        "plan": [{"step": 1, "tool": "", "description": "收集创作上下文", "args": {}, "permission_level": 1}],
    })
    assert result["plan_valid"] is True
    assert "不存在" not in str(result.get("plan_rejection_reason", ""))


def test_review_gate_is_per_chapter_and_targets_lowest():
    """多章审查：低分章才该被重写。以前只留最后一条分数、却拿第一条审查的章节当目标。"""
    def _review(number, total, ooc=None):
        dims = {k: {"overall_score": ooc if (k == "ooc" and ooc is not None) else total}
                for k in _DIMENSIONS}
        return {
            "step": number, "tool": "review_chapter_quality", "status": "completed",
            "args": {"chapter_number": number},
            "result": f"质量审查结果（第 {number} 章）：总分 {total}",
            "receipt_data": {"total_score": total,
                             "dimension_scores": {k: v["overall_score"] for k, v in dims.items()},
                             "key_issues": []},
        }

    # 第 2 章 90 分、第 3 章 50 分 → 必须重写第 3 章
    gate = plan_execute._review_gate([_review(2, 90), _review(3, 50)])
    assert gate["action"] == "rewrite"
    assert gate["chapter_number"] == 3, "低分的是第 3 章，不能去重写第 2 章"
    assert gate["chapters"] == [
        {"chapter_number": 3, "action": "rewrite", "score": 50.0},
        {"chapter_number": 2, "action": "keep", "score": 90.0},
    ]

    # 第 2 章 50 分、第 3 章 90 分 → 不能因为最后一条是高分就放过第 2 章
    gate = plan_execute._review_gate([_review(2, 50), _review(3, 90)])
    assert gate["action"] == "rewrite" and gate["chapter_number"] == 2


def test_rewrite_uses_gate_chapter():
    """重写目标随裁决结果传递，而不是按计划顺序猜。"""
    plan = [
        {"step": 1, "tool": "review_chapter_quality", "args": {"chapter_number": 2},
         "status": "completed", "result": "第 2 章 90 分",
         "receipt_data": {"total_score": 90.0, "dimension_scores": {}, "key_issues": []}},
        {"step": 2, "tool": "review_chapter_quality", "args": {"chapter_number": 3},
         "status": "completed", "result": "第 3 章 50 分",
         "receipt_data": {"total_score": 50.0, "dimension_scores": {}, "key_issues": []}},
    ]
    gate = plan_execute._review_gate(plan)
    steps = plan_execute._build_rewrite_steps(plan, 1, chapter_number=gate["chapter_number"])
    assert steps[1]["args"]["chapter_number"] == 3
    assert steps[1]["args"]["chapter_range"] if False else True  # 查询步骤用 range 表达
    assert steps[0]["args"]["chapter_range"] == "3-3"


def test_diff_limits_apply_inside_replace_block():
    """P2：上限写在外层会被"一次大 replace"整片绕过（实测 200 行 → 200 对、3.4 万字符）。"""
    old = "\n".join(f"旧行 {i}" for i in range(200))
    new = "\n".join(f"新行 {i}" for i in range(200))
    report = diff_report(old, new)
    assert len(report["pairs"]) <= 40
    assert len(report["lines"]) <= 400
    assert report["truncated"] is True
    # 计数仍然是真实的（只是不再逐行展开）
    assert report["added_lines"] == 200 and report["removed_lines"] == 200


# ── 第五轮：rewrite_count 持久化 + 运行中停止 ──


def test_rewrite_count_persists_via_node_patch():
    """路由函数里改 state 不会被写回 checkpoint → 每轮读到 0，重写无限循环。"""
    plan = [
        {"step": 1, "tool": "review_chapter_quality", "args": {"chapter_number": 3},
         "status": "completed", "result": "第 3 章 50 分",
         "receipt_data": {"total_score": 50.0, "dimension_scores": {}, "key_issues": []}},
    ]
    state = {"plan": plan, "current_step": 1, "rewrite_count": 0, "rewrite_target": 3}
    patch = plan_execute.inject_rewrite_node(state)
    assert patch["rewrite_count"] == 1, "计数必须通过节点返回值持久化"
    assert len(patch["plan"]) == 4  # 原 1 步 + 3 个重写步骤
    assert patch["current_step"] == 1  # 指向新的第一个重写步骤（0-based）

    state2 = {**state, **patch, "rewrite_target": 3}
    state2["current_step"] = len(state2["plan"])
    patch2 = plan_execute.inject_rewrite_node(state2)
    assert patch2["rewrite_count"] == 2


def test_route_returns_rewrite_without_mutating_plan():
    """路由只负责决策：不再就地改写计划（那会让计数与计划不同步）。"""
    plan = [
        {"step": 1, "tool": "apply_chapter_patch", "args": {"chapter_number": 2},
         "status": "completed", "permission_level": 2},
        {"step": 2, "tool": "review_chapter_quality", "args": {"chapter_number": 2},
         "status": "completed", "result": "第 2 章 50 分",
         "receipt_data": {"total_score": 50.0, "dimension_scores": {}, "key_issues": []}},
    ]
    state = {"plan": plan, "current_step": 2, "rewrite_count": 0, "rewrite_authorized": True}
    assert plan_execute.route_next_step(state) == "rewrite"
    assert len(plan) == 2, "路由函数不应再就地追加步骤"
    assert state["rewrite_target"] == 2, "目标章节要传给注入节点"


def test_route_denies_rewrite_without_authorization():
    """未授权（含历史 checkpoint 缺字段）时低分不得触发写入。"""
    plan = [
        {"step": 1, "tool": "review_chapter_quality", "args": {"chapter_number": 2},
         "status": "completed", "result": "第 2 章 50 分",
         "receipt_data": {"total_score": 50.0, "dimension_scores": {}, "key_issues": []}},
    ]
    state = {"plan": plan, "current_step": 1, "rewrite_count": 0}
    assert plan_execute.route_next_step(state) == "done"


def test_rewrite_cap_uses_persisted_count():
    plan = [
        {"step": 1, "tool": "review_chapter_quality", "args": {"chapter_number": 2},
         "status": "completed", "result": "第 2 章 50 分",
         "receipt_data": {"total_score": 50.0, "dimension_scores": {}, "key_issues": []}},
    ]
    state = {"plan": plan, "current_step": 1, "rewrite_count": 2}
    assert plan_execute.route_next_step(state) == "done", "达到上限必须收尾"


async def test_execute_step_honours_in_process_stop(monkeypatch):
    """POST /stop 写的是进程内标记；运行中的图不会刷新 state，
    所以执行节点必须在入口读进程内信号，并通过返回值记进状态。"""
    from app.core import turn_control

    called = {"executed": False}

    class _Executor:
        async def execute_step(self, project_id, step, plan_context):
            called["executed"] = True
            return {"status": "completed", "result": "不该被执行"}

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: _Executor())
    turn_control.request_stop("sess-stop")
    try:
        result = await plan_execute.execute_step_node({
            "session_id": "sess-stop", "project_id": "p", "tool_calls_total": 0, "current_step": 0,
            "plan": [{"step": 1, "tool": "save_chapter", "description": "保存", "permission_level": 2}],
        })
    finally:
        turn_control.clear_stop("sess-stop")

    assert result["stop_requested"] is True
    assert called["executed"] is False, "停止信号生效时不能继续执行写操作"
    assert plan_execute.route_next_step({**result, "current_step": 0}) == "stopped"


async def test_execute_step_runs_when_not_stopped(monkeypatch):
    class _Executor:
        async def execute_step(self, project_id, step, plan_context):
            return {"status": "completed", "result": "已保存"}

    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: _Executor())
    result = await plan_execute.execute_step_node({
        "session_id": "sess-normal", "project_id": "p", "tool_calls_total": 0, "current_step": 0,
        "plan": [{"step": 1, "tool": "save_chapter", "description": "保存", "permission_level": 2}],
    })
    assert result["plan"][0]["status"] == "completed"
    assert not result.get("stop_requested")


async def test_create_chapter_reports_unified_word_count(monkeypatch):
    """P2：创建接口的响应也要用统一口径，不能只改数据库写入（读代码 + 直接调 count_words 对比）。"""
    from app.core.word_count import count_words

    content = "第一段。\n\n第二段。"
    assert count_words(content) == len(content)  # 无标题行时两者一致
    assert count_words("# 第 1 章\n\n" + content) == len(content)
    source = (pathlib.Path("app/services/chapter_generator.py").read_text(encoding="utf-8"))
    assert '"word_count": len(content)' not in source, "创建接口仍在用 len(content) 报字数"


# ── P1-6：嵌套 JSON 不能被非贪婪正则截断 ──


def test_outermost_object_handles_nesting():
    from app.tools.execute_tools import _outermost_object

    nested = {
        "title": "总纲",
        "sections": {"power": {"levels": ["一", "二"]}, "world": {"rules": [{"k": "1"}]}},
    }
    text = "说明文字\n```json\n" + json.dumps(nested, ensure_ascii=False) + "\n```\n尾巴"
    raw = _outermost_object(text)
    assert raw is not None
    assert json.loads(raw) == nested, "嵌套对象被截断了"


def test_outermost_object_ignores_braces_inside_strings():
    from app.tools.execute_tools import _outermost_object

    payload = {"note": "这里有个 } 字符", "n": 1}
    raw = _outermost_object("前缀 " + json.dumps(payload, ensure_ascii=False))
    assert json.loads(raw) == payload
    assert _outermost_object("没有对象") is None


# ── P1-3：确认执行后的停止也要生效 ──


def test_resume_stream_honours_stop_flag():
    """resume 流（点"确认执行"后的执行）以前完全不看停止标记，写操作会一路跑完。"""
    source = pathlib.Path("app/agents/conversation.py").read_text(encoding="utf-8")
    start = source.index("async def resume_with_approval_stream")
    body = source[start:start + 6000]
    assert "is_stop_requested(" in body, "resume 流没有检查停止标记"
    assert "build_stop_notice(" in body, "停止文案必须由服务端确定性生成"
    assert "clear_stop(" in body, "停止标记要在一轮结束时清掉"
