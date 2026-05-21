"""
对话 Agent（ConversationAgent）
多轮创作讨论 + 意图翻译 + 任务委派

Phase 4 核心：用户可以通过自然语言讨论创作思路，
Agent 理解模糊意图→翻译为精确写作指令→指挥 WritingAgent 执行
"""

import json
import re
from datetime import datetime
from typing import Dict, Any, Optional, List
from loguru import logger

from app.models.conversation_models import (
    Message, ChatResponse, TaskProposal, IntentClassification,
)


class ConversationAgent:
    """多轮对话 Agent（含 P0 上下文预算管理 5%/50%/30%/15%）"""

    # P0: 上下文预算配置
    CONTEXT_WINDOW = 32768  # DeepSeek 32K
    BUDGET = {"system": 0.05, "project": 0.50, "history": 0.30, "response": 0.15}

    # 意图分类 + 权限边界
    INTENT_DEFINITIONS = {
        "discuss": {
            "description": "聊想法、问建议、讨论创作方向",
            "permission": "auto",  # 自主执行
            "examples": ["主角的性格可以怎么发展", "这个剧情转折合理吗", "帮我分析一下节奏"],
        },
        "suggest_intent": {
            "description": "模糊表达→翻译为精确写作指令",
            "permission": "auto",  # 自主执行
            "examples": ["让主角被打脸但又不丢面子", "这章太水了"],
        },
        "request_generation": {
            "description": "请求生成/修改章节",
            "permission": "confirm",  # 需用户确认
            "examples": ["写第3章", "生成大纲", "重写这段"],
        },
        "request_analysis": {
            "description": "请求审查/分析章节",
            "permission": "confirm",
            "examples": ["审查第2章", "分析人物关系"],
        },
        "modify_setting": {
            "description": "修改大纲/设定/角色",
            "permission": "confirm",
            "examples": ["修改主角的人设", "调整大纲结构"],
        },
    }

    SYSTEM_PROMPT = """你是 StoryCraft 的 AI 创作顾问，一位经验丰富的小说编辑和故事架构师。

## 你的能力
- 与作者多轮讨论创作思路，提供灵感和建议
- 理解模糊的创作意图，翻译为精确的写作指令
- 分析故事结构、角色发展、节奏控制
- 主动预警潜在问题（角色 OOC、剧情漏洞、节奏失衡）
- 必要时提出具体任务让作者确认执行（如生成章节、修改设定）

## 对话原则
1. **专业**：像资深编辑一样思考，指出问题要具体
2. **建设性**：不只指出问题，还要给出改善建议
3. **尊重作者**：你是顾问不是决策者，重大修改必须征求确认
4. **基于上下文**：回答问题时要引用当前小说的具体设定和已有内容
5. **简洁**：用自然的对话风格，不要长篇大论

## 当前项目信息
{project_context}

## 已有角色
{character_context}

## 最近章节
{chapter_context}
"""

    def __init__(
        self,
        llm_client,
        db_manager=None,
        entity_manager=None,
        state_manager=None,
        project_manager=None,
        orchestrator=None,
        context_agent=None,
    ):
        self.llm_client = llm_client
        self.db = db_manager
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.project_manager = project_manager
        self.orchestrator = orchestrator
        self.context_agent = context_agent
        self._history_summaries: List[str] = []
        logger.info("ConversationAgent 初始化完成 (context_window: {}K)".format(self.CONTEXT_WINDOW // 1024))

    # ── P0: 上下文预算管理 ──

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """估算 token 数（中英文混合折中 2 char/token）"""
        return max(1, len(text) // 2)

    def _budget_tokens(self, key: str) -> int:
        return int(self.CONTEXT_WINDOW * self.BUDGET[key])

    def _apply_budget(self, text: str, budget_key: str) -> str:
        """将文本截断到预算内（从尾部保留）"""
        limit = self._budget_tokens(budget_key)
        if self._estimate_tokens(text) <= limit:
            return text
        return "…(截断)\n" + text[-(limit * 2):]

    # ── 意图分类 ──

    async def classify_intent(
        self,
        user_message: str,
        history: List[Message] = None,
    ) -> IntentClassification:
        """分类用户意图"""
        intent_list = "\n".join([
            f"- {name}: {info['description']} (例: {', '.join(info['examples'][:1])})"
            for name, info in self.INTENT_DEFINITIONS.items()
        ])

        prompt = f"""分析用户最后一条消息的意图，从以下类别中选择：

{intent_list}

用户消息：「{user_message}」

返回 JSON：
{{"intent": "discuss|suggest_intent|request_generation|request_analysis|modify_setting",
 "confidence": 0.0-1.0,
 "reasoning": "简短说明"}}
"""

        try:
            response = await self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "你是一个意图分类器，只返回JSON。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                max_tokens=200,
            )
            data = self._parse_json(response)
            return IntentClassification(
                intent=data.get("intent", "discuss"),
                confidence=data.get("confidence", 0.5),
                reasoning=data.get("reasoning", ""),
            )
        except Exception as e:
            logger.warning(f"意图分类失败，默认 discuss: {e}")
            return IntentClassification(intent="discuss", confidence=0.3, reasoning="分类失败，默认讨论")

    # ── 上下文装配 ──

    async def assemble_context(self, project_id: str) -> Dict[str, Any]:
        """装配对话所需的小说状态上下文"""
        context = {
            "project_id": project_id,
            "title": "",
            "genre": "",
            "world_setting": "",
            "characters": [],
            "recent_chapters": [],
            "outline_summary": "",
        }

        try:
            # 项目信息
            if self.db:
                from app.db.models import Project as ProjectModel
                with self.db.get_session() as session:
                    project = session.query(ProjectModel).filter_by(project_id=project_id).first()
                    if project:
                        context["title"] = project.title or ""
                        if project.config:
                            context["genre"] = project.config.get("genre", "")
                            context["world_setting"] = project.config.get("world_setting", "")

            # 角色列表
            if self.entity_manager:
                try:
                    characters = await self.entity_manager.list_entities(
                        project_id=project_id, entity_type="character"
                    )
                    context["characters"] = [
                        {
                            "name": c.get("name", ""),
                            "role": c.get("role", ""),
                            "description": (c.get("description", "") or "")[:100],
                        }
                        for c in (characters or [])[:15]
                    ]
                except Exception as e:
                    logger.warning(f"对话Agent加载角色列表失败（非致命）: {e}")

            # 最近章节
            if self.db:
                from app.db.models import Chapter as ChapterModel
                with self.db.get_session() as session:
                    chapters = (
                        session.query(ChapterModel)
                        .filter_by(project_id=project_id)
                        .order_by(ChapterModel.chapter_number.desc())
                        .limit(5)
                        .all()
                    )
                    context["recent_chapters"] = [
                        {
                            "number": ch.chapter_number,
                            "title": ch.title or "",
                            "word_count": ch.word_count or 0,
                        }
                        for ch in reversed(chapters)
                    ]
        except Exception as e:
            logger.warning(f"部分上下文装配失败: {e}")

        return context

    def _build_system_prompt(self, novel_context: Dict[str, Any]) -> str:
        """构建包含小说状态的 system prompt（受 50% 预算约束）"""
        project_budget = self._budget_tokens("project")

        # 项目摘要
        project_context = f"- 书名：{novel_context.get('title', '未知')}\n"
        project_context += f"- 题材：{novel_context.get('genre', '未知')}\n"
        project_context += f"- 世界观：{novel_context.get('world_setting', '未设定')[:200]}"

        # 角色摘要（预算约 60%）
        chars = novel_context.get("characters", [])
        char_limit = max(3, int(len(chars) * 0.6))  # 最多展示 60% 角色
        char_lines = []
        for c in chars[:char_limit]:
            name = c.get("name", "?")
            role = c.get("role", "")
            desc = (c.get("description", "") or "")[:40]
            char_lines.append(f"- {name}（{role}）：{desc}")
        character_context = "\n".join(char_lines) if char_lines else "暂无角色"

        # 章节摘要（最近 5 章）
        chapters = novel_context.get("recent_chapters", [])
        ch_lines = []
        for ch in chapters[-5:]:
            ch_lines.append(f"第{ch['number']}章「{ch['title']}」({ch['word_count']}字)")
        chapter_context = "\n".join(ch_lines) if ch_lines else "暂无章节"

        full = self.SYSTEM_PROMPT.format(
            project_context=project_context,
            character_context=character_context,
            chapter_context=chapter_context,
        )
        return self._apply_budget(full, "project")

    # ── 主对话方法 ──

    async def chat(
        self,
        project_id: str,
        user_message: str,
        history: List[Message] = None,
        novel_context: Dict[str, Any] = None,
    ) -> ChatResponse:
        """
        处理用户消息

        Returns:
            ChatResponse 包含回复消息和可能的任务提案
        """
        if history is None:
            history = []

        # 1. 装配小说上下文（首次对话或缓存过期时）
        if novel_context is None or not novel_context.get("title"):
            novel_context = await self.assemble_context(project_id)

        # 2. 意图分类
        intent = await self.classify_intent(user_message, history)
        logger.info(f"意图: {intent.intent} (confidence={intent.confidence})")

        # 3. 构建消息列表（控制上下文预算）
        system_prompt = self._build_system_prompt(novel_context)

        messages = [{"role": "system", "content": system_prompt}]

        # P0: 预算感知的历史消息截断
        max_hist_tokens = self._budget_tokens("history")
        included = []
        used_tokens = 0
        for msg in reversed(history):
            role = "assistant" if msg.role == "agent" else msg.role
            content = msg.content
            tokens = self._estimate_tokens(content)
            if used_tokens + tokens > max_hist_tokens:
                # 旧消息已超预算，用摘要代替
                if not self._history_summaries or self._history_summaries[-1] != "(旧消息已省略)":
                    self._history_summaries.append("(旧消息已省略)")
                break
            included.insert(0, {"role": role, "content": content})
            used_tokens += tokens
        messages.extend(included)

        messages.append({"role": "user", "content": user_message})

        # 如果是需要确认的意图，添加提示
        if self.INTENT_DEFINITIONS[intent.intent]["permission"] == "confirm":
            messages.append({
                "role": "system",
                "content": (
                    f"用户意图是「{intent.intent}」。"
                    "如果认为应该执行，请在回复后附加一个任务提案 JSON（如果用户明确要求则提出，"
                    "如果只是模糊讨论则只需给出建议不要提案）。"
                ),
            })

        # 4. LLM 生成回复
        try:
            response_text = await self.llm_client.chat(
                messages=messages,
                temperature=0.8,
                max_tokens=2000,
            )
        except Exception as e:
            logger.error(f"对话生成失败: {e}")
            return ChatResponse(
                session_id="",
                message=Message(role="agent", content=f"抱歉，我暂时无法回复。错误：{e}"),
                novel_context=novel_context,
            )

        # 5. 提取任务提案
        task_proposals = self._extract_task_proposals(response_text)

        # 清理回复中的 JSON 块
        clean_response = self._clean_response(response_text)

        return ChatResponse(
            session_id="",
            message=Message(role="agent", content=clean_response),
            task_proposals=task_proposals,
            novel_context=novel_context,
        )

    # ── 意图翻译 ──

    async def translate_intent(self, fuzzy_message: str, project_id: str) -> Dict[str, Any]:
        """将模糊创作意图翻译为精确写作参数"""
        novel_context = await self.assemble_context(project_id)

        prompt = f"""你是故事创作意图翻译器。将用户的模糊表达翻译为精确的写作指令。

## 小说信息
- 书名：{novel_context.get('title', '未知')}
- 题材：{novel_context.get('genre', '未知')}

## 用户模糊表达
「{fuzzy_message}」

## 翻译要求
分析用户的真实意图，输出以下结构：
1. 核心诉求：用户真正想要什么
2. 写作模式：适合的叙事模式（爽文/虐文/悬疑/温情等）
3. 节奏建议：推荐的情绪节奏（Quest导向/Fire系/Constellation系）
4. 关键场景：建议出现的场景类型
5. 角色焦点：应该重点塑造的角色
6. 章末钩子：建议的钩子类型（悬念/选择/反转/情感）
7. 禁忌事项：应该避免的内容

返回 JSON 格式。"""

        try:
            response = await self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "你是创作意图翻译器，只返回JSON。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.5,
                max_tokens=800,
            )
            return self._parse_json(response)
        except Exception as e:
            logger.error(f"意图翻译失败: {e}")
            return {"error": str(e), "core_intent": fuzzy_message}

    # ── 任务执行 ──

    async def execute_task(
        self,
        project_id: str,
        task: TaskProposal,
    ) -> Dict[str, Any]:
        """执行已确认的任务"""
        logger.info(f"执行任务: {task.intent} - {task.title}")

        try:
            if task.intent == "request_generation":
                if self.orchestrator and "chapter_number" in task.params:
                    ctx = {
                        "project_id": project_id,
                        "chapter_number": task.params["chapter_number"],
                    }
                    results = await self.orchestrator.execute("chapter_generation", ctx)
                    return {
                        "status": "executed",
                        "result": results.get("aggregate", {}),
                        "timing": results.get("_timing", {}),
                    }
                return {"status": "error", "message": "缺少编排器或参数"}

            elif task.intent == "request_analysis":
                chapter_number = task.params.get("chapter_number")
                if not chapter_number:
                    return {"status": "error", "message": "缺少 chapter_number 参数"}

                # 读取章节内容
                chapter_content = await self._load_chapter_content(project_id, chapter_number)
                if not chapter_content:
                    return {"status": "error", "message": f"无法读取第{chapter_number}章内容"}

                # 使用编排器执行审查管道
                if self.orchestrator and "chapter_review" in self.orchestrator._pipelines:
                    ctx = {
                        "project_id": project_id,
                        "chapter_number": chapter_number,
                        "chapter_content": chapter_content,
                    }
                    results = await self.orchestrator.execute("chapter_review", ctx)
                    return {
                        "status": "executed",
                        "result": results.get("aggregate", {}),
                        "timing": results.get("_timing", {}),
                    }
                return {"status": "error", "message": "审查管道未注册"}

            elif task.intent == "modify_setting":
                setting_type = task.params.get("setting_type", "")
                new_value = task.params.get("new_value", "")
                if not setting_type:
                    return {"status": "error", "message": "缺少 setting_type 参数"}

                result = await self._modify_project_setting(project_id, setting_type, new_value, task.params)
                return result

            return {"status": "unknown", "message": f"未知任务类型: {task.intent}"}

        except Exception as e:
            logger.error(f"任务执行失败: {e}")
            return {"status": "error", "message": str(e)}

    async def _load_chapter_content(self, project_id: str, chapter_number: int) -> str:
        """从数据库/文件加载章节内容"""
        try:
            if self.db:
                from app.db.models import Chapter as ChapterModel
                from pathlib import Path
                with self.db.get_session() as session:
                    chapter = session.query(ChapterModel).filter_by(
                        project_id=project_id, chapter_number=chapter_number
                    ).first()
                    if chapter and chapter.file_path:
                        file_path = Path(chapter.file_path)
                        if file_path.exists():
                            return file_path.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning(f"加载章节内容失败: {e}")
        return ""

    async def _modify_project_setting(
        self, project_id: str, setting_type: str, new_value: str, params: dict
    ) -> Dict[str, Any]:
        """修改项目设定"""
        valid_settings = {
            "genre", "world_setting", "tone", "target_audience",
            "core_conflict", "logline", "title",
        }
        if setting_type not in valid_settings:
            return {"status": "error", "message": f"不支持的设定类型: {setting_type}，支持: {', '.join(valid_settings)}"}

        try:
            if self.db:
                from app.db.models import Project as ProjectModel
                with self.db.get_session() as session:
                    project = session.query(ProjectModel).filter_by(project_id=project_id).first()
                    if not project:
                        return {"status": "error", "message": f"项目不存在: {project_id}"}

                    config = project.config or {}
                    if setting_type == "title":
                        project.title = new_value
                    elif setting_type in ("genre", "world_setting", "tone", "target_audience", "core_conflict"):
                        config[setting_type] = new_value
                    elif setting_type == "logline":
                        project.description = new_value

                    project.config = config
                    session.commit()
                    logger.info(f"项目设定已更新: {setting_type} = {new_value[:50]}...")
                    return {
                        "status": "executed",
                        "message": f"已更新 {setting_type}",
                        "setting_type": setting_type,
                        "new_value": new_value[:200],
                    }

            return {"status": "error", "message": "数据库不可用"}
        except Exception as e:
            logger.error(f"修改设定失败: {e}")
            return {"status": "error", "message": str(e)}

    # ── 辅助方法 ──

    def _extract_task_proposals(self, text: str) -> List[TaskProposal]:
        """从回复中提取任务提案 JSON"""
        proposals = []
        # 匹配 ```json ... ``` 或裸 JSON 对象
        pattern = r'```(?:json)?\s*(\{[\s\S]*?"task_type"[\s\S]*?\})\s*```'
        matches = re.findall(pattern, text)

        for match in matches:
            try:
                data = json.loads(match)
                proposal = TaskProposal(
                    intent=data.get("task_type", "request_generation"),
                    title=data.get("title", "任务提案"),
                    description=data.get("description", ""),
                    params=data.get("params", {}),
                )
                proposals.append(proposal)
            except json.JSONDecodeError:
                pass

        return proposals

    def _clean_response(self, text: str) -> str:
        """清理回复中的 JSON 块和指令"""
        # 移除 JSON 代码块
        text = re.sub(r'```json\s*\{[\s\S]*?\}\s*```', '', text)
        text = re.sub(r'```\s*\{[\s\S]*?"task_type"[\s\S]*?\}\s*```', '', text)
        return text.strip()

    def _parse_json(self, text: str) -> dict:
        """从文本中提取 JSON"""
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 尝试提取 JSON 块
        match = re.search(r'\{[\s\S]*\}', text)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass
        return {}

    def get_permission(self, intent: str) -> str:
        """获取意图对应的权限"""
        return self.INTENT_DEFINITIONS.get(intent, {}).get("permission", "confirm")
