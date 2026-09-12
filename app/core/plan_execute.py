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
from loguru import logger
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import interrupt, Command

from app.core.text_budget import fit_text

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
    # 意图
    intent: str
    permission_level: str  # auto / confirm / forbidden
    plan: list[dict[str, Any]]  # [{step, tool, args, status, result}]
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
    # 重写
    rewrite_count: int
    # 结果
    final_response: str
    structured_data: dict[str, Any]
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

    # 所有步骤完成，检查审查分数
    if current >= len(plan):
        rewrite_count = state.get("rewrite_count", 0)
        if rewrite_count < 2:  # 最多自动重写 2 次
            review_score = _extract_review_score(plan)
            if review_score is not None and review_score < 60:
                logger.info(f"[PlanExecute] 审查分数 {review_score:.0f} < 60，追加第 {rewrite_count + 1} 次重写")
                rewrite_steps = _build_rewrite_steps(plan, rewrite_count + 1)
                return _inject_rewrite(state, plan, rewrite_steps, rewrite_count + 1)
        return "done"

    return "next"


def _extract_review_score(plan: list) -> float | None:
    """从审查步骤结果中提取总分"""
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


def _build_rewrite_steps(plan: list, rewrite_num: int) -> list[dict]:
    """构建重写步骤：查询前文 → 生成 → 保存 → 审查"""
    chapter_number = None
    project_id = ""
    for step in plan:
        if step.get("tool") == "generate_chapter_content":
            chapter_number = step.get("args", {}).get("chapter_number")
            project_id = step.get("args", {}).get("project_id", "")
            break

    return [
        {
            "step": 0,  # 由 _inject_rewrite 重新编号
            "tool": "query_previous_chapters",
            "description": f"重写第{rewrite_num}轮：查询当前章节上下文",
            "args": {"project_id": project_id, "chapter_range": f"{chapter_number}-{chapter_number}"},
            "status": "pending",
            "permission_level": 1,
        },
        {
            "step": 0,
            "tool": "generate_chapter_content",
            "description": f"重写第{rewrite_num}轮：重新生成章节（修正审查问题）",
            "args": {"project_id": project_id, "chapter_number": chapter_number,
                     "instruction": "修正审查中发现的质量问题，提升爽点、一致性、节奏"},
            "status": "pending",
            "permission_level": 2,
        },
        {
            "step": 0,
            "tool": "review_chapter_quality",
            "description": f"重写第{rewrite_num}轮：质量复查",
            "args": {"project_id": project_id, "chapter_number": chapter_number},
            "status": "pending",
            "permission_level": 2,
        },
    ]


def _inject_rewrite(state: PlanExecuteState, plan: list, rewrite_steps: list[dict], rewrite_count: int) -> str:
    """将重写步骤注入计划并返回 'next' 继续执行"""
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


# 强信号关键词：即使 LLM 高置信度分类为 discuss，也要覆盖
_STRONG_INTENT_KEYWORDS = {
    INTENT_MODIFY_SETTING: ["改", "修改", "更新", "删除", "设置", "调整", "换成"],
    INTENT_REQUEST_GENERATION: ["生成第", "写第", "创建第", "重写第", "帮我写", "帮我生成"],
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

低置信度 (<0.7) 时默认归类为 discuss。"""),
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


async def make_plan_node(state: PlanExecuteState) -> dict:
    """制定执行计划——LLM 驱动，感知工具注册表"""
    intent = state.get("intent", "")
    user_msg = state.get("user_message", "")
    project_id = state.get("project_id", "")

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
2. query_previous_chapters + query_character → 收集上下文（合并为 1 步）
3. generate_chapter_content → 生成正文
4. save_chapter + extract_entities + review_chapter_quality → 后处理（合并为 1 步）

### 规划规则
1. 查询操作全部合并为 1 步，描述写"收集创作上下文"即可
2. 显示给用户的 description 要简洁，不要列工具名，不要写技术细节
3. 硬约束：展示给用户看的总步数 ≤ 4。内部可多调工具但只展示概要步骤
4. 参数缺失时不要编造正文。update_chapter_content 的 content 是完整新正文；尚未生成时省略该字段，由执行器查询原文和约束后生成改稿再保存。description 必须保留用户的具体修改要求。
5. 每个 step: step(序号), tool(第一个调用的工具名), description(用户可理解的简洁描述), args(参数dict), permission_level(1或2)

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
            ("user", f"项目ID: {project_id}\n意图: {intent}\n用户消息: {user_msg}\n\n请生成执行计划。"),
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

        # 检查 1：工具是否存在
        if not tool_info:
            issues.append(f"Step {i+1}: 工具 '{tool_name}' 不存在")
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

    if issues:
        critical = [i for i in issues if "不存在" in i or "权限" in i or "依赖" in i or "破坏性" in i]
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

    auto_plan, appended = _ensure_entity_extraction(plan)
    if appended:
        return {"plan": auto_plan, "plan_valid": True, "plan_retry_count": 0}
    return {"plan_valid": True, "plan_retry_count": 0}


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


async def execute_step_node(state: PlanExecuteState) -> dict:
    """执行当前步骤——调用 ReActExecutor 真正执行工具"""
    from app.core.react_executor import get_react_executor

    plan = state.get("plan", [])
    current = state.get("current_step", 0)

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
            return {"plan": plan, "current_step": 1}
        logger.warning(f"[PlanExecute] 无执行步骤 (current={current}, plan_len={len(plan)})")
        return {}

    step = plan[current]
    logger.info(f"[PlanExecute] 执行 Step {current + 1}/{len(plan)}: {step.get('description', '')}")

    # ── 重放保护 ──
    # LangGraph 从最后一个 checkpoint 重放时会重新进入本节点；如果该步骤上次已经执行成功
    # （写操作尤其危险），这里必须跳过，否则会出现"同一步写两遍"。
    if step.get("status") == "completed":
        logger.info(f"[PlanExecute] Step {current + 1} 已执行过，跳过重放（防重复写入）")
        from app.core.agent_metrics import record_step_skipped_replay

        record_step_skipped_replay(tool=step.get("tool", ""))
        return {"current_step": current + 1, "plan": plan}

    executor = get_react_executor()
    if not executor:
        logger.warning("[PlanExecute] ReActExecutor 未初始化，标记步骤为完成")
        step["status"] = "completed"
        step["result"] = f"[无执行器] {step.get('description', '')}"
        return {"current_step": current + 1, "plan": plan}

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
        if result.get("tool_calls"):
            step["tool_calls"] = result["tool_calls"]
            logger.info(f"[PlanExecute] 工具调用: {result['tool_calls']}")
    except Exception as e:
        logger.error(f"[PlanExecute] Step {current + 1} 执行异常: {e}")
        step["status"] = "error"
        step["result"] = f"执行异常: {e}"

    return {
        "current_step": current + 1,
        "plan": plan,
    }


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
    for s in plan:
        status_icon = {"completed": "✅", "error": "❌", "pending": "⏳"}.get(s.get("status", ""), "")
        results_text += f"\n{status_icon} Step {s.get('step', '?')}: {s.get('description', '')}"
        if s.get("result"):
            # 汇报阶段同样需要完整结果，否则会出现"我做了但看不到做了什么"的自我矛盾回复
            results_text += f"\n  结果: {fit_text(str(s['result']), 1500, '步骤结果')}"

    try:
        llm = _get_llm()
        response = await llm.lc_model.ainvoke([
            ("system", "你是 StoryCraft 的 AI 创作顾问。根据工具执行结果，向作者汇报完成情况。用自然的对话语气，简洁明了。指出关键信息和下一步建议。"),
            ("user", f"执行完成：{len(completed)}/{len(plan)} 步成功{'' if not failed else f'，{len(failed)} 步失败'}。\n详细结果:{results_text}"),
        ])
        summary = response.content
    except Exception as e:
        logger.warning(f"[PlanExecute] LLM 汇总生成失败: {e}")
        summary = f"执行完成：{len(completed)}/{len(plan)} 步骤成功。"

    logger.info(f"[PlanExecute] 汇总: {len(completed)}/{len(plan)} 成功")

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
        "保持专业但自然的对话风格，回答要简洁有建设性。\n\n"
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
            # 使用 ReAct Agent + Level 1 工具进行有查询能力的讨论
            agent = executor._build_agent(permission_level=1)
            result = await agent.ainvoke({
                "messages": discussion_messages
            })
            messages = result.get("messages", [])
            reply = ""
            for msg in reversed(messages):
                if hasattr(msg, "content") and msg.content and not hasattr(msg, "tool_calls"):
                    reply = msg.content
                    break
            if not reply and messages:
                reply = str(messages[-1].content) if hasattr(messages[-1], "content") else str(messages[-1])
        else:
            llm = _get_llm()
            response = await llm.lc_model.ainvoke(discussion_messages)
            reply = response.content
        if not reply or not reply.strip():
            raise ValueError("模型未返回对话内容")
    except Exception as e:
        logger.warning(f"[PlanExecute] 讨论回复失败: {e}")
        reply = f"抱歉，处理消息时出错：{e}"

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
    return {
        "plan": [], "current_step": 0, "plan_valid": False, "plan_retry_count": 0,
        "needs_user_approval": False, "user_approved": None, "user_rejection_reason": "",
        "plan_rejection_reason": "", "plan_degraded": False,
        "rewrite_count": 0, "final_response": "", "structured_data": {},
    }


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
            "done": "aggregate_response",
            "error": "chat_reply",
        }
    )

    graph.add_edge("aggregate_response", END)
    graph.add_edge("chat_reply", END)

    return graph.compile(checkpointer=checkpointer if checkpointer is not None else MemorySaver())


def get_conversation_graph(checkpointer):
    """为当前应用生命周期构建图，避免复用已关闭连接。"""
    return build_conversation_graph(checkpointer)
