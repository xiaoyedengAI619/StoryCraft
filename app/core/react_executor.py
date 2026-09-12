"""
ReAct 执行循环 — Think → Act → Observe → Think → ...

每个 Plan 步骤展开为多次工具调用的 ReAct 循环：
- Think: LLM 分析当前状态，决定下一步
- Act: 调用工具
- Observe: 接收工具返回结果，判断是否完成步骤

使用 LangGraph prebuilt create_react_agent，自动处理 tool_call → tool_result 循环。
"""

from typing import Any
from loguru import logger
from langgraph.prebuilt import create_react_agent

from app.llm.client import LLMAdapter
from app.llm.llm_client import ensure_tools_compatible_with_thinking
from app.tools.registry import get_tools_for_level, get_tool, get_level
from app.core.permission_manager import PermissionLevel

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


def _looks_like_tool_error(tool_name: str, text: str) -> bool:
    """工具把失败写成了"正常字符串"时能否识别出来。

    背景：`query_tools` / `manage_tools` / `execute_tools` 里大量分支用
    `return "错误：entity_manager 未注入"` 这类字符串表达失败，而调用方只看
    `status`，于是这些失败会被计成"步骤完成"，最后汇报成"执行成功"。
    这里做一次统一判定：写操作（L2+）返回失败/未找到算失败；
    查询类工具的"未找到"是正常结果，不误判。
    """
    text = (text or "").strip()
    if text.startswith("错误"):
        return True
    if any(marker in text for marker in ("未注入", "未初始化", "权限不足", "工具不存在")):
        return True
    try:
        from app.tools.registry import get_level

        if get_level(tool_name) >= 2 and any(marker in text for marker in ("失败", "未找到", "无法")):
            return True
    except Exception:
        pass
    return False


class ReActExecutor:
    """ReAct 执行器：将 Plan 步骤展开为 Think→Act→Observe 循环"""

    def __init__(self, llm_adapter: LLMAdapter):
        self.llm = llm_adapter
        self._agent_cache: dict[int, Any] = {}

    def _build_agent(self, permission_level: int = 1):
        """构建 ReAct Agent，按权限级别筛选可用工具"""
        cache_key = permission_level
        if cache_key in self._agent_cache:
            return self._agent_cache[cache_key]

        tools = get_tools_for_level(permission_level)
        if not tools:
            logger.warning(f"[ReAct] 无可用工具 (Level <= {permission_level})")

        # 思考模式与工具调用不兼容（必须回传 reasoning_content，否则 400），提前拦住
        ensure_tools_compatible_with_thinking()

        # 使用 langgraph prebuilt create_react_agent
        agent = create_react_agent(
            model=self.llm.lc_model,
            tools=tools,
            prompt=REACT_SYSTEM_PROMPT,
        )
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
        args = step.get("args", {})
        permission_level = step.get("permission_level", 1)

        if not tool_func:
            return {
                "status": "error",
                "result": f"工具不存在: {tool_name}",
            }

        # 权限校验：工具等级不能超过步骤声明的权限等级
        tool_level = get_level(tool_name)
        if tool_level > permission_level:
            logger.warning(f"[ReAct] 权限拒绝: 工具 {tool_name} 需要 Level {tool_level}，但步骤仅授权 Level {permission_level}")
            return {
                "status": "error",
                "result": f"权限不足：{tool_name} 需要 Level {tool_level} 权限，当前步骤仅授权 Level {permission_level}",
            }

        # 修改指令不是新正文：先查询、生成完整改稿，再调用保存工具。
        if tool_name == "update_chapter_content" and not args.get("content"):
            logger.info("[ReAct] 改写步骤尚无新正文，先查询并生成改稿后保存")
            return await self._execute_with_react(project_id, step, plan_context)

        try:
            # 确保 project_id 在参数中
            if not args.get("project_id"):
                args["project_id"] = project_id

            # DEBUG: 检查服务注入状态
            from app.tools.query_tools import _services
            logger.info(f"[ReAct] 执行工具 {tool_name}, _services keys={list(_services.keys())[:3] if _services else 'EMPTY'}")

            result = await tool_func.ainvoke(args)
            text = str(result)
            if _looks_like_tool_error(tool_name, text):
                # 工具用字符串表达失败时，必须如实标成 error，否则会被计成"步骤完成"
                logger.warning(f"[ReAct] 工具 {tool_name} 返回失败信息: {text[:120]}")
                from app.core.agent_metrics import record_tool_error_string

                record_tool_error_string(tool=tool_name)
                return {
                    "status": "error",
                    "result": text,
                    "tool_calls": [tool_name],
                }
            return {
                "status": "completed",
                "result": text,
                "tool_calls": [tool_name],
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
            }

    async def _execute_with_react(
        self,
        project_id: str,
        step: dict[str, Any],
        plan_context: str,
    ) -> dict[str, Any]:
        """使用 ReAct Agent 自主推理执行复杂步骤"""
        permission_level = step.get("permission_level", 2)
        agent = self._build_agent(permission_level)

        description = step.get("description", "")
        args = step.get("args", {})

        user_message = f"""项目ID: {project_id}
当前任务: {description}
可用参数: {args}
计划上下文: {plan_context}

请调用合适的工具完成此任务。先查询必要信息，再执行操作。"""
        if step.get("tool") == "update_chapter_content":
            user_message += (
                "\n这是正文改写任务：先查询该章原文、大纲与设定，按当前任务生成完整的新正文，"
                "再调用 update_chapter_content，content 必须是完整改稿，不得为空或只填修改指令。"
                "只有保存工具明确成功后才能汇报已更新。"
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

            for msg in messages:
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        tool_calls_used.append(tc.get("name", ""))
                        tool_names_by_id[tc.get("id")] = tc.get("name", "")
                if getattr(msg, "type", None) == "tool":
                    name = getattr(msg, "name", None) or tool_names_by_id.get(getattr(msg, "tool_call_id", None), "")
                    outcomes[name] = (
                        getattr(msg, "status", "success") != "error"
                        and not _looks_like_tool_error(name, str(msg.content))
                    )
                if hasattr(msg, "content") and msg.content and not hasattr(msg, "tool_calls"):
                    final_content = msg.content

            if not final_content and messages:
                final_content = str(messages[-1].content) if hasattr(messages[-1], "content") else str(messages[-1])

            expected = step.get("tool", "")
            if any(not ok for ok in outcomes.values()) or (
                expected and get_level(expected) >= 2 and not outcomes.get(expected)
            ):
                return {
                    "status": "error",
                    "result": f"执行未完成：工具失败或未收到 {expected or '目标工具'} 的成功回执。",
                    "tool_calls": tool_calls_used,
                }

            return {
                "status": "completed",
                "result": final_content or f"完成: {description}",
                "tool_calls": tool_calls_used,
            }
        except Exception as e:
            logger.error(f"[ReAct] ReAct 执行失败: {e}")
            return {
                "status": "error",
                "result": f"ReAct 执行失败: {e}",
                "tool_calls": [],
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
