"""
ReAct 执行循环 — Think → Act → Observe → Think → ...

每个 Plan 步骤展开为多次工具调用的 ReAct 循环：
- Think: LLM 分析当前状态，决定下一步
- Act: 调用工具
- Observe: 接收工具返回结果，判断是否完成步骤

使用 LangGraph prebuilt create_react_agent，自动处理 tool_call → tool_result 循环。
"""

from typing import Any
import re
from loguru import logger
from langgraph.prebuilt import create_react_agent

from app.llm.client import LLMAdapter
from app.llm.llm_client import ensure_tools_compatible_with_thinking
from app.tools.registry import get_tools_for_level, get_tool, get_level
from app.core.permission_manager import PermissionLevel
from app.tools.results import human_excerpt, parse_receipt

# ReAct Agent 系统提示词
REACT_SYSTEM_PROMPT = """你是 StoryCraft 的小说创作 AI 助手。

你通过调用工具来完成用户请求。每次操作前先思考：
1. 需要什么信息？
2. 哪个工具能提供这些信息？
3. 工具返回了什么？还需要什么？

规则：
- 查询类操作（query_*、search_*、get_*、diagnose_*）直接执行
- 写入类操作（generate_*、save_*、create_*、update_*、review_*、extract_*、analyze_*）在确认后执行
- 先查询再写入：生成章节前必须查询前文和角色信息
- **不要向用户索要你自己能查到的内容**：需要角色、大纲、设定、前文时先调用查询工具；
  写入类工具的回执里已经写明改了哪些字段与改成什么，据实汇报即可
- 完成后汇总结果给用户
"""

# 通用失败状态前缀；特殊工具回执在下方单独判定。
_FAILURE_PREFIX = ("错误",)
# 系统级异常只匹配状态开头，不能扫描用户标题、设定或故事正文。
_SYSTEM_ERROR_MARKERS = ("未注入", "未初始化", "权限不足", "工具不存在", "数据库未")
# 写操作（L2+）的失败状态前缀
_WRITE_FAILURE_PREFIXES = (
    "失败", "审查失败", "分析失败", "生成失败", "获取失败", "更新失败",
    "更新章节失败", "更新大纲失败", "删除失败", "回退失败", "保存失败",
    "已拒绝", "无法生成", "无法更新", "未解析到", "未找到", "dry_run", "（dry_run",
)
# 回执**末尾**的状态（补丁类工具先给摘要，最后一行才写保存结果）
_RECEIPT_TAIL_PREFIXES = ("保存失败", "dry_run", "（dry_run")

# 各工具现有的异常/拒绝分支，不把这些词扩散到其他工具的自由文本中。
_TOOL_FAILURE_PREFIXES = {
    "query_previous_chapters": ("查询章节失败:", "查询章节失败："),
    "search_project_memory": ("搜索失败:", "搜索失败："),
    "search_reference_knowledge": ("参考资料搜索失败:", "参考资料搜索失败："),
    "get_outline": ("获取大纲失败:", "获取大纲失败："),
    "get_chapter_detail": ("获取章节失败:", "获取章节失败："),
    "get_volume_structure": ("获取分卷失败:", "获取分卷失败："),
    "create_project": ("创建失败:", "创建失败："),
    "create_entity": ("新增实体失败:", "新增实体失败："),
    "apply_chapter_patch": ("读取章节失败:", "读取章节失败："),
    "extract_entities": ("提取失败:", "提取失败："),
    "upload_reference_material": ("上传失败:", "上传失败："),
    "manage_references": ("操作失败:", "操作失败：", "不支持的操作:"),
    "generate_overall_outline": ("项目不存在:", "项目不存在："),
    "update_outline": ("LLM 返回格式错误，无法解析:", "LLM 返回的 JSON 格式有误:"),
}


def _looks_like_tool_error(tool_name: str, text: str) -> bool:
    """工具把失败写成了"正常字符串"时能否识别出来。

    背景：`query_tools` / `manage_tools` / `execute_tools` 里大量分支用
    `return "错误：entity_manager 未注入"` 这类字符串表达失败，而调用方只看
    `status`，于是这些失败会被计成"步骤完成"，最后汇报成"执行成功"。

    判定规则（**按状态前缀判断，不扫描回执正文**）：
    1. 首行以 `错误` 或系统级异常标记开头 → 失败（对查询工具也适用）
    2. 写操作（L2+）首行以失败状态前缀开头（`审查失败:`、`已拒绝保存：`、
       `未找到`、`无法生成`…）→ 失败
    3. 按具体工具的异常分支识别特殊回执，如章纲生成但未保存。
    4. 仅补丁工具的最后一个非空行出现保存失败或 dry_run → 失败。

    为什么不扫全篇关键词：审查/分析类工具的成功回执里可能包含模型自由文本
    （例如审查建议写"读者无法共情主角的动机"），按关键词扫全篇会把**成功误判为失败**。
    """
    text = (text or "").strip()
    receipt = parse_receipt(text)
    if receipt is not None:
        return receipt.status != "success"
    if not text:
        return False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    first = lines[0]

    if first.startswith(_FAILURE_PREFIX + _SYSTEM_ERROR_MARKERS):
        return True
    # 兼容历史回执。基础设施异常与权限等级无关；L1 未找到仍是正常空结果。
    if first.startswith(_TOOL_FAILURE_PREFIXES.get(tool_name, ())):
        return True

    try:
        from app.tools.registry import get_level

        is_write = get_level(tool_name) >= 2
    except Exception:
        is_write = False
    if not is_write:
        # 查询类工具的"未找到 XXX"是正常结果，不能当失败
        return False

    if first.startswith(_WRITE_FAILURE_PREFIXES):
        return True
    if first.startswith(_TOOL_FAILURE_PREFIXES.get(tool_name, ())):
        return True
    if tool_name == "generate_chapter_outline":
        return re.fullmatch(r"章纲（第 \d+ 章） ⚠️ 未保存：", first) is not None
    if tool_name == "delete_chapter":
        return re.fullmatch(r"删除第 \d+ 章失败", first) is not None
    if tool_name == "update_outline":
        return first.startswith("项目 ") and first.endswith(" 还没有总纲，请先生成")
    return tool_name == "apply_chapter_patch" and lines[-1].startswith(_RECEIPT_TAIL_PREFIXES)


CHAPTER_EDIT_TOOLS = frozenset({"update_chapter_content", "apply_chapter_patch"})


class VerificationPendingError(ValueError):
    """写入可能已发生，核验前禁止自动重放写操作。"""


def _unverified_response(messages: list[str], tool_calls: list[str],
                         tool_trace: list[dict[str, Any]] | None = None) -> dict:
    return {
        "status": "error", "outcome_status": "unverified",
        "write_may_have_occurred": True,
        "result": "写入可能已发生，但核验未通过；已停止后续写入，请先查询确认，不要直接重复执行。\n" + "\n".join(messages),
        "tool_calls": tool_calls,
        "tool_trace": tool_trace or [],
    }


def _tool_trace_entry(tool: str, args: Any, result: Any, status: str,
                      data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "tool": tool or "",
        "args": args if isinstance(args, dict) else {},
        "result": "" if result is None else str(result),
        "status": status,
        # 回执里的结构化结果（如正文改动的前后对比）：轨迹要能展开看到
        "data": data or {},
    }


def _build_tool_trace(messages: list) -> list[dict[str, Any]]:
    """把 ReAct 的消息序列整理成"入参 + 结果"的工具调用轨迹。

    以前只记工具**名字**（`tool_calls=["save_chapter"]`）：前端拿到的是一串名字，
    看不出传了什么参数、返回了什么，出问题时只能翻后端日志。
    这里按 tool_call_id 把 AIMessage 的调用和 ToolMessage 的回执对上。
    """
    trace: list[dict[str, Any]] = []
    index_by_id: dict[str, int] = {}

    for msg in messages:
        for call in (getattr(msg, "tool_calls", None) or []):
            call_id = str(call.get("id") or "")
            entry = _tool_trace_entry(call.get("name", ""), call.get("args"), "", "running")
            index_by_id[call_id] = len(trace)
            trace.append(entry)

        if getattr(msg, "type", None) != "tool":
            continue

        call_id = str(getattr(msg, "tool_call_id", None) or "")
        name = getattr(msg, "name", None) or ""
        content = str(getattr(msg, "content", "") or "")
        receipt = parse_receipt(content)
        failed = getattr(msg, "status", "success") == "error" or _looks_like_tool_error(name, content)
        if receipt and receipt.status == "unverified":
            status = "unverified"
        else:
            status = "error" if failed else "done"

        idx = index_by_id.get(call_id)
        if idx is None:
            # 没对上调用（例如模型没给 tool_call_id）：单独记一条，不要丢掉这次调用
            trace.append(_tool_trace_entry(name, {}, content, status, receipt.data if receipt else None))
            if call_id:
                index_by_id[call_id] = len(trace) - 1
            continue
        trace[idx]["result"] = content
        trace[idx]["status"] = status
        trace[idx]["data"] = (receipt.data if receipt else None) or {}
        if not trace[idx]["tool"]:
            trace[idx]["tool"] = name

    return trace


def _guard_model_response(state, *, allowed_writes=frozenset(), project_id=None, chapter_number=None):
    """在 ToolNode 执行前校验整批调用，拒绝截断和越界写入。"""
    message = state["messages"][-1]
    if (getattr(message, "response_metadata", None) or {}).get("finish_reason") == "length":
        raise ValueError("模型输出被截断（finish_reason=length），本轮工具未执行")
    if getattr(message, "invalid_tool_calls", None):
        raise ValueError("模型工具参数不完整，本轮工具未执行")
    calls = getattr(message, "tool_calls", []) or []
    if sum(get_level(call.get("name", "")) >= 2 for call in calls) > 1:
        raise ValueError("一次只能提交一个写操作，必须核验本次回执后再继续")
    for call in calls:
        name = call.get("name", "")
        args = call.get("args", {})
        if get_level(name) >= 2:
            for prior in state["messages"][:-1]:
                if getattr(prior, "type", None) == "tool":
                    receipt = parse_receipt(prior.content)
                    if receipt and receipt.status == "unverified":
                        raise VerificationPendingError(receipt.message)
        if get_level(name) >= 2 and name not in allowed_writes:
            raise ValueError(f"权限不足：{name} 不在当前步骤授权范围内")
        if project_id and args.get("project_id", project_id) != project_id:
            # 只陈述"参数与当前项目不符"这一客观事实，不臆断模型为什么填错
            # （可能是书名、可能是别的项目 ID、也可能是笔误），排查时更有用。
            raise ValueError(
                f"参数不一致：{name} 的 project_id={args.get('project_id')!r} 与当前项目不符；"
                f"请使用系统提示中给出的内部项目ID，不要用书名或猜测的 ID。"
            )
        if name in CHAPTER_EDIT_TOOLS and chapter_number is not None and args.get("chapter_number") != chapter_number:
            raise ValueError(
                f"参数不一致：正文修改指向第 {args.get('chapter_number')} 章，"
                f"当前步骤只授权第 {chapter_number} 章"
            )
    return {}


class ReActExecutor:
    """ReAct 执行器：将 Plan 步骤展开为 Think→Act→Observe 循环"""

    def __init__(self, llm_adapter: LLMAdapter):
        self.llm = llm_adapter
        self._agent_cache: dict[tuple, Any] = {}

    def _build_agent(self, permission_level: int = 1, allowed_writes=frozenset(), project_id=None, chapter_number=None):
        """构建 ReAct Agent，按权限级别筛选可用工具"""
        cache_key = (permission_level, tuple(sorted(allowed_writes)), project_id, chapter_number)
        if cache_key in self._agent_cache:
            return self._agent_cache[cache_key]

        tools = [t for t in get_tools_for_level(permission_level) if get_level(t.name) == 1 or t.name in allowed_writes]
        if not tools:
            logger.warning(f"[ReAct] 无可用工具 (Level <= {permission_level})")

        # 思考模式与工具调用不兼容（必须回传 reasoning_content，否则 400），提前拦住
        ensure_tools_compatible_with_thinking()

        # 使用 langgraph prebuilt create_react_agent
        # ⚠️ 该 API 已标记弃用：LangGraph V1 起迁到 langchain.agents.create_agent，
        # V2 会移除。新 API **没有 post_model_hook**（只有 middleware），所以迁移
        # 必须把 _guard_model_response 改写成 AgentMiddleware，而不是换个 import。
        # 护栏：tests/test_tool_receipts.py::test_create_react_agent_still_supports_post_model_hook
        agent = create_react_agent(
            model=self.llm.lc_model,
            tools=tools,
            prompt=REACT_SYSTEM_PROMPT,
            post_model_hook=lambda state: _guard_model_response(
                state, allowed_writes=allowed_writes, project_id=project_id, chapter_number=chapter_number
            ),
        )
        # 项目/章节级授权不进入全局缓存，避免项目越多缓存越大。
        if project_id is None:
            self._agent_cache[cache_key] = agent
        logger.info(f"[ReAct] Agent 已构建: {len(tools)} 个工具 (Level <= {permission_level})")
        return agent

    async def execute_step(
        self,
        project_id: str,
        step: dict[str, Any],
        plan_context: str = "",
    ) -> dict[str, Any]:
        """
        执行单个计划步骤。

        一个步骤可能展开为多次工具调用：
          Think: 先查前几章内容
          Act: query_previous_chapters("1-2")
          Observe: "第1章XXX, 第2章YYY..."
          Think: 查主角当前状态
          Act: query_character("主角")
          Observe: "炼气三层..."
          Think: 信息足够，开始生成
          Act: generate_chapter_content(...)
          Observe: [章节正文]
          → 步骤完成

        Args:
            project_id: 项目ID
            step: 步骤定义 {tool, description, args, permission_level}
            plan_context: 计划上下文

        Returns:
            {status, result, tool_calls[]}
        """
        tool_name = step.get("tool", "")
        permission_level = step.get("permission_level", 1)

        logger.info(f"[ReAct] 执行步骤: {tool_name} (Level {permission_level})")

        # 有明确工具的步骤直接调用（避免 create_react_agent 的线程池丢失 ContextVar）
        if tool_name:
            return await self._execute_single_tool(project_id, step, plan_context)

        # 无指定工具的步骤：使用 ReAct Agent 自主推理
        return await self._execute_with_react(project_id, step, plan_context)

    async def _execute_single_tool(
        self,
        project_id: str,
        step: dict[str, Any],
        plan_context: str = "",
    ) -> dict[str, Any]:
        """直接执行单个工具"""
        tool_name = step["tool"]
        tool_func = get_tool(tool_name)
        args = dict(step.get("args", {}))
        permission_level = step.get("permission_level", 1)

        if not tool_func:
            return {
                "status": "error",
                "result": f"工具不存在: {tool_name}",
                "tool_calls": [tool_name],
                "tool_trace": [_tool_trace_entry(tool_name, args, f"工具不存在: {tool_name}", "error")],
            }

        # 权限校验：工具等级不能超过步骤声明的权限等级
        tool_level = get_level(tool_name)
        if tool_level > permission_level:
            logger.warning(f"[ReAct] 权限拒绝: 工具 {tool_name} 需要 Level {tool_level}，但步骤仅授权 Level {permission_level}")
            denied = f"权限不足：{tool_name} 需要 Level {tool_level} 权限，当前步骤仅授权 Level {permission_level}"
            return {
                "status": "error",
                "result": denied,
                "tool_calls": [tool_name],
                "tool_trace": [_tool_trace_entry(tool_name, args, denied, "error")],
            }

        # 修改指令不是新正文：先查询、生成完整改稿，再调用保存工具。
        if tool_name == "update_chapter_content" and (not args.get("content") or not args.get("expected_revision")):
            logger.info("[ReAct] 改写步骤尚无新正文，先查询并生成改稿后保存")
            return await self._execute_with_react(project_id, step, plan_context)

        # 补丁同理：还没读出原文、也没写出补丁时，先让 ReAct 去读全文再提交补丁。
        if tool_name == "apply_chapter_patch" and (not args.get("edits") or not args.get("expected_revision")):
            logger.info("[ReAct] 改写步骤尚无补丁内容，先查询原文再生成补丁")
            return await self._execute_with_react(project_id, step, plan_context)

        try:
            # 确保 project_id 在参数中
            if args.get("project_id") and args["project_id"] != project_id:
                return {
                    "status": "error",
                    "result": "权限不足：工具调用指向其他项目",
                    "tool_calls": [tool_name],
                    "tool_trace": [_tool_trace_entry(tool_name, args, "权限不足：工具调用指向其他项目", "error")],
                }
            args["project_id"] = project_id

            # DEBUG: 检查服务注入状态
            from app.tools.query_tools import _services
            logger.info(f"[ReAct] 执行工具 {tool_name}, _services keys={list(_services.keys())[:3] if _services else 'EMPTY'}")

            result = await tool_func.ainvoke(args)
            text = str(result)
            receipt = parse_receipt(text)
            if receipt and receipt.status == "unverified":
                return _unverified_response([receipt.message], [tool_name],
                                            [_tool_trace_entry(tool_name, args, receipt.message, "unverified")])
            if _looks_like_tool_error(tool_name, text):
                # 工具用字符串表达失败时，必须如实标成 error，否则会被计成"步骤完成"
                logger.warning(f"[ReAct] 工具 {tool_name} 返回失败信息: {text[:120]}")
                from app.core.agent_metrics import record_tool_error_string

                record_tool_error_string(tool=tool_name)
                readable = receipt.message if receipt else text
                return {
                    "status": "error",
                    "result": readable,
                    "tool_calls": [tool_name],
                    "tool_trace": [_tool_trace_entry(tool_name, args, readable, "error")],
                }
            readable = receipt.message if receipt else text
            return {
                "status": "completed",
                "result": readable,
                "tool_calls": [tool_name],
                "tool_trace": [_tool_trace_entry(tool_name, args, readable, "done",
                                                 receipt.data if receipt else None)],
            }
        except Exception as e:
            err_str = str(e)
            # 参数校验失败（缺少必要参数）→ 降级到 ReAct Agent 自主推理
            if "validation error" in err_str.lower() or "field required" in err_str.lower():
                logger.warning(f"[ReAct] 工具 {tool_name} 参数不足，降级到 ReAct Agent: {err_str[:100]}")
                return await self._execute_with_react(project_id, step, plan_context or "")
            logger.error(f"[ReAct] 工具 {tool_name} 执行失败: {e}")
            return {
                "status": "error",
                "result": f"执行失败: {e}",
                "tool_calls": [tool_name],
                "tool_trace": [_tool_trace_entry(tool_name, args, f"执行失败: {e}", "error")],
            }

    async def _execute_with_react(
        self,
        project_id: str,
        step: dict[str, Any],
        plan_context: str,
    ) -> dict[str, Any]:
        """使用 ReAct Agent 自主推理执行复杂步骤"""
        permission_level = step.get("permission_level", 2)
        expected = step.get("tool", "")
        allowed_writes = CHAPTER_EDIT_TOOLS if expected in CHAPTER_EDIT_TOOLS else frozenset({expected}) if expected else frozenset()
        agent = self._build_agent(
            permission_level, allowed_writes=allowed_writes, project_id=project_id,
            chapter_number=step.get("args", {}).get("chapter_number"),
        )

        description = step.get("description", "")
        args = step.get("args", {})

        user_message = f"""项目ID: {project_id}
当前任务: {description}
可用参数: {args}
计划上下文: {plan_context}

请调用合适的工具完成此任务。先查询必要信息，再执行操作。"""
        if step.get("tool") in ("update_chapter_content", "apply_chapter_patch"):
            user_message += (
                "\n这是正文改写任务，按下面两步走：\n"
                "1) 先用 get_chapter_detail 读取该章**完整正文**（默认就是全文，不要传 max_chars）、"
                "必要时再查大纲与设定；\n"
                "2) 用 apply_chapter_patch 提交 SEARCH/REPLACE 补丁：SEARCH 片段要从正文里逐字复制、"
                "保证唯一命中，只写被改动的那部分，**不要整章重写**。\n"
                "只有当用户明确要求整章重写、或改动大到补丁无法表达时，才用 "
                "update_chapter_content 提交完整新正文。\n"
                "无论用哪个工具，都必须拿到成功回执后才能汇报已更新。"
                "保存时必须把读取结果的版本指纹原样传入 expected_revision；版本冲突必须重新读取。"
            )

        try:
            result = await agent.ainvoke({
                "messages": [("user", user_message)]
            })

            # 提取最终回复
            messages = result.get("messages", [])
            final_content = ""
            tool_calls_used = []
            tool_names_by_id = {}
            outcomes = {}
            unverified = []
            failure_messages = []
            truncated = False

            for msg in messages:
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        tool_calls_used.append(tc.get("name", ""))
                        tool_names_by_id[tc.get("id")] = tc.get("name", "")
                # 输出被 max_tokens 掐断时，工具参数可能只有半截（正文改写会写出半句话），
                # 这种"半成品"绝不能当成成功步骤落库。
                metadata = getattr(msg, "response_metadata", None) or {}
                if metadata.get("finish_reason") == "length":
                    truncated = True
                if getattr(msg, "type", None) == "tool":
                    name = getattr(msg, "name", None) or tool_names_by_id.get(getattr(msg, "tool_call_id", None), "")
                    outcomes[name] = (
                        getattr(msg, "status", "success") != "error"
                        and not _looks_like_tool_error(name, str(msg.content))
                    )
                    receipt = parse_receipt(str(msg.content))
                    if receipt and receipt.status == "unverified":
                        unverified.append(receipt.message)
                    if not outcomes[name]:
                        failure_messages.append(receipt.message if receipt else str(msg.content))
                if getattr(msg, "type", None) == "ai" and msg.content and not getattr(msg, "tool_calls", None):
                    final_content = msg.content

            # 入参 + 结果的完整轨迹：只有工具名列表时，前端看不出"传了什么、返回了什么"
            tool_trace = _build_tool_trace(messages)

            if not truncated and not final_content:
                # 以前这里直接取 messages[-1]：模型只调工具、没给结论时，工具回执会被当成步骤结果
                # 交给汇总（用户最终会收到回执原文）。退回"可读的观察摘要 + 明确说明未形成结论"。
                observations = [
                    str(getattr(m, "content", "")) for m in messages
                    if getattr(m, "type", None) == "tool" and getattr(m, "content", "")
                ]
                if observations:
                    final_content = (
                        "（模型未给出结论，以下是最后一次工具观察）\n"
                        + human_excerpt(observations[-1], 600)
                    )

            if unverified:
                return _unverified_response(unverified, tool_calls_used, tool_trace)

            if truncated:
                return {
                    "status": "error",
                    "result": (
                        "执行未完成：模型输出被 max_tokens 截断（finish_reason=length），"
                        "工具参数可能只有半截。请调大 AGENT_MAX_OUTPUT_TOKENS，"
                        "或把长章节改写拆成多次（每次一段）后重试。"
                    ),
                    "tool_calls": tool_calls_used,
                    "tool_trace": tool_trace,
                }

            expected = step.get("tool", "")
            if any(not ok for ok in outcomes.values()) or (
                expected and get_level(expected) >= 2 and not any(outcomes.get(name) for name in allowed_writes)
            ):
                return {
                    "status": "error",
                    "result": f"执行未完成：工具失败或未收到 {expected or '目标工具'} 的成功回执。\n" + "\n".join(failure_messages),
                    "tool_calls": tool_calls_used,
                    "tool_trace": tool_trace,
                }

            return {
                "status": "completed",
                "result": final_content or f"完成: {description}",
                "tool_calls": tool_calls_used,
                "tool_trace": tool_trace,
            }
        except VerificationPendingError as e:
            return _unverified_response([str(e)], [expected] if expected else [])
        except Exception as e:
            logger.error(f"[ReAct] ReAct 执行失败: {e}")
            return {
                "status": "error",
                "result": f"ReAct 执行失败: {e}",
                "tool_calls": [],
                "tool_trace": [],
            }


# ── 全局单例（由 main.py 在启动时初始化）──

_react_executor: ReActExecutor | None = None


def get_react_executor() -> ReActExecutor | None:
    """获取全局 ReAct 执行器"""
    return _react_executor


def set_react_executor(executor: ReActExecutor) -> None:
    """设置全局 ReAct 执行器"""
    global _react_executor
    _react_executor = executor
    logger.info("[ReAct] 全局执行器已设置")
