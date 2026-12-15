"""
Plan-and-Execute 引擎 — LangGraph StateGraph

核心流程:
  classify_intent → 路由 → make_plan → validate_plan → request_approval → execute_step → aggregate_response
              │               │
              │               └─ discuss → chat_reply
              └─ query → execute_step (快速通道)

thread_id = session_id: 每个会话独立保存 checkpoint 恢复链
"""

from typing import TypedDict, Annotated, Any
from contextlib import asynccontextmanager
from pathlib import Path
import os
import operator
import time
from loguru import logger
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import interrupt, Command

from app.core.text_budget import fit_text
from app.core.plan_view import previous_plan_hint
from app.core.user_references import names_a_chapter, says_all_chapters
# 复用名字里的 review_gate 是"裁决器"的函数，本文件的 _review_gate 是"读回执→喂裁决器"
from app.core.conflict_resolver import REWRITE_THRESHOLD, review_gate as resolve_review_gate

from app.tools.registry import TOOL_REGISTRY, TOOL_DEPENDENCIES

# ── 全局 LLM 适配器（启动时注入）──

_plan_llm = None  # LLMAdapter 实例


def set_plan_llm(llm_adapter) -> None:
    """注入 LLM 适配器，供 graph nodes 使用"""
    global _plan_llm
    _plan_llm = llm_adapter
    logger.info("[PlanExecute] LLM 适配器已注入")


def _get_llm():
    """获取注入的 LLM 适配器"""
    if _plan_llm is None:
        raise RuntimeError("Plan LLM 未注入——请在启动时调用 set_plan_llm()")
    return _plan_llm

# ── 意图枚举 ──

INTENT_DISCUSS = "discuss"
INTENT_QUERY = "query"
INTENT_SUGGEST = "suggest_intent"
INTENT_REQUEST_GENERATION = "request_generation"
INTENT_REQUEST_ANALYSIS = "request_analysis"
INTENT_MODIFY_SETTING = "modify_setting"

# 需要 Plan+Approval 的意图
INTENT_NEEDS_PLAN = {
    INTENT_SUGGEST,
    INTENT_REQUEST_GENERATION,
    INTENT_REQUEST_ANALYSIS,
    INTENT_MODIFY_SETTING,
}

# ── State 定义 ──


class PlanExecuteState(TypedDict, total=False):
    """Plan-and-Execute 全局状态"""
    # 基本
    project_id: str
    user_message: str
    # 用户当前正在查看的章节（前端随消息带上；"改正文"没指定章节时这是最强信号，
    # 以前完全没有这个上下文，规划器只能猜——线上工单猜到了空的第 11 章）
    current_chapter: int | None
    # 意图
    intent: str
    permission_level: str  # auto / confirm / forbidden
    plan: list[dict[str, Any]]  # [{step, tool, args, status, result}]
    # 上一轮的计划（含每步状态）。入口节点会在清空 plan 前留档：
    # plan 本身一直在 checkpoint 里，但一轮结束时会被下一条消息清空，
    # 于是"上次做到哪一步、哪步失败"在下一轮彻底消失（见 app/core/plan_view.py）
    previous_plan: list[dict[str, Any]]
    current_step: int
    plan_valid: bool
    plan_retry_count: int
    is_fast_path: bool
    # 对话
    messages: list  # 每轮由会话记录提供，避免 checkpoint 再次累加整段历史
    # 交互
    needs_user_approval: bool
    user_approved: bool | None
    user_rejection_reason: str
    # 计划未通过校验的说明（给 chat_reply 用；不再往 messages 里写，避免覆盖会话历史）
    plan_rejection_reason: str
    # 规划失败并降级为默认计划（必须让用户看见，不能当成正常完成）
    plan_degraded: bool
    # 用户没指明目标（哪一章），本轮只做"反问"（计划被代码换成一步确认）
    clarification_needed: bool
    # 重写
    rewrite_count: int
    # 结果
    final_response: str
    structured_data: dict[str, Any]
    # 单轮预算护栏：本轮工具调用累计 / 本轮开始时间 / 超限原因（非空即已超限）
    tool_calls_total: int
    turn_started_at: float
    budget_exceeded: str
    # 用户中途点"停止"（由图外部置位；路由据此收尾并如实汇报停在哪一步）
    stop_requested: bool
    # 本会话 id（= LangGraph thread_id）：节点内要据此读进程内的停止信号
    session_id: str
    # 裁决器给出的重写目标章节（由路由写入、由 inject_rewrite_node 消费）
    rewrite_target: int | None
    # 本轮是否**获准**自动重写正文。只能由服务端根据用户确认过的授权记录置位，
    # 模型不能通过计划 JSON 自报；缺省/历史 checkpoint 缺该字段一律视为未授权。
    rewrite_authorized: bool
    # 项目上下文（由 ConversationAgent 注入）
    novel_context: dict[str, Any]


# ── 路由函数 ──

def route_by_intent(state: PlanExecuteState) -> str:
    """意图分类后的路由"""
    intent = state.get("intent", INTENT_DISCUSS)
    if intent == INTENT_DISCUSS:
        return "discuss"
    if intent == INTENT_QUERY:
        return "query"  # 快速通道
    if intent in INTENT_NEEDS_PLAN:
        return "needs_plan"
    return "discuss"  # 默认


MAX_PLAN_RETRIES = 2


def route_validation(state: PlanExecuteState) -> str:
    """计划校验后路由"""
    if state.get("plan_valid"):
        return "approved"
    if state.get("plan_retry_count", 0) >= MAX_PLAN_RETRIES:
        return "give_up"
    return "rejected"


def route_approval(state: PlanExecuteState) -> str:
    """用户确认后路由"""
    if state.get("user_approved"):
        return "approved"
    if state.get("user_rejection_reason"):
        return "rejected"
    # 自动执行（Level 1 工具）
    plan = state.get("plan", [])
    if plan and all(
        step.get("permission_level", 1) == 1
        for step in plan
    ):
        return "auto"
    # 需要确认
    return "awaiting_approval"


def route_next_step(state: PlanExecuteState) -> str:
    """执行步骤后的路由——含审查不合格自动重写逻辑"""
    plan = state.get("plan", [])
    current = state.get("current_step", 0)

    # 检查是否有步骤失败
    for step in plan:
        if step.get("status") == "error":
            return "error"

    # 预算超限：不再继续后续步骤，直接去汇总（汇总会如实说明原因，不假装跑完）
    if state.get("budget_exceeded"):
        return "budget"

    # 用户中途点"停止"：同样收尾去汇总，由汇总给出"停在哪一步"的确定性文案
    if state.get("stop_requested"):
        return "stopped"

    # 所有步骤完成，检查审查分数
    if current >= len(plan):
        gate = _review_gate(plan)
        if gate and gate["action"] == "stop":
            # OOC（裁决器 P0）不让同一个模型自动重写：越改越偏的可能性比改好更大，
            # 如实收尾并把原因交给用户（文案在 aggregate_response 里确定性生成）
            logger.warning(
                "[PlanExecute] 审查闸门硬阻断自动重写："
                + ("；".join(gate.get("reasons") or []) or "角色行为严重 OOC")
            )
            return "done"
        if gate and gate["action"] == "rewrite":
            rewrite_count = state.get("rewrite_count", 0)
            # **未授权不得改正文**：低分只是"建议修改"，自动重写必须来自服务端授权记录
            # （用户确认过的范围对象）。这里默认拒绝——历史 checkpoint 没有这个字段时
            # 也会走这条分支，不会因为"字段缺失"而放行。
            if not state.get("rewrite_authorized"):
                logger.info(
                    f"[PlanExecute] 审查分数 {gate['score']:.0f} < {REWRITE_THRESHOLD}，"
                    f"但本轮没有自动重写授权 → 只给建议，不改动正文"
                )
                return "done"
            if rewrite_count < 2:  # 最多自动重写 2 次
                logger.info(
                    f"[PlanExecute] 审查分数 {gate['score']:.0f} < {REWRITE_THRESHOLD}"
                    f"（第 {gate.get('chapter_number')} 章），追加第 {rewrite_count + 1} 次重写"
                )
                # 只负责**路由**：真正的注入与计数持久化交给 inject_rewrite_node，
                # 路由函数里改 state 不会被写回 checkpoint（rewrite_count 就会永远是 0）
                state["rewrite_target"] = gate.get("chapter_number")
                return "rewrite"
        return "done"

    return "next"


def _extract_review_score(plan: list) -> float | None:
    """从审查步骤结果中提取总分（**回退路径**）。

    正常情况下走 `_review_gate`：审查工具的回执里带结构化 `data`，不用猜文本措辞。
    这里只在遇到没有结构化数据的历史 checkpoint 时兜底。
    """
    for step in plan:
        if step.get("tool") == "review_chapter_quality" and step.get("status") == "completed":
            result = step.get("result", "")
            # 尝试从结果文本中提取总分
            import re
            match = re.search(r"总分[:\s]*(\d+\.?\d*)", str(result))
            if match:
                return float(match.group(1))
            match = re.search(r"total_score[:\s]*(\d+\.?\d*)", str(result), re.IGNORECASE)
            if match:
                return float(match.group(1))
    return None


#: 审查类工具（回执 data 里带结构化评分）
_REVIEW_TOOLS = ("review_chapter_quality", "review_genre_compliance")


def _review_gate(plan: list) -> dict | None:
    """把审查步骤的结果交给冲突裁决器，得出"要不要自动重写"。

    为什么不再用正则取分：`re.search(r"总分[:\\s]*(\\d+)")` 依赖展示文案的措辞，
    审查结果一旦换了说法就抠不到分数，于是**静默**变成"不重写"——用户看到的是
    "执行完成"，实际上低分章节被原样留下。现在读结构化 `data`，并顺带识别 OOC
    （P0）这类不该交给同一个模型自动重写的问题。
    """
    from app.tools.results import parse_receipt

    quality_by_chapter: dict[Any, dict] = {}
    genre_by_chapter: dict[Any, dict] = {}
    for step in plan:
        tool = step.get("tool")
        if tool not in _REVIEW_TOOLS or step.get("status") != "completed":
            continue
        receipt = parse_receipt(str(step.get("result") or ""))
        # 真实执行路径上，执行器把回执拆成了纯文本（展示用），结构化 data 只在
        # step["receipt_data"] 里（由 execute_step_node 从工具轨迹回填）。
        # 只解析 result 的话，这里永远拿不到分数，OOC 硬阻断等于没接线。
        data = step.get("receipt_data") or (receipt.data if receipt and receipt.data else None)
        if not data:
            continue
        number = (step.get("args") or {}).get("chapter_number", 0)
        if tool == "review_chapter_quality":
            quality_by_chapter[number] = data
        else:
            genre_by_chapter[number] = data

    if quality_by_chapter or genre_by_chapter:
        # **逐章裁决**：以前只留"最后一条"审查分数，却用"第一条"审查的章节做重写目标，
        # 于是"第2章90分、第3章50分"会去重写第2章（改错章），"第2章50分、第3章90分"
        # 则直接判定无需重写（漏掉低分章）。现在每章各判一次，取最需要处理的那一章。
        decisions: list[tuple[Any, dict]] = []
        for number in set(quality_by_chapter) | set(genre_by_chapter):
            gate = resolve_review_gate(
                quality_result=quality_by_chapter.get(number) or {},
                genre_result=genre_by_chapter.get(number) or {},
            )
            gate["chapter_number"] = number
            decisions.append((number, gate))
        priority = {"stop": 0, "rewrite": 1, "keep": 2}
        decisions.sort(key=lambda item: (priority.get(item[1]["action"], 3), item[1]["score"]))
        number, gate = decisions[0]
        gate["source"] = "receipt_data"
        gate["chapters"] = [
            {"chapter_number": n, "action": g["action"], "score": g["score"]}
            for n, g in decisions
        ]
        return gate

    # 历史 checkpoint（回执里没有结构化数据）→ 退回正则
    score = _extract_review_score(plan)
    if score is None:
        return None
    target = None
    for step in plan:
        if step.get("tool") == "review_chapter_quality":
            target = (step.get("args") or {}).get("chapter_number")
            if target is not None:
                break
    return {
        "action": "rewrite" if score < REWRITE_THRESHOLD else "keep",
        "score": score, "reasons": [], "source": "regex_fallback",
        "chapter_number": target,
    }


def _build_rewrite_steps(plan: list, rewrite_num: int, chapter_number: Any = None) -> list[dict]:
    """构建重写步骤：查询前文 → 重写 → 保存 → 复查。

    `chapter_number` 由裁决结果传入（**多章审查时必须用低分那一章**，否则会改错章）；
    没传时才按计划推断：审查步骤带的章节号优先，其次是任意改动正文的步骤。
    注意**不要**写入空的 project_id：执行器只在参数里没有 project_id 时才注入当前项目。
    """
    project_id = ""
    candidates = list(_BODY_WRITE_TOOLS) + ["review_chapter_quality"]
    for step in plan:
        if step.get("tool") not in candidates:
            continue
        args = step.get("args") or {}
        project_id = args.get("project_id") or project_id
        if chapter_number is None and args.get("chapter_number") is not None:
            chapter_number = args["chapter_number"]

    args_common: dict = {}
    if project_id:
        args_common["project_id"] = project_id

    return [
        {
            "step": 0,  # 由 _inject_rewrite 重新编号
            "tool": "query_previous_chapters",
            "description": f"重写第{rewrite_num}轮：查询当前章节上下文",
            "args": {**args_common, "chapter_range": f"{chapter_number}-{chapter_number}"},
            "status": "pending",
            "permission_level": 1,
        },
        {
            "step": 0,
            "tool": "generate_chapter_content",
            "description": f"重写第{rewrite_num}轮：重新生成章节（修正审查问题）",
            "args": {**args_common, "chapter_number": chapter_number,
                     "instruction": "修正审查中发现的质量问题，提升爽点、一致性、节奏"},
            "status": "pending",
            "permission_level": 2,
        },
        {
            "step": 0,
            "tool": "review_chapter_quality",
            "description": f"重写第{rewrite_num}轮：质量复查",
            "args": {**args_common, "chapter_number": chapter_number},
            "status": "pending",
            "permission_level": 2,
        },
    ]


def inject_rewrite_node(state: PlanExecuteState) -> dict:
    """把重写步骤追加进计划，并**正式持久化** rewrite_count。

    为什么必须是节点：以前这段逻辑写在条件边（路由函数）里，直接改 `state["rewrite_count"]`。
    `plan` 是列表、就地 extend 能生效；但 `rewrite_count` 是 int，路由函数的改动**不进 checkpoint**
    ——于是每轮读到的都是 0，"最多自动重写 2 次"完全失效，低分章节会被无限重写
    （实测计划长度 1→4→7→10，直到预算护栏才停下）。
    节点返回的状态补丁才会被 LangGraph 写回 checkpointer。
    """
    plan = list(state.get("plan") or [])
    rewrite_num = state.get("rewrite_count", 0) + 1
    # 裁决没给出章节（例如历史 checkpoint 的审查步骤没带 args）时传 None，
    # 让 _build_rewrite_steps 从改动正文的步骤里推断，而不是拿着 0 去写
    target = state.get("rewrite_target") or None
    new_steps = _build_rewrite_steps(plan, rewrite_num, chapter_number=target)
    next_index = len(plan) + 1
    for offset, step in enumerate(new_steps):
        step["step"] = next_index + offset
    plan.extend(new_steps)
    logger.info(f"[PlanExecute] 注入 {len(new_steps)} 个重写步骤 (rewrite_count={rewrite_num})")
    return {
        "plan": plan,
        "current_step": next_index - 1,   # 指向第一个重写步骤（0-based）
        "rewrite_count": rewrite_num,
        "rewrite_target": None,
    }


def _inject_rewrite(state: PlanExecuteState, plan: list, rewrite_steps: list[dict], rewrite_count: int) -> str:
    """兼容旧调用：把重写步骤就地追加并返回 'next'。

    生产路径已改用 inject_rewrite_node（只有节点返回值会被持久化），这里保留给旧测试与脚本。
    """
    next_step = len(plan) + 1
    for i, s in enumerate(rewrite_steps):
        s["step"] = next_step + i
    plan.extend(rewrite_steps)
    state["rewrite_count"] = rewrite_count
    logger.info(f"[PlanExecute] 注入 {len(rewrite_steps)} 个重写步骤 (rewrite_count={rewrite_count})")
    return "next"


# ── 节点实现 ──


def _classify_by_keywords(user_msg: str) -> str:
    """基于关键词启发式的意图分类（LLM 失败/低置信度时的回退）"""
    msg = user_msg.lower()
    if any(kw in msg for kw in ["查", "看", "怎样", "是什么", "有哪些", "多少", "状态"]):
        return INTENT_QUERY
    if any(kw in msg for kw in ["写", "生成", "创建", "重写"]):
        return INTENT_REQUEST_GENERATION
    if any(kw in msg for kw in ["审查", "分析", "检查", "诊断"]):
        return INTENT_REQUEST_ANALYSIS
    if any(kw in msg for kw in ["改", "修改", "更新", "删除", "设置", "调整"]):
        return INTENT_MODIFY_SETTING
    return INTENT_DISCUSS


# 强信号关键词：即使 LLM 高置信度分类为 discuss，也要覆盖。
# **顺序即优先级**：更具体的写作词（重写/改写/续写）必须排在通用的"改"前面，
# 否则"改写这一段"会先命中 MODIFY_SETTING（那是改大纲/设定的意图）而被判错。
_STRONG_INTENT_KEYWORDS = {
    # "重写这一章"/"改写"/"续写" 都是明确的写作指令；以前只认"重写第"，于是
    # 用户说"重写这一章"落到了 LLM 分类，被判成 request_analysis（只读状态，
    # 然后汇报"已完成"）——线上实测（2026-09 用户反馈）。
    INTENT_REQUEST_GENERATION: [
        "生成第", "写第", "创建第", "重写第", "帮我写", "帮我生成",
        "重写", "改写", "续写", "润色", "扩写", "精简",
    ],
    INTENT_MODIFY_SETTING: ["改", "修改", "更新", "删除", "设置", "调整", "换成"],
    INTENT_REQUEST_ANALYSIS: ["审查", "诊断"],
    INTENT_QUERY: ["查一下", "帮我查", "查询"],
    INTENT_SUGGEST: ["让主角", "我想要", "我希望", "帮我构思", "帮我想", "可以怎么", "怎么才能", "能不能让", "可不可以让", "该怎么", "不够爽"],
}


async def classify_intent_node(state: PlanExecuteState) -> dict:
    """意图分类节点——先强关键词，再 LLM"""
    user_msg = state.get("user_message", "")
    msg_lower = user_msg.lower().strip()

    # ── 优先级 0：调用方已经分类好的意图 ──
    # 前端展示的意图与真正执行的意图必须一致：以前路由先分类一次给用户看，
    # 图里又用另一套规则（含强关键词覆盖）分类一次，两者可以是不同答案，
    # 而且每轮都多花一次 LLM 调用。
    # 注意：**这里不做关键词纠正**。"重写这一章"被判成只读意图的问题在源头修
    # （ConversationAgent._correct_read_only_intent）：在图里改会让展示与执行不一致，
    # 那正是上面这条注释要避免的（回归：tests/test_agent_decisions_and_intent.py）。
    provided = str(state.get("intent") or "").strip()
    if provided:
        logger.info(f"[PlanExecute] 采用调用方已分类的意图: {provided}")
        return {"intent": provided, "is_fast_path": provided == INTENT_QUERY}

    # ── 第一优先级：强关键词直接命中 → 跳过 LLM ──
    for override_intent, keywords in _STRONG_INTENT_KEYWORDS.items():
        if any(kw in msg_lower for kw in keywords):
            logger.info(f"[PlanExecute] 强关键词直接命中: → {override_intent}")
            return {"intent": override_intent, "is_fast_path": override_intent == INTENT_QUERY}

    # ── 第二优先级：LLM 分类 ──
    try:
        from app.llm.structured_output import IntentClassification as IC

        llm = _get_llm()
        structured_llm = llm.lc_model.with_structured_output(IC)

        result: IC = await structured_llm.ainvoke([
            ("system", """你是小说创作助手的意图分类器。分析用户消息，判断意图类型：

- query: 查询信息（查看角色、设定、章节状态等）
- discuss: 讨论创作思路、征求意见
- suggest_intent: 模糊表达创作意图，需要翻译为具体指令
- request_generation: 请求生成/修改章节内容
- request_analysis: 请求审查/分析章节
- modify_setting: 修改大纲/设定/角色

低置信度 (<0.7) 时默认归类为 discuss。

注意：请求涉及具体目标（哪一章、哪个角色、哪个设定）但用户**没有指明**、且从上下文也无法
唯一确定时，判为 discuss——让助手先反问澄清，而不是猜一个目标去执行。"""),
            ("user", user_msg),
        ])

        intent = (result.intent or "").strip()
        if result.confidence < 0.7:
            logger.warning(f"[PlanExecute] LLM 意图置信度低 ({result.confidence:.2f})，回退关键词")
            intent = _classify_by_keywords(user_msg)
    except Exception as e:
        logger.warning(f"[PlanExecute] LLM 意图分类失败，回退关键词: {e}")
        intent = _classify_by_keywords(user_msg)

    logger.info(f"[PlanExecute] 意图: {intent}")

    return {"intent": intent, "is_fast_path": intent == INTENT_QUERY}


#: 计划步骤里对用户最有用的参数——确认卡片必须显示它们，否则审批这层等于失明
_STEP_ARG_HINTS = (
    ("chapter_number", "第 {} 章"),
    ("chapter_range", "章节 {}"),
    ("chapter_id", "章节 {}"),
    ("character_name", "角色 {}"),
    ("entity_name", "实体 {}"),
    ("setting_type", "设定 {}"),
    ("file_id", "资料 {}"),
    ("action", "操作 {}"),
)


def describe_step_args(args: dict | None) -> str:
    """把关键参数渲染成给用户看的一句话（审批卡片/汇总用）。"""
    args = args or {}
    parts = []
    for key, template in _STEP_ARG_HINTS:
        value = args.get(key)
        if value in (None, "", [], {}):
            continue
        parts.append(template.format(value))
    return "｜".join(parts)


async def _project_progress_hint(state: PlanExecuteState) -> str:
    """给规划器的项目进度摘要：用户在看的章节 + 哪些章有正文、哪些是空占位章。

    为什么必须给：用户说"改正文"却没指定章节时，规划器只能猜；线上工单里它猜中了
    第 11 章——一个 0 字的空占位章（7~11 章是建项目时创建的占位、从未生成正文）。
    """
    lines = []
    current = state.get("current_chapter")
    if current:
        # 注意措辞：以前这里写的是"没指明章节时优先按这一章理解"——那等于**授权模型替他挑**。
        # 线上就是这么出事的：用户说"帮我修改一些正文"，模型直接按当前章节（空的第 11 章）开干。
        lines.append(
            f"用户当前正在查看: 第 {current} 章"
            f"（**仅作参考**：用户没在消息里指明章节时，必须先反问确认，"
            f"例如「你是指正在看的第 {current} 章吗？」，不要直接按它执行）"
        )

    ctx = state.get("novel_context") or {}
    chapters = ctx.get("recent_chapters") or []
    if chapters:
        lines.append("最近章节: " + "、".join(
            f"第{c.get('number')}章({c.get('word_count', 0)}字)" for c in chapters
        ))
        return "\n".join(lines)

    project_id = state.get("project_id", "")
    if not project_id:
        return "\n".join(lines)
    written, empty = await _chapter_lists(project_id)
    if written:
        lines.append("已有正文的章节: " + "、".join(written[-10:]))
    if empty:
        lines.append("空占位章（没有正文，不能作为修改目标）: " + "、".join(empty))
    return "\n".join(lines)


async def make_plan_node(state: PlanExecuteState) -> dict:
    """制定执行计划——LLM 驱动，感知工具注册表"""
    intent = state.get("intent", "")
    user_msg = state.get("user_message", "")
    project_id = state.get("project_id", "")
    progress_hint = await _project_progress_hint(state)

    # 构建工具清单（供 LLM 参考）
    tools_desc = []
    for name, info in TOOL_REGISTRY.items():
        level = info["level"]
        tool_obj = info["tool"]
        doc = (tool_obj.description or "").split("\n")[0][:100]
        deps = TOOL_DEPENDENCIES.get(name, {})
        reqs = deps.get("requires", [])
        tools_desc.append(f"- {name} (L{level}): {doc}")
        if reqs:
            tools_desc.append(f"  依赖: {', '.join(reqs)}")

    tools_list = "\n".join(tools_desc)

    plan_parts = [
        f"项目ID: {project_id}",
        f"意图: {intent}",
        f"用户消息: {user_msg}",
    ]
    if progress_hint:
        plan_parts.append(f"项目进度:\n{progress_hint}")
    # 上一轮执行情况：不注入的话，模型对"上次哪一步没做完"完全失忆，
    # 会把同一个失败动作再规划一遍（plan 已被入口节点清空，只能靠 previous_plan）
    previous_hint = previous_plan_hint(state)
    if previous_hint:
        plan_parts.append(f"上一轮执行情况:\n{previous_hint}")
    rejection = state.get("plan_rejection_reason", "")
    if rejection:
        # 被拒原因必须回灌：以前不回灌，模型重试时会犯同一个错，直到超限才放弃。
        plan_parts.append(f"上一次计划被拒原因（必须修正，不要重复同样的错误）: {rejection}")
    references = (state.get("novel_context") or {}).get("user_references") or {}
    if references.get("prompt_block"):
        # 用户显式 @ 的目标是硬约束：不许再猜别的章节/角色
        plan_parts.append(fit_text(references["prompt_block"], 2000, "用户引用"))
    plan_parts.append("\n请生成执行计划。")

    try:
        from app.llm.structured_output import ExecutionPlan as EP

        llm = _get_llm()
        structured_llm = llm.lc_model.with_structured_output(EP)

        result: EP = await structured_llm.ainvoke([
            ("system", f"""你是小说创作助手的任务规划器。根据用户意图和可用工具，生成执行计划。

## 可用工具
{tools_list}

## 工作流规则

### 大纲生成
1. generate_overall_outline → 总纲
2. generate_volume_structure → 分卷

### 章节生成（写第N章）
1. get_outline → 确认章纲是否存在
   - 无章纲：先生成 generate_chapter_outline，展示给用户确认后再继续
2. 收集上下文（前文 + 角色 + 设定）→ **把 tool 留空**，description 写"收集创作上下文"。
   留空时执行器会用 ReAct 自主调用多个查询工具；写了工具名就**只执行那一个**，
   角色/设定查询会被漏掉
3. generate_chapter_content → 生成正文
4. save_chapter → 保存
5. review_chapter_quality → 质量复查

**一步一个工具**：每个 step 只会执行 `tool` 字段指定的那一个工具（执行器不会替你多调）。
所以"保存 + 抽取实体 + 质量审查"不能写成一步——那样后两个永远不会执行。
实体抽取与质量审查由代码在校验阶段自动补步，你不用写；但也**不要**把它们和别的工具塞进同一步。

### 规划规则
1. **一步一个工具**：写操作步骤必须写确定的工具名（写了就只执行它）；纯查询步骤把 tool 留空，
   由执行器用 ReAct 一次调用多个查询工具（前文/角色/设定）。**不要**在一步里并列多个工具名
2. 显示给用户的 description 要简洁，不要列工具名，不要写技术细节
3. 硬约束：展示给用户看的总步数 ≤ 4。内部可多调工具但只展示概要步骤
4. 改正文优先用 apply_chapter_patch：只提交 SEARCH/REPLACE 补丁（只写被改动的部分），由服务端落地，避免整章重写被输出上限截断而丢稿；edits 尚未生成时省略该参数，执行器会先读全文再补。只有用户明确要求整章重写时才用 update_chapter_content（content 为完整新正文，同样可省略该参数）。description 必须保留用户的具体修改要求。
5. 每个 step: step(序号), tool(**唯一要执行的工具名**), description(用户可理解的简洁描述), args(参数dict), permission_level(1或2)。
   写操作不要合并进同一步；需要保存后审查/注册实体时，代码会自动补步
6. **目标不明确就问，不要猜**：用户说"改正文/改设定/改角色"但没指明具体目标时：
   - 不要擅自挑一个章节——尤其**不能挑空占位章（没有正文的章，改不了）**
   - **即使用户当前正在看某一章，也要先反问确认**（"是改你正在看的第 N 章吗？"）；
     "当前查看的章节"只是线索，不是授权
   - 只规划 1 步 L1 查询（get_project_status 或 query_previous_chapters），description 写成
     "请你确认要修改哪一章"，先让用户明确目标，再生成真正的执行计划
   - 只有用户消息里说了"全部/所有章节"时，才可以直接按范围执行
   - 同理，角色/设定不明确时先问，不要替用户决定

### 防幻觉定律（必须遵守）
1. **大纲即法律**：生成正文前必须确认该章已有章纲；没有就先 generate_chapter_outline，不要凭印象写。
2. **设定即物理**：改动世界观设定只能走 update_world_setting，不得在正文或大纲里自行改写规则。
3. **新实体必须注册**：用户要求"新增角色/地点/物品/势力/概念"时，必须用 create_entity 注册到实体图谱
   （类型只能取 character/location/item/faction/organization/concept/event）；
   **禁止**用 update_project_config 或 update_outline 把新角色"写进文本"充数 ——
   那样它不会出现在角色名单里，后续检索、关系分析与审查都看不到它。
   已存在的角色要改内容用 update_character。
6. needs_approval: 有 Level 2 工具时为 True
7. 不要让用户看到内部实现细节（如 query_xxx、数据库查询），用自然语言描述

返回 JSON 格式的执行计划。"""),
            ("user", "\n".join(plan_parts)),
        ])

        logger.info(f"[PlanExecute] LLM 生成计划: {len(result.steps)} 步, needs_approval={result.needs_approval}")

        return {
            "plan": result.steps,
            "current_step": 0,
            "plan_valid": len(result.steps) > 0,
            "plan_retry_count": state.get("plan_retry_count", 0),
        }

    except Exception as e:
        logger.warning(f"[PlanExecute] LLM 计划生成失败，使用默认计划: {e}")

        # 回退计划。注意：以前这里静默返回 plan_valid=True，用户看到的是"执行完成"，
        # 而真正失败的是**规划**——用户既不知道计划没生成，也不知道后面查的是默认内容。
        plan = [{
            "step": 1,
            "tool": "query_previous_chapters",
            "description": f"（规划失败，降级为默认查询）查询前文内容",
            "args": {"project_id": project_id},
            "status": "pending",
            "permission_level": 1,
        }]
        return {
            "plan": plan,
            "current_step": 0,
            "plan_valid": True,
            "plan_retry_count": state.get("plan_retry_count", 0),
            "plan_degraded": True,
            "plan_rejection_reason": f"计划生成失败（{type(e).__name__}），已降级为默认查询步骤",
        }


def _ensure_entity_extraction(plan: list) -> tuple[list, bool]:
    """写正文的计划必须包含 extract_entities（防幻觉定律③：新实体必须注册）。

    为什么由代码补而不是靠提示词：模型经常把"生成并保存正文"当成终点，
    于是正文里新出现的角色/地点永远不进实体图谱，后续检索、审查、防幻觉全部失真。
    这里在计划校验阶段确定性地补一步，而不是再让模型重规划（重试可能又漏）。

    Returns:
        (可能被追加过步骤的 plan, 是否追加)
    """
    write_tools = {"save_chapter", "generate_chapter_content"}
    if not any(step.get("tool") in write_tools for step in plan):
        return plan, False
    if any(step.get("tool") == "extract_entities" for step in plan):
        return plan, False

    # 需要章节号；从写步骤的参数里取，取不到就不补（补了也无法执行）
    chapter_number = None
    for step in plan:
        args = step.get("args") or {}
        if step.get("tool") in write_tools and args.get("chapter_number") is not None:
            chapter_number = args["chapter_number"]
            break
    if chapter_number is None:
        logger.info("[ValidatePlan] 写正文但拿不到 chapter_number，跳过自动补 extract_entities")
        return plan, False

    new_plan = list(plan)
    new_plan.append({
        "step": len(plan) + 1,
        "tool": "extract_entities",
        # project_id 由执行器按当前图状态注入；空字符串会阻止注入并查到空项目。
        "args": {"chapter_number": chapter_number},
        "description": f"注册第 {chapter_number} 章新出现的实体（新实体必须注册）",
        "permission_level": 2,
    })
    logger.info(f"[ValidatePlan] 自动补一步 extract_entities（第 {chapter_number} 章）")
    return new_plan, True


#: 改动了正文的工具（正文变更后应做质量复查）
_BODY_WRITE_TOOLS = frozenset({
    "save_chapter", "update_chapter_content", "apply_chapter_patch", "generate_chapter_content",
})


def _ensure_review_step(plan: list) -> tuple[list, bool]:
    """**逐章**检查：每次正文改动之后都必须有该章的质量审查，缺则在末尾补一步。

    两个曾经漏掉的边界（评审实测）：
    - 一次改 2、3 两章时，只补了第 2 章的审查，第 3 章没人看；
    - "先审查第 2 章、再改第 2 章"时，因为计划里"存在过"审查就不再补，
      而那次审查看的是**改之前**的正文。
    所以判据不是"有没有审查步骤"，而是"该章**最后一次改动之后**有没有审查"。
    """
    last_write_index: dict[int, int] = {}
    review_indexes: dict[int, list[int]] = {}
    for index, step in enumerate(plan):
        tool = step.get("tool")
        args = step.get("args") or {}
        number = args.get("chapter_number")
        if number is None:
            continue
        if tool in _BODY_WRITE_TOOLS:
            last_write_index[number] = index
        elif tool == "review_chapter_quality":
            review_indexes.setdefault(number, []).append(index)

    missing = [
        number for number, write_at in last_write_index.items()
        if not any(index > write_at for index in review_indexes.get(number, []))
    ]
    if not missing:
        return plan, False

    new_plan = list(plan)
    for number in sorted(missing):
        new_plan.append({
            "step": len(new_plan) + 1,
            "tool": "review_chapter_quality",
            # project_id 由执行器按当前图状态注入
            "args": {"chapter_number": number},
            "description": f"复查第 {number} 章改动后的质量",
            "permission_level": 2,
        })
    logger.info(f"[ValidatePlan] 自动补 review_chapter_quality（第 {sorted(missing)} 章）")
    return new_plan, True


async def _chapter_body_is_empty(project_id: str, chapter_number: int) -> bool:
    """目标章是否是空占位章（没有正文）。查询失败时按"非空"处理，避免误拒计划。"""
    if not project_id:
        return False
    try:
        from app.tools.query_tools import _svc

        chapter_gen = _svc().get("chapter_generator")
        if not chapter_gen:
            return False
        chapter = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
    except Exception as e:
        logger.warning(f"[ValidatePlan] 空章检查失败（跳过）: {e}")
        return False
    return bool(chapter) and not str(chapter.get("content") or "").strip()


async def validate_plan_node(state: PlanExecuteState) -> dict:
    """校验计划合理性（5 项检查，对齐 validate_plan 设计）

    检查项:
    1. 工具是否存在
    2. 权限级别是否匹配
    3. 破坏性操作（Level 3）是否在最后
    4. 大纲序列依赖（volume_structure 依赖 overall_outline，chapter_outline 依赖 volume_structure）
    5. 生成类工具缺少前置查询提示
    """
    from app.tools.registry import TOOL_REGISTRY

    plan = state.get("plan", [])
    retry_count = state.get("plan_retry_count", 0)
    project_id = state.get("project_id", "")
    MAX_PLAN_RETRIES = 2

    if not plan:
        return {"plan_valid": False, "plan_retry_count": retry_count + 1}

    if retry_count >= MAX_PLAN_RETRIES:
        logger.warning(f"[ValidatePlan] 计划已重试 {retry_count} 次，放弃")
        return {
            "plan_valid": False,
            "plan_retry_count": retry_count + 1,
            "final_response": f"已尝试 {MAX_PLAN_RETRIES} 次制定计划均未通过校验，请澄清需求后重试。",
        }

    issues = []

    for i, step in enumerate(plan):
        tool_name = step.get("tool", "")
        tool_info = TOOL_REGISTRY.get(tool_name)

        # 检查 1：工具是否存在。**空 tool 是合法的**：表示"由执行器自主决定"，
        # 执行器会用 ReAct 调用多个查询工具（收集上下文就靠它，一步一个工具的限制不适用）
        if tool_name and not tool_info:
            issues.append(f"Step {i+1}: 工具 '{tool_name}' 不存在")
            continue
        if not tool_info:
            continue

        # 检查 2：权限是否匹配
        required_level = tool_info.get("level", 1)
        if required_level > step.get("permission_level", 1):
            issues.append(
                f"Step {i+1}: '{tool_name}' 需要 Level {required_level}，"
                f"但计划仅允许 Level {step.get('permission_level', 1)}"
            )

        # 检查 3：破坏性操作是否在最后
        if required_level == 3 and i < len(plan) - 1:
            issues.append(f"Step {i+1}: 破坏性操作 '{tool_name}' 必须在计划最后一步")

        # 检查 4：若同一计划包含依赖步骤，只校验先后顺序。
        # 不在本轮计划里的前置资源由工具查询数据库确认，避免已有项目被迫重新生成。
        if tool_name == "generate_volume_structure":
            has_overall_step = any(s.get("tool") == "generate_overall_outline" for s in plan)
            if has_overall_step and not any(s.get("tool") == "generate_overall_outline" for s in plan[:i]):
                issues.append(f"Step {i+1}: 'generate_volume_structure' 依赖 'generate_overall_outline'")
        if tool_name == "generate_chapter_outline":
            has_volume_step = any(s.get("tool") == "generate_volume_structure" for s in plan)
            if has_volume_step and not any(s.get("tool") == "generate_volume_structure" for s in plan[:i]):
                issues.append(f"Step {i+1}: 'generate_chapter_outline' 依赖 'generate_volume_structure'")

        # 检查 5：生成类工具缺少前置查询（建议，非强制）
        if tool_name == "generate_chapter_content":
            if not any(s.get("tool") in ("query_previous_chapters", "query_character") for s in plan[:i]):
                logger.info(f"[ValidatePlan] 建议: generate_chapter_content 前先查询前文/角色")

        # 检查 6：正文修改不能指向**空占位章**（0 字）。用户没指定章节时规划器容易猜到空章，
        # 那种章没有正文可改——线上工单就是它把目标定成了空的第 11 章。
        if tool_name in ("update_chapter_content", "apply_chapter_patch"):
            number = (step.get("args") or {}).get("chapter_number")
            if number and await _chapter_body_is_empty(project_id, number):
                issues.append(
                    f"Step {i+1}: 第 {number} 章还没有正文（0 字），不能作为正文修改目标；"
                    f"请改为已有正文的章节，或先向用户确认要改哪一章"
                )

    if issues:
        critical = [
            i for i in issues
            if any(k in i for k in ("不存在", "权限", "依赖", "破坏性", "没有正文"))
        ]
        if critical:
            logger.warning(f"[ValidatePlan] 计划被拒 (重试{retry_count+1}次): {critical}")
            # 历史 bug：这里曾返回 "messages": [...]。messages 现在没有 operator.add 归约器，
            # 该写法会**替换**掉本轮注入的会话历史（去掉归约器是为了避免跨轮累加），
            # 于是校验失败后走到 chat_reply 的分支只能看到这条提示、丢掉上下文。
            # 改为写入专用字段，由 chat_reply_node 读取后拼进系统提示。
            return {
                "plan_valid": False,
                "plan_retry_count": retry_count + 1,
                "plan_rejection_reason": f"计划校验失败: {'; '.join(critical)}",
            }
        logger.info(f"[ValidatePlan] 计划有建议: {issues}")

    # 检查 7：写章节但用户**没在消息里指明**改哪一章 → 换成一步反问。
    # 这条放在最后：前面的硬错误（工具不存在/权限/空章）优先，避免把真正的问题掩盖成"先问章节"。
    if not _chapter_target_is_explicit(state):
        if any(s.get("tool") in _CHAPTER_WRITE_TOOLS for s in plan):
            clarification = await _build_clarification_plan(state, plan)
            logger.warning(
                "[ValidatePlan] 用户未指明章节，改为先反问："
                + clarification[0]["description"][:120]
            )
            return {
                "plan": clarification,
                "current_step": 0,
                "plan_valid": True,
                "plan_retry_count": 0,
                "clarification_needed": True,
            }

    # 检查 8：**模型自己把"反问"写成了计划步骤**。
    # 线上实测：用户说"重写这一章"，规划器没有生成任何写工具，只生成了一步
    # `get_project_status`，description 写成"请你确认：想查看/修改的是哪一章、哪一处内容？"。
    # 检查 7 只认"计划里有写工具"，于是没拦住：这一步被当任务执行完，汇报成"任务已完成 ✅"，
    # 用户看到的是"没看到修改"（Codex/用户 2026-09 反馈）。
    # 这里把它识别为"待用户确认"，让 aggregate 用确定性文案说清"这一轮什么都没改"。
    if not any(s.get("tool") in _ALL_WRITE_TOOLS for s in plan):
        asking = [
            s for s in plan
            if _step_asks_user(s)
        ]
        if asking:
            logger.warning(
                "[ValidatePlan] 计划里没有写操作、步骤却在向用户提问，判为待确认："
                + str(asking[0].get("description"))[:120]
            )
            return {
                "plan": plan,
                "plan_valid": True,
                "plan_retry_count": 0,
                "clarification_needed": True,
            }

    # 写正文后需要的两个后置步骤都由代码补：实体注册（定律③）与质量审查（闸门/对比的依据）
    auto_plan, appended_extract = _ensure_entity_extraction(plan)
    auto_plan, appended_review = _ensure_review_step(auto_plan)
    if appended_extract or appended_review:
        return {"plan": auto_plan, "plan_valid": True, "plan_retry_count": 0}
    return {"plan_valid": True, "plan_retry_count": 0}


async def _chapter_lists(project_id: str) -> tuple[list[str], list[str]]:
    """(已有正文的章节描述, 空占位章描述)。查不到就返回空，不阻塞规划。"""
    if not project_id:
        return [], []
    try:
        from app.tools.query_tools import _svc

        chapter_gen = _svc().get("chapter_generator")
        if not chapter_gen:
            return [], []
        rows = await chapter_gen.list_chapters(project_id)
    except Exception as e:
        logger.warning(f"[ValidatePlan] 读取章节列表失败（跳过）: {e}")
        return [], []
    written = [f"第{r['chapter_number']}章({r.get('word_count', 0)}字)" for r in rows if r.get("word_count")]
    empty = [f"第{r['chapter_number']}章" for r in rows if not r.get("word_count")]
    return written, empty


#: 会改动某一章正文的工具（用户没说改哪一章时必须先反问）
_CHAPTER_WRITE_TOOLS = frozenset({
    "apply_chapter_patch", "update_chapter_content", "save_chapter",
    "generate_chapter_content", "delete_chapter", "rollback_chapter",
})

#: 所有会改动数据的工具（含设定/角色/大纲）。用来判断"这一轮到底动没动手"：
#: 没动过手就不能说"任务已完成"——线上实测模型只查了状态却汇报"已完成 ✅"。
_ALL_WRITE_TOOLS = _CHAPTER_WRITE_TOOLS | frozenset({
    "update_outline", "create_project", "update_project_config",
    "create_entity", "update_character", "update_world_setting", "delete_entity",
    "extract_entities", "analyze_relationships", "upload_reference_material",
    "manage_references", "generate_overall_outline", "generate_volume_structure",
    "generate_chapter_outline",
})

#: 步骤描述里出现这些词 = 这一步其实是在**向用户提问**，不是在干活
_ASKING_MARKERS = ("请你确认", "需要你确认", "请确认", "你指的是", "哪一章", "哪一处")


def _step_asks_user(step: dict) -> bool:
    """这一步是不是"向用户提问"而不是"执行动作"。

    判据取宽一点（描述的措辞是模型自由生成的），但只在**整个计划里没有任何写操作**时才用它，
    所以误判的代价只是"多问一句、少报一次完成"，反过来才是真出事的那个方向。
    """
    desc = str(step.get("description") or "")
    if not desc:
        return False
    if any(marker in desc for marker in _ASKING_MARKERS):
        return True
    return "？" in desc or "?" in desc


def _plan_wrote_anything(plan: list) -> bool:
    """本轮计划里有没有成功执行的写操作（有才算"改了东西"）。

    注意字段名：计划步骤在不同阶段用 `status`（执行后）或 `state`（视图层）标记，
    两个都要看，否则会把"真的写了"的轮次误判成没写。
    """
    for step in plan or []:
        if step.get("tool") not in _ALL_WRITE_TOOLS:
            continue
        state = step.get("status") or step.get("state")
        if state not in ("completed", "done"):
            continue
        if step.get("result_status") == "error":
            continue
        return True
    return False


def _chapter_target_is_explicit(state: PlanExecuteState) -> bool:
    """用户是否已经明确要改哪一章。

    判定顺序：
    1. 消息里写了章节（"第3章"/"@3章"/"第三章"）；
    2. 消息说的是"全部/所有章节"（范围已明确）；
    3. 上一轮已经在改某一章（用户接着说"继续"时不重复追问）。
    """
    message = state.get("user_message", "") or ""
    if names_a_chapter(message) or says_all_chapters(message):
        return True
    for step in (state.get("previous_plan") or []):
        if step.get("tool") in _CHAPTER_WRITE_TOOLS and (step.get("args") or {}).get("chapter_number"):
            return True
    return False


async def _build_clarification_plan(state: PlanExecuteState, plan: list) -> list[dict]:
    """把"没指名就写章节"的计划换成一步反问。

    为什么由代码兜底而不是只靠提示词：提示词里的规则模型可以不听（线上就发生了：
    用户说"帮我修改一些正文"，模型直接去动空的第 7-11 章）。这里在计划校验阶段
    确定性地把目标问题挡住，把"改哪一章"交回用户。
    """
    project_id = state.get("project_id", "")
    written, empty = await _chapter_lists(project_id)
    current = state.get("current_chapter")
    targets = [
        (s.get("args") or {}).get("chapter_number")
        for s in plan if s.get("tool") in _CHAPTER_WRITE_TOOLS
    ]
    targets = [t for t in targets if t]
    guessed = "、".join(f"第{t}章" for t in dict.fromkeys(targets))

    parts = ["请你确认要修改哪一章"]
    if current:
        parts.append(f"你当前查看的是第 {current} 章，是要改这一章吗？")
    if guessed:
        parts.append(f"（我原本要动的是 {guessed}，未经你确认不会执行）")
    if written:
        parts.append("已有正文的章节: " + "、".join(written[-10:]))
    if empty:
        parts.append("空占位章（没有正文，改不了）: " + "、".join(empty))

    return [{
        "step": 1,
        "tool": "get_project_status",
        "args": {"project_id": project_id},
        "description": "｜".join(parts),
        "permission_level": 1,
        "status": "pending",
    }]


def _plan_requires_approval(plan: list) -> tuple[bool, list[str]]:
    """按**工具注册表的真实等级**判断是否需要用户确认。

    历史 bug：这里直接读步骤里 LLM 自报的 permission_level。模型只要把某个 L2 写工具
    标成 permission_level=1，整条计划就会被判成"全 L1 自动批准"，写操作绕过确认。
    现在等级以 TOOL_REGISTRY 为准，LLM 自报值只用于展示。

    Returns:
        (是否需要确认, 需要确认的工具名列表)
    """
    from app.tools.registry import TOOL_REGISTRY, get_level

    needs: list[str] = []
    for step in plan:
        tool = step.get("tool", "")
        try:
            level = get_level(tool) if tool in TOOL_REGISTRY else int(step.get("permission_level", 1) or 1)
        except Exception:
            level = int(step.get("permission_level", 1) or 1)
        if level > 1:
            needs.append(f"{tool}(L{level})")
    return bool(needs), needs


async def request_approval_node(state: PlanExecuteState) -> dict:
    """用户确认节点——全 L1 自动批准，含 L2+ 工具则暂停等待用户确认

    使用 LangGraph interrupt() 暂停图执行。
    恢复时通过 Command(resume={"approved": True/False}) 继续。
    """
    plan = state.get("plan", [])

    # Level 1 全部工具：自动批准，无需暂停（等级以注册表为准，不信模型自报）
    requires_approval, guarded_tools = _plan_requires_approval(plan)
    if plan and not requires_approval:
        return {"user_approved": True, "needs_user_approval": False}

    # Level 2+ 工具：暂停，等待用户确认
    plan_summary = []
    for s in plan:
        desc = s.get("description", "")
        tool = s.get("tool", "")
        # 确认卡片必须显示**关键参数**：以前只显示描述，用户看到的是"对相关章节做局部改写"，
        # 根本看不出目标是第 11 章（空章），审批这层等于失明。
        hint = describe_step_args(s.get("args"))
        if hint:
            s["arg_hint"] = hint
            desc = f"{desc}（目标：{hint}）" if desc else f"目标：{hint}"
        if tool in guarded_tools or f"{tool}(L" in " ".join(guarded_tools):
            plan_summary.append(f"  [{tool}] {desc} (需确认)")

    # 调用 LangGraph interrupt 暂停执行
    approval_request = {
        "message": f"以下 {len(plan)} 个步骤需要确认后执行",
        "plan": plan,
        "summary": plan_summary,
        "guarded_tools": guarded_tools,
    }
    user_decision = interrupt(approval_request)

    # 用户恢复执行时，user_decision 为 Command(resume=value) 中的 value
    if isinstance(user_decision, dict) and user_decision.get("approved"):
        return {"user_approved": True, "needs_user_approval": False}
    return {
        "user_approved": False,
        "needs_user_approval": False,
        "user_rejection_reason": "用户拒绝执行",
    }


def _step_result_patch(state: PlanExecuteState, plan: list, current_step: int, tool_calls: int = 0) -> dict:
    """步骤执行后的状态补丁：推进指针 + 累计本轮工具调用并检查预算护栏。"""
    total = state.get("tool_calls_total", 0) + max(0, int(tool_calls or 0))
    patch: dict[str, Any] = {
        "plan": plan, "current_step": current_step, "tool_calls_total": total,
    }
    reason = _budget_exceeded_reason(state, total)
    if reason:
        patch["budget_exceeded"] = reason
        logger.warning(f"[PlanExecute] 预算护栏触发：{reason}，停止后续步骤")
    return patch


async def execute_step_node(state: PlanExecuteState) -> dict:
    """执行当前步骤——调用 ReActExecutor 真正执行工具"""
    from app.core.react_executor import get_react_executor
    from app.core.turn_control import is_stop_requested

    plan = state.get("plan", [])
    current = state.get("current_step", 0)

    # 每个步骤开始前先看进程内的停止信号：`POST /stop` 写的是 aupdate_state + 进程内标记，
    # 而正在跑的 ainvoke/astream **不会**自动刷新 state（实测写入 stop_requested=True 后，
    # 下一个节点读到的仍是 False 并继续执行）。所以这里以进程内信号为准，并把它**通过返回值**
    # 记进状态，路由与汇总才能据此收尾。
    if is_stop_requested(state.get("session_id", "")):
        logger.info("[PlanExecute] 检测到停止信号（节点入口），本步骤不再执行")
        return {"plan": plan, "stop_requested": True}

    # ── 无计划时的快速通道：直接 ReAct 查询 ──
    if not plan or current >= len(plan):
        intent = state.get("intent", "")
        executor = get_react_executor()
        if executor and intent in (INTENT_QUERY, INTENT_DISCUSS):
            logger.info(f"[PlanExecute] 无计划快速通道 (intent={intent})，ReAct 直接查询")
            result = await executor._execute_with_react(
                project_id=state.get("project_id", ""),
                step={
                    "description": state.get("user_message", ""),
                    "permission_level": 1,
                },
                plan_context="",
            )
            plan = [{
                "step": 1, "tool": "", "description": state.get("user_message", ""),
                "status": result.get("status", "completed"),
                "result": result.get("result", ""),
                "tool_calls": result.get("tool_calls", []),
                "permission_level": 1,
            }]
            return _step_result_patch(state, plan, 1, len(plan[0].get("tool_calls", [])))
        logger.warning(f"[PlanExecute] 无执行步骤 (current={current}, plan_len={len(plan)})")
        return {}

    step = plan[current]
    logger.info(f"[PlanExecute] 执行 Step {current + 1}/{len(plan)}: {step.get('description', '')}")

    # ── 重放保护 ──
    # LangGraph 从最后一个 checkpoint 重放时会重新进入本节点；如果该步骤上次已经执行成功
    # （写操作尤其危险），这里必须跳过，否则会出现"同一步写两遍"。
    if step.get("status") == "completed" or step.get("outcome_status") == "unverified":
        logger.info(f"[PlanExecute] Step {current + 1} 已执行过，跳过重放（防重复写入）")
        from app.core.agent_metrics import record_step_skipped_replay

        record_step_skipped_replay(tool=step.get("tool", ""))
        return _step_result_patch(state, plan, current + 1)

    executor = get_react_executor()
    if not executor:
        # 以前这里把步骤标记成 completed：什么都没执行却汇报成功（"静默失败"的典型形态，
        # agent_metrics 的 silent_failures 就是这么攒出来的）。执行器缺失是环境故障，
        # 必须按失败传播，让路由和汇报如实说明这一步没做。
        logger.error("[PlanExecute] ReActExecutor 未初始化，步骤标记为失败（不伪造成功）")
        step["status"] = "error"
        step["result"] = (
            f"执行器未初始化，本步骤未执行：{step.get('description', '')}。"
            f"请检查应用启动时是否调用了 set_react_executor()。"
        )
        return _step_result_patch(state, plan, current + 1)

    # 构建计划上下文（已完成步骤的摘要）
    completed_context = ""
    for i, s in enumerate(plan[:current]):
        if s.get("status") == "completed":
            # 工具回执本身是给模型看的证据：这里不能让内容在句子中间消失，
            # 否则模型无法向用户复述"刚刚写了什么"。
            completed_context += f"\nStep {i + 1} 结果: {fit_text(s.get('result', ''), 1500, '步骤结果')}"

    plan_context = f"计划共 {len(plan)} 步，当前执行第 {current + 1} 步。{completed_context}"

    try:
        result = await executor.execute_step(
            project_id=state.get("project_id", ""),
            step=step,
            plan_context=plan_context,
        )

        step["status"] = result.get("status", "error")
        step["result"] = result.get("result", "")
        if result.get("outcome_status"):
            step["outcome_status"] = result["outcome_status"]
            step["write_may_have_occurred"] = result.get("write_may_have_occurred", False)
        if result.get("tool_calls"):
            step["tool_calls"] = result["tool_calls"]
            logger.info(f"[PlanExecute] 工具调用: {result['tool_calls']}")
        if result.get("tool_trace"):
            # 入参 + 结果的轨迹：随 plan 进 checkpoint，刷新页面后也能展开查看
            step["tool_trace"] = result["tool_trace"]
            # 结构化回执（审查分数等）从轨迹回填到步骤上：审查闸门要读它，
            # 否则只能退回正则抠展示文字（OOC 这类需要数值的判断会彻底失效）
            for entry in reversed(result["tool_trace"]):
                if entry.get("data"):
                    step["receipt_data"] = entry["data"]
                    break
    except Exception as e:
        logger.error(f"[PlanExecute] Step {current + 1} 执行异常: {e}")
        step["status"] = "error"
        step["result"] = f"执行异常: {e}"

    return _step_result_patch(state, plan, current + 1, len(step.get("tool_calls", [])))


async def aggregate_response_node(state: PlanExecuteState) -> dict:
    """汇总执行结果——LLM 生成可读摘要"""
    plan = state.get("plan", [])
    completed = [s for s in plan if s.get("status") == "completed"]
    failed = [s for s in plan if s.get("status") == "error"]

    # 收集步骤结果
    results_text = ""
    if state.get("plan_degraded"):
        # 规划失败必须让用户看见，不能让"默认计划跑完"被当成正常完成
        results_text += (
            f"\n⚠️ 本次**计划生成失败**，已降级为默认查询步骤"
            f"（{state.get('plan_rejection_reason') or '未提供原因'}）。"
            f"请在汇报里明确说明这一点，并建议用户澄清需求或重试。\n"
        )
    if state.get("budget_exceeded"):
        # 预算超限必须让用户看见：还有步骤没执行，不能被汇报成"全部完成"
        results_text += (
            f"\n⚠️ 本轮超出预算护栏，已暂停后续步骤：{state['budget_exceeded']}。"
            f"请在汇报里明确说明因预算暂停、哪些步骤还没执行，不要当成全部完成。\n"
        )
    for s in plan:
        status_icon = {"completed": "✅", "error": "❌", "pending": "⏳"}.get(s.get("status", ""), "")
        results_text += f"\n{status_icon} Step {s.get('step', '?')}: {s.get('description', '')}"
        if s.get("result"):
            # 汇报阶段同样需要完整结果，否则会出现"我做了但看不到做了什么"的自我矛盾回复
            results_text += f"\n  结果: {fit_text(str(s['result']), 1500, '步骤结果')}"

    try:
        llm = _get_llm()
        wrote = _plan_wrote_anything(plan)
        write_rule = (
            "本轮**没有任何写操作**：禁止使用「已完成 / 已生成 / 已更新 / 已保存」这类表述，"
            "只能说清楚你查到了什么、以及需要用户确认什么。"
            if not wrote else
            "本轮有写操作：只汇报回执里确实发生过的改动，不要夸大。"
        )
        response = await llm.lc_model.ainvoke([
            ("system",
             "你是 StoryCraft 的 AI 创作顾问。根据工具执行结果，向作者汇报完成情况。"
             "用自然的对话语气，简洁明了。指出关键信息和下一步建议。\n"
             f"{write_rule}"),
            ("user", f"执行完成：{len(completed)}/{len(plan)} 步成功{'' if not failed else f'，{len(failed)} 步失败'}。\n详细结果:{results_text}"),
        ])
        summary = response.content
    except Exception as e:
        logger.warning(f"[PlanExecute] LLM 汇总生成失败: {e}")
        summary = f"执行完成：{len(completed)}/{len(plan)} 步骤成功。"

    logger.info(f"[PlanExecute] 汇总: {len(completed)}/{len(plan)} 成功")

    unverified = [s for s in plan if s.get("outcome_status") == "unverified"]
    if unverified:
        # 核验不通过时不让模型建议盲目重试写入，也不把未知状态说成确定写入失败。
        summary = "部分操作已尝试写入，但核验未通过；已暂停计划。请先查询确认当前数据，不要直接重复执行。\n" + "\n".join(str(s.get("result", "")) for s in unverified)

    # 硬提示**确定性覆盖**，不靠模型转述：预算超限/计划降级这类"事实"，模型完全可能
    # 只挑好听的写（实测：提示词里写了"因预算暂停"，模型仍汇报"全部完成"）。
    hard_notices = []
    if state.get("plan_degraded"):
        hard_notices.append(
            f"⚠️ 本次**计划生成失败**，已降级为默认查询步骤"
            f"（{state.get('plan_rejection_reason') or '未提供原因'}）。"
        )
    if state.get("budget_exceeded"):
        hard_notices.append(
            f"⚠️ 本轮**超出预算护栏**，已暂停后续步骤：{state['budget_exceeded']}。"
            f"没执行的步骤没有被算作完成。"
        )
    # 审查闸门（conflict_resolver）：低于重写线 / 严重 OOC 都必须让用户看见，
    # 否则"执行完成"会被理解成"质量过关"
    gate = _review_gate(plan)
    if gate and gate["action"] == "stop":
        reason = "；".join(gate.get("reasons") or []) or "角色行为严重 OOC"
        hard_notices.append(
            f"⚠️ 质量审查判定**严重问题，已停止自动重写**：{reason}。"
            f"这个问题涉及人物设定，需要你确认后再改，我没有自动重写。"
        )
    elif gate and gate["action"] == "rewrite":
        if not state.get("rewrite_authorized"):
            # 措辞必须精确：这里只知道"没有追加自动重写"，**不知道**本轮有没有改正文
            # （用户授权的补丁/整章更新本来就改了正文，随后审查 50 分也会走到这里）。
            # 说成"本轮没有改动正文"会与工具回执直接矛盾。
            hard_notices.append(
                f"📋 质量审查 **{gate['score']:.0f} 分**（低于 {REWRITE_THRESHOLD} 分），"
                f"**建议修改**；本轮**未追加自动重写**（自动重写当前未启用）。"
                f"是否已改动正文请以工具回执为准；采纳建议可在正文编辑器里手动修改。"
            )
        else:
            hard_notices.append(
                f"⚠️ 质量审查 **{gate['score']:.0f} 分**，低于自动重写线（{REWRITE_THRESHOLD} 分）"
                f"且已达自动重写上限，正文仍不达标，请确认是否手动调整。"
            )
    if state.get("clarification_needed"):
        # 目标不明确时的反问不能说成"做完了"：这一轮什么都没改
        current = state.get("current_chapter")
        hint = f"你现在看的是第 {current} 章；要改这一章就直接说一声。" if current else ""
        hard_notices.append(
            "🙋 这一轮**没有修改任何内容**：你没指明要改哪里，我没有替你挑章节，"
            "请先确认目标（章节/设定/角色），我再动手。" + (f"（{hint}）" if hint else "")
        )
    elif not _plan_wrote_anything(plan):
        # 计划里没有任何成功的写操作 → 不许出现"已完成/已生成/已更新"这类汇报。
        # 线上实测：用户说"重写这一章"，模型只生成了一步状态查询，却回报"任务已完成 ✅"，
        # 用户反复"没看到修改"（2026-09 用户反馈）。这里用确定性文案盖住模型的说法。
        current = state.get("current_chapter")
        hint = f"你现在看的是第 {current} 章。" if current else ""
        hard_notices.append(
            "ℹ️ 这一轮**没有改动任何内容**（没有执行任何写入操作）。"
            + hint
            + "如果你要改正文/设定，请说明目标章节与改法，我再动手。"
        )
    if hard_notices and not unverified:
        summary = "\n".join(hard_notices) + "\n\n" + summary

    from app.core.user_references import missing_notice

    ref_notice = missing_notice(state.get("novel_context"))
    if ref_notice:
        summary = ref_notice + "\n\n" + summary

    if state.get("stop_requested"):
        # 用户叫停：确定性覆盖文案（说清停在哪里），不靠模型转述
        from app.core.turn_control import build_stop_notice

        summary = build_stop_notice(plan) + "\n\n" + summary

    # 关键自查指标：宣称"完成"但确实有失败步骤 = 静默失败。
    # 这类问题不会抛异常、也不会进错误日志，只能靠计数发现（并在日志里显著标出）。
    from app.core.agent_metrics import record_plan_run

    silent = record_plan_run(
        final_response=summary,
        failed_steps=[s.get("tool", "") for s in failed],
        total_steps=len(plan),
    )
    if silent:
        logger.warning(
            f"[PlanExecute] ⚠️ 疑似静默失败：{len(failed)}/{len(plan)} 步失败，"
            f"但汇总回复声称完成（failed={[s.get('tool') for s in failed]}）"
        )
    elif failed:
        logger.warning(f"[PlanExecute] 有 {len(failed)} 步失败，汇总已如实体现")

    # 另一类假完成：**这一步什么都没写，却说"已完成/已生成"**。
    # 组件指标里单独计数，避免它被"没有失败步骤"掩盖（线上实测：只查了状态却报"任务已完成 ✅"）。
    if not _plan_wrote_anything(plan) and any(
        word in summary for word in ("已完成", "已生成", "已更新", "已保存")
    ):
        from app.core.agent_metrics import record_false_completion

        record_false_completion(user_message=state.get("user_message", ""))
        logger.warning("[PlanExecute] ⚠️ 本轮没有任何写入，但汇总回复声称已完成")

    return {
        "final_response": summary,
        "structured_data": {
            "total_steps": len(plan),
            "completed_steps": len(completed),
            "failed_steps": len(failed),
            "silent_failure": silent,
            "steps": plan,
        },
    }


async def chat_reply_node(state: PlanExecuteState) -> dict:
    """讨论回复——LLM + Level 1 查询工具，可实时查项目数据"""
    user_msg = state.get("user_message", "")
    project_id = state.get("project_id", "")
    novel_ctx = state.get("novel_context", {})

    # 构建项目上下文（不暴露内部 ID 给用户）
    ctx_parts = []
    # 但模型必须知道真实 project_id：本节点跑的是带查询工具的 ReAct，若提示里只有书名，
    # 模型会把书名当 project_id 传进工具，回执就成了"项目 <书名> 暂无章节"，
    # 模型再把这句回执原样当回答交给用户（线上真实工单）。
    if project_id:
        ctx_parts.append(
            f"内部项目ID（调用工具时作为 project_id 参数填入，不要展示给用户）: {project_id}"
        )
    # 用户显式 @ 引用的内容（含章节正文片段/实体详情），以及"没找到"的提示
    references = (novel_ctx or {}).get("user_references") or {}
    if references.get("prompt_block"):
        ctx_parts.append(fit_text(references["prompt_block"], 2000, "用户引用"))
    if novel_ctx.get("project_constraints"):
        ctx_parts.append(novel_ctx["project_constraints"])
    # 长期记忆以带来源标记的独立块注入（区别于"用户刚说的话"），并限定条数与长度
    if novel_ctx.get("long_term_memory"):
        ctx_parts.append(
            "<memory source=\"long_term\">\n"
            f"{fit_text(novel_ctx['long_term_memory'], 1200, '长期记忆')}\n"
            "</memory>\n（以上是系统检索到的历史记忆，与用户当前发言区分开）"
        )
    # 上一轮计划未通过校验时，让回复知道原因（否则只会给出无上下文的兜底回答）
    if state.get("plan_rejection_reason"):
        ctx_parts.append(f"上一轮计划未执行：{state['plan_rejection_reason']}")
    if novel_ctx.get("title"):
        ctx_parts.append(f"书名: {novel_ctx['title']}")
    if novel_ctx.get("genre"):
        ctx_parts.append(f"题材: {novel_ctx['genre']}")
    if novel_ctx.get("outline_summary"):
        # 以前是硬切 [:300]，会把核心冲突切成"一旦失败世……"这种半句话，
        # 模型会误判成用户的内容坏了、反过来索要原文。改为按句末裁剪并标注省略量。
        ctx_parts.append(f"大纲概要: {fit_text(novel_ctx['outline_summary'], 2000, '大纲')}")
    chars = novel_ctx.get("characters", [])
    if chars:
        # 名单全列（便宜），详情只给本轮话题涉及的角色 + 前排角色。
        # 原实现只拼前 8 个名字，讨论配角时模型不知道这个人存在，只能编。
        names = [str(c.get("name") or "").strip() for c in chars if c.get("name")]
        if names:
            ctx_parts.append("角色名单（全部）：" + "、".join(names[:60]))

        relevant = [c for c in chars if str(c.get("name") or "") and str(c.get("name")) in user_msg]
        if not relevant:
            relevant = chars
        lines = []
        for c in relevant[:12]:
            desc = str(c.get("description") or "").strip()[:160]
            role = str(c.get("role") or "").strip() or "未标注身份"
            lines.append(f"- {c.get('name')}（{role}）：{desc or '暂无描述'}")
        if lines:
            ctx_parts.append("角色详情：\n" + "\n".join(lines))
    chapters = novel_ctx.get("recent_chapters", [])
    if chapters:
        ch_summary = ", ".join(f"第{ch['number']}章「{ch['title']}」" for ch in chapters[-3:])
        ctx_parts.append(f"最近章节: {ch_summary}")

    system_prompt = (
        "你是 StoryCraft 的 AI 创作顾问。用中文与作者讨论创作思路，提供灵感和建议。\n"
        "你有查询工具可以主动查阅项目数据（角色、设定、大纲、章节等），讨论时先查数据再回答。\n"
        "**不要向用户索要你自己能查到的内容**：需要角色卡、大纲、设定或前文时，直接调用查询工具；\n"
        "确实查不到，再说明你查过什么、还缺什么。工具回执里已经写明了改动内容，据实汇报即可，\n"
        "不要回复「我看不到你填的内容，请再发我一份」。\n"
        "保持专业但自然的对话风格，回答要简洁有建设性。\n"
        "寒暄、致谢、与创作无关的闲聊直接自然回应即可，不要为此调用查询工具，也不要汇报项目状态。\n"
        "上面的背景资料仅供你理解上下文，不要复述给作者。\n\n"
        f"当前项目信息:\n" + "\n".join(ctx_parts)
    )
    all_history = state.get("messages", [])
    # 滚动摘要是 system 消息，必须独立保留；只对普通历史应用最近窗口。
    summary_history = [
        m for m in all_history
        if isinstance(m, (tuple, list)) and m and m[0] == "system"
    ]
    regular_history = [m for m in all_history if m not in summary_history]
    history = summary_history + regular_history[-10:]
    discussion_messages = [("system", system_prompt), *history, ("user", user_msg)]

    try:
        from app.core.react_executor import get_react_executor

        executor = get_react_executor()
        if executor:
            # 使用 ReAct Agent + Level 1 工具进行有查询能力的讨论。
            # 带上 project_id：讨论里的工具调用同样受范围校验，避免模型用猜的 ID
            # 查到**其他真实项目**的数据混进本轮对话（不只是返回空结果的问题）。
            agent = executor._build_agent(permission_level=1, project_id=project_id or None)
            result = await agent.ainvoke({
                "messages": discussion_messages
            })
            messages = result.get("messages", [])
            reply = ""
            for msg in reversed(messages):
                if getattr(msg, "type", None) == "ai" and msg.content and not getattr(msg, "tool_calls", None):
                    reply = msg.content
                    break
            if not reply:
                # 模型只调了工具、没给出文字结论时，以前会取 messages[-1]（往往是工具回执）
                # 原样当回答发给用户——线上工单：用户收到一句"第 11 章「第 11 章」状态: writing | 字数: 0"。
                observations = [
                    str(getattr(m, "content", "")) for m in messages
                    if getattr(m, "type", None) == "tool" and getattr(m, "content", "")
                ]
                if observations:
                    from app.tools.results import human_excerpt

                    reply = (
                        "我没能给出结论：本轮只查询了数据、没有形成回答。"
                        "最后一次查询结果供你参考：\n" + human_excerpt(observations[-1])
                    )
        else:
            llm = _get_llm()
            response = await llm.lc_model.ainvoke(discussion_messages)
            reply = response.content
        if not reply or not reply.strip():
            raise ValueError("模型未返回对话内容")
    except Exception as e:
        logger.warning(f"[PlanExecute] 讨论回复失败: {e}")
        reply = f"抱歉，处理消息时出错：{e}"

    # 引用没找到必须确定性地说出来（不能只写在提示词里等模型转述）
    from app.core.user_references import missing_notice

    ref_notice = missing_notice(state.get("novel_context"))
    if ref_notice:
        reply = ref_notice + "\n\n" + reply

    return {"final_response": reply}


# ── 图构建 ──


@asynccontextmanager
async def get_checkpointer():
    """异步持久化检查点；连接由应用 lifespan 管理，不跨事件循环复用。"""
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    default_path = Path(os.getenv("CHROMA_PATH", "./data/chroma")).with_name("storycraft_checkpoint.db")
    db_path = Path(os.getenv("CHECKPOINT_DB_PATH") or default_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(db_path)) as saver:
        await saver.setup()
        logger.info(f"[PlanExecute] 使用异步检查点存储: {db_path}")
        yield saver


def reset_turn_node(state: PlanExecuteState) -> dict:
    """新消息清空上一轮执行状态；中断恢复不会经过入口节点。"""
    # 清空前把上一轮计划留档（含每步状态）：否则"上次做到哪一步/哪步失败"
    # 在下一轮彻底消失，规划器会重复同一个失败动作。上一轮的 final_response
    # 等展示字段不必留，只需要步骤状态。
    previous_plan = state.get("plan") or []
    return {
        "previous_plan": previous_plan,
        "plan": [], "current_step": 0, "plan_valid": False, "plan_retry_count": 0,
        "needs_user_approval": False, "user_approved": None, "user_rejection_reason": "",
        "plan_rejection_reason": "", "plan_degraded": False,
        "clarification_needed": False,
        # 每轮默认未授权自动重写（历史 checkpoint 缺字段时同样视为未授权）
        "rewrite_authorized": False,
        "rewrite_count": 0, "final_response": "", "structured_data": {},
        "tool_calls_total": 0, "turn_started_at": time.time(), "budget_exceeded": "",
        "stop_requested": False,
    }


def _budget_exceeded_reason(state: PlanExecuteState, tool_calls_total: int) -> str:
    """本轮是否超出预算护栏（工具调用次数 / 墙钟）。

    为什么要全局护栏：计划重试和自动重写各自有限次，但"多步计划 × 每步 ReAct 多轮工具"
    的组合仍能跑很久、烧很多 token。超限时停下，且必须**如实告知**（不能假装跑完了）。
    """
    from app.core.read_budget import turn_max_seconds, turn_max_tool_calls

    max_calls = turn_max_tool_calls()
    if tool_calls_total > max_calls:
        return f"本轮工具调用已达 {tool_calls_total} 次（上限 {max_calls} 次）"

    started = state.get("turn_started_at") or 0
    if started:
        elapsed = time.time() - started
        max_seconds = turn_max_seconds()
        if elapsed > max_seconds:
            return f"本轮已耗时 {int(elapsed)} 秒（上限 {max_seconds} 秒）"
    return ""


def build_conversation_graph(checkpointer=None):
    """构建主图；生产环境注入持久化存储，独立脚本默认仅保存在内存。"""
    graph = StateGraph(PlanExecuteState)

    # 节点
    graph.add_node("reset_turn", reset_turn_node)
    graph.add_node("classify_intent", classify_intent_node)
    graph.add_node("make_plan", make_plan_node)
    graph.add_node("validate_plan", validate_plan_node)
    graph.add_node("request_approval", request_approval_node)
    graph.add_node("execute_step", execute_step_node)
    # 重写注入必须是**节点**：只有节点返回值会被写回 checkpoint，
    # 写在路由函数里的 rewrite_count 永远存不下来（"最多重写 2 次"因此失效）
    graph.add_node("inject_rewrite", inject_rewrite_node)
    graph.add_node("aggregate_response", aggregate_response_node)
    graph.add_node("chat_reply", chat_reply_node)

    # 入口
    graph.set_entry_point("reset_turn")
    graph.add_edge("reset_turn", "classify_intent")

    # 意图路由
    graph.add_conditional_edges(
        "classify_intent",
        route_by_intent,
        {
            "discuss": "chat_reply",
            "query": "execute_step",        # 快速通道
            "needs_plan": "make_plan",
        }
    )

    # make_plan → validate_plan → request_approval
    graph.add_edge("make_plan", "validate_plan")
    graph.add_conditional_edges(
        "validate_plan",
        route_validation,
        {
            "approved": "request_approval",
            "rejected": "make_plan",
            "give_up": "chat_reply",
        }
    )
    graph.add_conditional_edges(
        "request_approval",
        route_approval,
        {
            "approved": "execute_step",
            "rejected": "chat_reply",
            "auto": "execute_step",
            "awaiting_approval": END,
        }
    )

    # 执行循环
    graph.add_conditional_edges(
        "execute_step",
        route_next_step,
        {
            "next": "execute_step",
            "rewrite": "inject_rewrite",
            "done": "aggregate_response",
            "budget": "aggregate_response",
            "stopped": "aggregate_response",
            "error": "chat_reply",
        }
    )
    # 注入完重写步骤后回到执行循环
    graph.add_edge("inject_rewrite", "execute_step")

    graph.add_edge("aggregate_response", END)
    graph.add_edge("chat_reply", END)

    return graph.compile(checkpointer=checkpointer if checkpointer is not None else MemorySaver())


def get_conversation_graph(checkpointer):
    """为当前应用生命周期构建图，避免复用已关闭连接。"""
    return build_conversation_graph(checkpointer)
