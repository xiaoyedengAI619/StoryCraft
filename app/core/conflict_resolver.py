"""
多 Agent 结果冲突裁决器

当并行工具返回矛盾结果时（如 QualityAgent 说节奏太慢，GenreAgent 说爽点到位），
进行加权冲突检测和裁决。

两个用途：
1. `resolve_conflicts` / `merge_review_with_conflicts` —— 汇总多份审查结果并给出冲突清单；
2. `review_gate` —— 把审查结果折算成"要不要自动重写"的闸门输入，
   供 `plan_execute.route_next_step` 使用（替代从展示文字里正则抠分数）。
"""

from typing import Any, Optional

from loguru import logger

# ── 默认用户风格权重 ──

DEFAULT_STYLE_PRIORITY = {
    "pacing": 1.0,           # 节奏 vs 描写细节（>1 倾向快节奏）
    "shuang": 1.0,           # 爽点密度 vs 合理性（>1 倾向更多爽点）
    "consistency": 1.0,      # 设定一致性 vs 创作自由（>1 倾向严格一致）
    "character_depth": 1.0,  # 角色深度 vs 情节推进（>1 倾向深挖角色）
    "dialogue_ratio": 1.0,   # 对话占比 vs 叙述占比（>1 倾向多对话）
}

# 冲突优先级
# P0: 最高（强制处理），P3: 最低（自动跳过）
CONFLICT_PRIORITIES = {
    "ooc": 0,                # 角色 OOC
    "score_contradiction": 1, # QualityAgent vs GenreAgent 评分矛盾
    "pacing_vs_shuang": 2,    # 节奏 vs 爽点
    "review_divergence": 2,   # 两次审查偏差 >15%
    "tool_timeout": 3,        # 工具超时/失败
}


def coerce_score(value: Any, default: float = 0.0) -> float:
    """把分数统一成数值。

    为什么必须有：`dimension_scores` 的形状不稳定——QualityAgent 产出的是
    `{"pacing": {"overall_score": 75, ...}}`（**字典**），而模型偶尔直接写 `81`
    或 `"81分"`。旧代码拿它跟数字比大小（`ooc_score < 60`、`pacing_score > 0`），
    遇到字典会抛 TypeError——这正是本模块长期不敢接线的原因之一。
    """
    if isinstance(value, dict):
        value = value.get("overall_score", default)
    if isinstance(value, str):
        value = value.strip().rstrip("分").strip()
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _dimension_score(dim_scores: dict, name: str, default: float = 0.0) -> float:
    """取某一维的分数（兼容标量与 {"overall_score": N} 两种形状）。"""
    if not isinstance(dim_scores, dict):
        return default
    return coerce_score(dim_scores.get(name, dim_scores.get(name.upper(), default)), default)


def resolve_conflicts(
    quality_result: Optional[dict] = None,
    genre_result: Optional[dict] = None,
    relationship_result: Optional[dict] = None,
    user_preferences: Optional[dict] = None,
) -> list[dict]:
    """裁决并行 Agent 之间的矛盾结果

    Args:
        quality_result: QualityAgent 返回（total_score, dimension_scores, key_issues）
        genre_result: GenreAgent 返回（genre_score, pass, issues, metrics）
        relationship_result: RelationshipAgent 返回
        user_preferences: 用户风格偏好权重

    Returns:
        conflicts: [{severity, priority, message, suggestion}]
    """
    conflicts = []
    weights = (user_preferences or {}).get("style_priority", {})
    pacing_weight = weights.get("pacing", 1.0)
    shuang_weight = weights.get("shuang", 1.0)
    consistency_weight = weights.get("consistency", 1.0)

    quality_result = quality_result or {}
    genre_result = genre_result or {}

    # ── P0: OOC 检测（不受权重影响）──
    dim_scores = quality_result.get("dimension_scores", {})
    ooc_score = _dimension_score(dim_scores, "ooc", 100)
    if ooc_score < 60:
        conflicts.append({
            "severity": "critical",
            "priority": 0,
            "message": "角色行为严重 OOC，必须重写（不受用户偏好权重影响）",
            "suggestion": "检查角色行为是否符合其性格设定和成长轨迹",
        })

    # ── P1: QualityAgent vs GenreAgent 评分矛盾 ──
    total_score = coerce_score(quality_result.get("total_score", 0))
    genre_score = coerce_score(genre_result.get("genre_score", 0))

    if total_score > 0 and genre_score > 0:
        if total_score < 60 and genre_score > 80:
            severity = "high" if consistency_weight >= 1.0 else "medium"
            conflicts.append({
                "severity": severity,
                "priority": 1,
                "message": (
                    f"题材表现优秀（{genre_score}分），但整体质量偏低（{total_score}分）。"
                    f"主要问题可能不在题材层面。"
                ),
                "suggestion": "优先检查六维审查中的低分维度（节奏/OOC/一致性），而非题材方向",
            })

    # ── P2: 节奏 vs 爽点冲突 ──
    pacing_score = _dimension_score(dim_scores, "pacing")
    shuang_density = coerce_score((genre_result.get("metrics") or {}).get("爽点密度", 0))

    if pacing_score > 0 and shuang_density > 0:
        if pacing_score < 50 and shuang_density > 80:
            if pacing_weight > shuang_weight:
                severity = "critical"
                suggestion = "用户偏好节奏优先，建议大幅调整章节节奏"
            elif shuang_weight > pacing_weight:
                severity = "low"
                suggestion = "用户偏好爽点优先，当前爽点充足，可接受"
            else:
                severity = "medium"
                suggestion = "建议增加呼吸段落，在爽点之间插入过渡描写"

            conflicts.append({
                "severity": severity,
                "priority": 2,
                "message": f"爽点密度高（{shuang_density}）但节奏评分低（{pacing_score}）。{suggestion}",
                "suggestion": suggestion,
                "weights_applied": {"pacing": pacing_weight, "shuang": shuang_weight},
            })

    # ── P2: 两次审查结果偏差 >15% ──
    # 此处仅做冲突检测框架，实际偏差比较由调用方传入历史数据
    prev_score = coerce_score(quality_result.get("previous_score"), default=0.0)
    if prev_score and total_score and abs(prev_score - total_score) > 15:
        conflicts.append({
            "severity": "warning",
            "priority": 2,
            "message": (
                f"本次评分（{total_score}）与上次（{prev_score}）偏差 >15%，"
                f"建议人工审查"
            ),
            "suggestion": "比较两次审查的具体维度差异，确认是质量变化还是评估偏差",
        })

    # ── P3: 工具超时/失败（由调用方在处理异常时添加，此处预留）──

    # 按优先级排序
    conflicts.sort(key=lambda c: c.get("priority", 99))

    if conflicts:
        logger.info(
            f"[ConflictResolver] 检测到 {len(conflicts)} 个冲突: "
            + ", ".join(f"[P{c['priority']}]{c['severity']}" for c in conflicts)
        )

    return conflicts


def merge_review_with_conflicts(
    quality_result: Optional[dict] = None,
    genre_result: Optional[dict] = None,
    relationship_result: Optional[dict] = None,
    user_preferences: Optional[dict] = None,
) -> dict:
    """合并审查结果并附加冲突裁决

    用于 aggregate_response 节点：汇总 QualityAgent + GenreAgent 结果，
    检测矛盾并给出加权后的最终评估。
    """
    conflicts = resolve_conflicts(
        quality_result=quality_result,
        genre_result=genre_result,
        relationship_result=relationship_result,
        user_preferences=user_preferences,
    )

    has_critical = any(c["severity"] == "critical" for c in conflicts)
    has_high = any(c["severity"] == "high" for c in conflicts)

    # 加权最终评分
    total_score = coerce_score(quality_result.get("total_score", 0)) if quality_result else 0.0
    genre_score = coerce_score(genre_result.get("genre_score", 0)) if genre_result else 0.0

    if total_score > 0 and genre_score > 0:
        final_score = round(total_score * 0.9 + genre_score * 0.1, 1)
    elif total_score > 0:
        final_score = total_score
    else:
        final_score = genre_score

    def _assess(score):
        if score >= 90: return "优秀"
        if score >= 80: return "良好"
        if score >= 70: return "及格"
        if score >= 60: return "需改进"
        return "不及格"

    return {
        "final_score": final_score,
        "overall_assessment": _assess(final_score),
        "conflicts": conflicts,
        "has_critical": has_critical,
        "has_high": has_high,
        "recommendation": (
            "需要重写" if has_critical
            else "建议修改" if has_high
            else "可发布" if final_score >= 80
            else "建议优化"
        ),
    }


#: 低于这个分数就自动重写（与旧行为一致：以前是正则抠出总分后比 60）
REWRITE_THRESHOLD = 60
#: OOC 硬阻断的绝对线
OOC_CRITICAL_SCORE = 60
#: OOC 硬阻断的相对线：OOC 要比整体分低这么多，才算"问题出在人物身上"
OOC_STANDOUT_GAP = 20


def _ooc_standout(quality_result: dict) -> tuple[bool, float]:
    """OOC 是否**特别**差（而不是"整章都不行"）。

    为什么要有相对线：六维分普遍低（例如整章 52 分）时 OOC 也会低于 60，
    若因此硬阻断，低质量章节就再也不会走自动重写——把功能变成死的。
    真正该交给用户决定的是"整体还行、偏偏人物崩了"这种情况（人物设定属于作者的领域）。
    """
    ooc = _dimension_score(quality_result.get("dimension_scores") or {}, "ooc", 100)
    if ooc >= OOC_CRITICAL_SCORE:
        return False, ooc
    total = coerce_score(quality_result.get("total_score", 0))
    if total <= 0:
        # 只有维度分没有总分：保守按绝对线处理（宁可交给用户确认）
        return True, ooc
    return ooc <= total - OOC_STANDOUT_GAP, ooc


def _has_review_evidence(quality_result: dict, genre_result: dict) -> bool:
    """有没有可用的审查数据。没有数据时不能凭空判定"质量不达标"。"""
    if coerce_score(quality_result.get("total_score", 0)) > 0:
        return True
    if coerce_score(genre_result.get("genre_score", 0)) > 0:
        return True
    return False


def review_gate(
    quality_result: Optional[dict] = None,
    genre_result: Optional[dict] = None,
    user_preferences: Optional[dict] = None,
) -> dict:
    """把审查结果折算成"要不要自动重写"的闸门输入。

    为什么用裁决器而不是正则：旧实现是 `re.search(r"总分[:\\s]*(\\d+)", 展示文字)`，
    分数一旦换了措辞（"综合评分"、小数、模型改写文案）就抠不到，静默变成"不重写"。
    这里读的是工具的机器回执 `data`，并且能顺带识别 OOC 这种**不该交给同一个模型
    自动重写**的严重问题。

    Returns:
        {action: "keep" | "rewrite" | "stop", score, ooc_critical, reasons: [str]}
        - keep: 不需要重写（含"没有审查数据"）
        - rewrite: 分数不达标，注入重写步骤（最多 2 轮，由调用方控制）
        - stop: OOC 明显是短板，硬阻断自动重写，把原因交给用户决定
    """
    quality_result = quality_result or {}
    genre_result = genre_result or {}

    if not _has_review_evidence(quality_result, genre_result):
        logger.info("[ConflictResolver] 审查闸门: 无有效审查数据，不触发重写")
        return {"action": "keep", "score": 0.0, "assessment": "无数据",
                "ooc_critical": False, "reasons": []}

    merged = merge_review_with_conflicts(
        quality_result=quality_result,
        genre_result=genre_result,
        user_preferences=user_preferences,
    )
    ooc_critical, _ooc = _ooc_standout(quality_result)
    reasons = [c.get("message", "") for c in merged["conflicts"] if c.get("message")]
    score = merged["final_score"]

    if ooc_critical:
        action = "stop"
    elif score < REWRITE_THRESHOLD:
        action = "rewrite"
    else:
        action = "keep"

    logger.info(
        f"[ConflictResolver] 审查闸门: action={action} score={score} "
        f"conflicts={len(merged['conflicts'])}"
    )
    return {
        "action": action,
        "score": score,
        "assessment": merged["overall_assessment"],
        "ooc_critical": ooc_critical,
        "reasons": reasons,
    }
