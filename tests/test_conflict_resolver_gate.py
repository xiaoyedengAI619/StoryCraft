"""审查闸门（conflict_resolver 接线）的回归测试。

背景：`conflict_resolver.py` 长期零调用，自动重写闸门靠一行正则从**展示文字**里抠分数
（`re.search(r"总分[:\\s]*(\\d+)")`）——审查文案一换措辞就抠不到，静默变成"不重写"，
用户看到"执行完成"而低分章节被原样留下。现在闸门读工具的机器回执 `data`，
并顺带识别 OOC（P0）这类不该交给同一个模型自动重写的问题。

同时修掉裁决器自身的崩溃点：`dimension_scores` 的实际形状是
`{"pacing": {"overall_score": 75}}`（字典），旧代码直接 `dict < 60` / `dict > 0` 会抛
TypeError。
"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.agents.quality import QualityAgent
from app.core import plan_execute
from app.core.conflict_resolver import (
    REWRITE_THRESHOLD, coerce_score, merge_review_with_conflicts, resolve_conflicts, review_gate,
)
from app.tools.execute_tools import review_chapter_quality, review_genre_compliance
from app.tools.query_tools import set_services
from app.tools.results import display_text, parse_receipt, tool_receipt

_DIMENSIONS = ("high_point", "consistency", "pacing", "ooc", "continuity", "reader_pull")


def _quality(score: float, ooc: float | None = None) -> dict:
    """QualityAgent.analyze 的真实返回形状（每维是字典）。"""
    return {
        "total_score": score,
        "dimension_scores": {
            key: {"overall_score": ooc if (key == "ooc" and ooc is not None) else score,
                  "pass": True, "issues": []}
            for key in _DIMENSIONS
        },
        "key_issues": [],
    }


def _review_step(score: float, ooc: float | None = None, tool: str = "review_chapter_quality",
                 plain_text: bool = False) -> dict:
    """计划里的一个审查步骤（默认带结构化回执 data）。"""
    quality = _quality(score, ooc)
    if plain_text:
        # 历史 checkpoint：回执里没有结构化数据，只有展示文字
        return {"step": 1, "tool": tool, "description": "质量审查", "status": "completed",
                "result": f"质量审查结果（第 1 章）：\n  总分: {quality['total_score']:.0f}/100"}
    data = {
        "total_score": quality["total_score"],
        "dimension_scores": {k: v["overall_score"] for k, v in quality["dimension_scores"].items()},
        "key_issues": [],
    }
    if tool == "review_genre_compliance":
        # 题材审查的回执形状不同（genre_score + metrics），别把质量形状喂给它
        data = {"genre_score": quality["total_score"], "pass": True, "metrics": {}, "issues": []}
    return {"step": 1, "tool": tool, "description": "质量审查", "status": "completed",
            "result": tool_receipt("success", "审查结果", data=data)}


# ── 裁决器：旧崩溃点 ──


def test_coerce_score_handles_all_shapes():
    assert coerce_score(81) == 81.0
    assert coerce_score({"overall_score": 75}) == 75.0
    assert coerce_score("81分") == 81.0
    assert coerce_score(None) == 0.0
    assert coerce_score("看不懂") == 0.0
    assert coerce_score({"nested": 1}, default=9.0) == 9.0


def test_resolve_conflicts_tolerates_dict_dimension_scores():
    """回归：字典形状的维度分曾让 `dict < 60` 抛 TypeError（本模块因此一直不敢接线）。"""
    conflicts = resolve_conflicts(
        quality_result=_quality(85, ooc=40),
        genre_result={"genre_score": 90, "metrics": {"爽点密度": 90}},
    )
    assert any(c["priority"] == 0 for c in conflicts)  # OOC
    assert all(isinstance(c["severity"], str) for c in conflicts)


def test_merge_review_accepts_string_scores():
    merged = merge_review_with_conflicts(quality_result={"total_score": "81分"})
    assert merged["final_score"] == 81.0
    assert merged["overall_assessment"] == "良好"


# ── 闸门决策 ──


def test_gate_actions():
    assert review_gate(quality_result=_quality(85))["action"] == "keep"
    rewrite = review_gate(quality_result=_quality(REWRITE_THRESHOLD - 5))
    assert rewrite["action"] == "rewrite" and rewrite["score"] == REWRITE_THRESHOLD - 5
    # OOC 明显是短板（整体 88，人物 40）：不让同一个模型自动重写
    stop = review_gate(quality_result=_quality(88, ooc=40))
    assert stop["action"] == "stop" and stop["ooc_critical"] is True
    assert any("OOC" in r for r in stop["reasons"])


def test_uniformly_low_score_is_not_ooc_hard_stop():
    """六维普遍低（整章 52 分）时 OOC 也低于 60，但这属于"质量差"，
    应该走自动重写——否则低质量章节永远不会被重写，功能等于失效。"""
    gate = review_gate(quality_result=_quality(52))
    assert gate["action"] == "rewrite" and gate["ooc_critical"] is False


def test_gate_without_any_review_keeps():
    """没有审查数据时不该凭空触发重写。"""
    gate = review_gate()
    assert gate["action"] == "keep" and gate["score"] == 0.0


# ── 从计划读回执 ──


def test_plan_gate_reads_receipt_data():
    gate = plan_execute._review_gate([_review_step(52)])
    assert gate["source"] == "receipt_data"
    assert gate["action"] == "rewrite" and gate["score"] == 52.0


def test_plan_gate_combines_quality_and_genre():
    """质量审查与题材审查都要进裁决（P1 评分矛盾需要两份分数）。"""
    plan = [
        _review_step(58, tool="review_chapter_quality"),
        _review_step(95, tool="review_genre_compliance"),
    ]
    gate = plan_execute._review_gate(plan)
    # 加权 58*0.9 + 95*0.1 = 61.7：题材表现好，拉过重写线
    assert gate["score"] == 61.7 and gate["action"] == "keep"

    # 两份都低 → 低于重写线 → 重写
    both_low = [
        _review_step(52, tool="review_chapter_quality"),
        _review_step(55, tool="review_genre_compliance"),
    ]
    assert plan_execute._review_gate(both_low)["action"] == "rewrite"


def test_plan_gate_falls_back_to_regex_for_legacy_checkpoints():
    gate = plan_execute._review_gate([_review_step(52, plain_text=True)])
    assert gate["source"] == "regex_fallback"
    assert gate["action"] == "rewrite"


def test_plan_gate_none_without_review_step():
    assert plan_execute._review_gate([
        {"step": 1, "tool": "save_chapter", "description": "保存", "status": "completed",
         "result": "已保存"},
    ]) is None


def test_plan_gate_ignores_failed_review_step():
    """审查本身失败时没有分数可用，不能据此判定"质量达标"。"""
    step = _review_step(52)
    step["status"] = "error"
    assert plan_execute._review_gate([step]) is None


# ── 路由行为 ──


def _completed_plan(review_step: dict, rewrite_count: int = 0) -> dict:
    return {
        "plan": [
            {"step": 1, "tool": "generate_chapter_content", "description": "写正文",
             "args": {"project_id": "p", "chapter_number": 3},
             "status": "completed", "permission_level": 2},
            review_step,
        ],
        "current_step": 2,
        "rewrite_count": rewrite_count,
    }


def test_low_score_injects_rewrite():
    """低分 + **已授权** → 路由给出 "rewrite"，由节点追加步骤并持久化计数。

    未授权时低分只给建议、不改正文（见 tests/test_batch1_safety_stop.py）；
    路由函数里改 state 不会落库，所以注入必须走节点返回值。
    """
    state = _completed_plan(_review_step(52))
    state["rewrite_authorized"] = True
    assert plan_execute.route_next_step(state) == "rewrite"

    patch = plan_execute.inject_rewrite_node({**state, "current_step": len(state["plan"])})
    assert patch["rewrite_count"] == 1
    assert len(patch["plan"]) == 5  # 原 2 步 + 3 个重写步骤
    assert patch["plan"][-1]["tool"] == "review_chapter_quality"
    # 审查步骤没带章节号时，目标从"改动正文"的步骤推断出来（这里是第 3 章）
    assert patch["plan"][3]["args"]["chapter_number"] == 3


def test_ooc_hard_stop_does_not_rewrite():
    """OOC 严重时不让同一个模型接着重写，直接收尾交给用户。"""
    state = _completed_plan(_review_step(88, ooc=40))
    assert plan_execute.route_next_step(state) == "done"
    assert len(state["plan"]) == 2
    assert state.get("rewrite_count", 0) == 0


def test_good_score_finishes_without_rewrite():
    state = _completed_plan(_review_step(88))
    assert plan_execute.route_next_step(state) == "done"
    assert len(state["plan"]) == 2


def test_rewrite_cap_is_respected():
    state = _completed_plan(_review_step(52), rewrite_count=2)
    assert plan_execute.route_next_step(state) == "done"
    assert len(state["plan"]) == 2


# ── 汇总里的硬提示 ──


async def _aggregate(plan: list, **extra) -> str:
    class _LLM:
        class lc_model:
            @staticmethod
            async def ainvoke(messages):
                return SimpleNamespace(content="已完成，质量不错。")

    import app.core.plan_execute as pe

    original = pe._get_llm
    pe._get_llm = lambda: _LLM

    try:
        result = await pe.aggregate_response_node({"plan": plan, **extra})
    finally:
        pe._get_llm = original
    return result["final_response"]


async def test_aggregate_notice_for_ooc_stop():
    summary = await _aggregate([_review_step(88, ooc=40)])
    assert "已停止自动重写" in summary
    assert "已完成，质量不错" in summary  # 模型的话仍在，但事实在前面


async def test_aggregate_notice_for_unmet_rewrite_cap():
    # 已授权但达上限 → 提醒"仍不达标"
    state = _completed_plan(_review_step(52), rewrite_count=2)
    summary = await _aggregate(state["plan"], rewrite_authorized=True)
    assert "低于自动重写线" in summary


async def test_aggregate_recommends_without_authorization():
    """未授权时低分只给建议，并且措辞必须准确：只能说"未追加自动重写"。"""
    state = _completed_plan(_review_step(52))
    summary = await _aggregate(state["plan"])
    assert "建议修改" in summary
    assert "未追加自动重写" in summary


async def test_aggregate_has_no_notice_when_quality_is_fine():
    summary = await _aggregate([_review_step(88)])
    assert "⚠️" not in summary


# ── 工具回执里的结构化数据 ──


async def test_review_tool_returns_structured_receipt():
    result = QualityAgent._parse_response(
        json.dumps({
            "overall_score": 81,
            "dimensions": {key: {"overall_score": 81, "issues": []} for key in _DIMENSIONS},
        }),
        1,
    )
    set_services({"quality_agent": SimpleNamespace(analyze=AsyncMock(return_value=result))})
    try:
        raw = await review_chapter_quality.ainvoke(
            {"project_id": "p", "chapter_number": 1, "chapter_content": "正文"}
        )
    finally:
        set_services({})

    receipt = parse_receipt(raw)
    assert receipt is not None and receipt.status == "success"
    assert receipt.data["total_score"] == 81.0
    assert receipt.data["dimension_scores"]["pacing"] == 81.0
    # 展示文字不变（用户看到的是人话，不是 JSON）
    assert "总分: 81/100" in display_text(raw)


async def test_genre_tool_returns_metrics_for_arbitration():
    set_services({"genre_agent": SimpleNamespace(analyze=AsyncMock(return_value={
        "genre_score": 92, "pass": True, "summary": "节奏符合题材",
        "metrics": {"爽点密度": 85}, "issues": [],
    }))})
    try:
        raw = await review_genre_compliance.ainvoke(
            {"project_id": "p", "chapter_number": 1, "chapter_content": "正文", "genre": "玄幻"}
        )
    finally:
        set_services({})

    receipt = parse_receipt(raw)
    assert receipt.data["genre_score"] == 92.0
    assert receipt.data["metrics"]["爽点密度"] == 85


def test_receipt_data_is_json_safe():
    """data 里混进不可序列化的对象时，不能把工具变成"执行失败"。"""
    raw = tool_receipt("success", "ok", data={"agent": object(), "nested": {"x": {1, 2}}})
    receipt = parse_receipt(raw)
    assert receipt is not None
    assert isinstance(receipt.data["agent"], str)
    assert isinstance(receipt.data["nested"]["x"], list)
