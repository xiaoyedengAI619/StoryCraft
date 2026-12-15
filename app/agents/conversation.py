"""
对话 Agent（ConversationAgent）
多轮创作讨论 + 意图翻译 + 任务委派

Phase 4 核心：用户可以通过自然语言讨论创作思路，
Agent 理解模糊意图→翻译为精确写作指令→指挥 WritingAgent 执行
"""

import json
import re
from datetime import datetime
from typing import Dict, Any, Optional, List, AsyncIterator
from loguru import logger

from app.pydantic_models.conversation_models import (
    Message, ChatResponse, TaskProposal, IntentClassification,
)
from app.core.read_budget import prompt_budget_tokens
from app.core.plan_view import trace_view
from app.core.turn_control import build_stop_notice, clear_stop, is_stop_requested


class ConversationAgent:
    """多轮对话 Agent（含 P0 上下文预算管理 5%/50%/30%/15%）"""

    # P0: 上下文预算配置
    # **这是"每轮装配预算"，不是模型窗口**：实测 deepseek-flash 窗口 1M token，
    # 但把窗口塞满会显著增加单次调用成本，所以单独设一个装配预算（默认 64K，
    # 可用 LLM_PROMPT_BUDGET_TOKENS 调整）。窗口/读取预算/装配预算三者见
    # app/core/read_budget.py。
    CONTEXT_WINDOW = prompt_budget_tokens()
    BUDGET = {"system": 0.05, "project": 0.50, "history": 0.30, "response": 0.15}

    # 角色上下文策略：名单全列（便宜），详情只给最相关的若干个。
    # 原实现是"取 15 个再砍到 60% ≈ 9 个，描述截 40 字"，导致讨论配角时模型只能编。
    CHARACTER_ROSTER_LIMIT = 60     # 名单最多列这么多
    CHARACTER_DETAIL_LIMIT = 12     # 详细描述最多这么多
    CHARACTER_DETAIL_CHARS = 160    # 单人描述上限（原 40 字几乎没有信息量）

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

## 大纲概要
{outline_context}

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
        context_agent=None,
    ):
        self.llm_client = llm_client
        self.db = db_manager
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.project_manager = project_manager
        self.context_agent = context_agent
        self._history_summaries: List[str] = []
        # LangGraph 图引用（启动时注入）
        self._graph = None
        logger.info("ConversationAgent 初始化完成 (context_window: {}K)".format(self.CONTEXT_WINDOW // 1024))

    def set_graph(self, graph) -> None:
        """注入 LangGraph 编译图"""
        self._graph = graph
        logger.info("[ConversationAgent] LangGraph 图已注入")

    # ── P0: 上下文预算管理 ──

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """估算 token 数（中英文混合折中 2 char/token）"""
        return max(1, len(text) // 2)

    def _budget_tokens(self, key: str) -> int:
        return int(self.CONTEXT_WINDOW * self.BUDGET[key])

    def _apply_budget(self, text: str, budget_key: str, token_limit: int | None = None) -> str:
        """将文本截断到预算内。

        以前只保留**尾部**（`text[-(limit*2):]`）：一旦触发，书名/题材/世界观这些
        放在开头的关键信息会被整段丢掉；而且没有说明"被省略了"，模型会以为信息本来就缺。
        现在改为头尾都留、中段显式标注省略（对齐"先摘要后截断 + 显式声明"的做法）。
        """
        limit = self._budget_tokens(budget_key) if token_limit is None else token_limit
        if self._estimate_tokens(text) <= limit:
            return text

        char_limit = limit * 2
        marker = "\n…【系统省略中段；原文完整，需要时可查询具体字段】\n"
        keep_chars = max(0, char_limit - len(marker))
        head_len = int(keep_chars * 0.6)
        tail_len = keep_chars - head_len
        omitted = max(0, len(text) - keep_chars)
        marker = f"\n…【系统省略中段 {omitted} 字；原文完整，需要时可查询具体字段】\n"
        # 数字位数会改变标记长度，再收紧一次，确保最终结果确实不超预算。
        overflow = max(0, head_len + tail_len + len(marker) - char_limit)
        tail_len = max(0, tail_len - overflow)
        tail = text[-tail_len:] if tail_len else ""
        return f"{text[:head_len]}{marker}{tail}"

    # ── 角色上下文选择 ──

    def _select_character_context(self, chars: list, focus: str = "") -> "tuple[list[str], list[str]]":
        """把角色拆成"全部名单 + 最相关者的详情"。

        Args:
            chars: assemble_context 取回的角色列表
            focus: 本轮用户消息（用于判断谁跟当前话题相关）

        Returns:
            (详细描述行列表, 全部角色名列表)
        """
        if not chars:
            return [], []

        roster: list[str] = []
        for c in chars:
            name = str(c.get("name") or "").strip()
            if name:
                roster.append(name)

        mentioned = [c for c in chars if focus and str(c.get("name") or "") in focus]
        rest = [c for c in chars if c not in mentioned]
        selected = (mentioned + rest)[:self.CHARACTER_DETAIL_LIMIT]

        lines: list[str] = []
        for c in selected:
            name = str(c.get("name") or "?").strip()
            role = str(c.get("role") or "").strip()
            desc = str(c.get("description") or "").strip()[:self.CHARACTER_DETAIL_CHARS]
            tag = "（当前话题涉及）" if focus and name and name in focus else ""
            lines.append(f"- {name}（{role or '未标注身份'}）{tag}：{desc or '暂无描述'}")
        return lines, roster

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
            intent = str(data.get("intent", "discuss")).strip() or "discuss"
            corrected = self._correct_read_only_intent(user_message, intent)
            if corrected != intent:
                logger.warning(
                    f"[ConversationAgent] 意图 {intent} 与写作关键词冲突，纠正为 {corrected}: "
                    f"{user_message[:40]}"
                )
                intent = corrected
            return IntentClassification(
                intent=intent,
                confidence=data.get("confidence", 0.5),
                reasoning=data.get("reasoning", ""),
            )
        except Exception as e:
            logger.warning(f"意图分类失败，默认 discuss: {e}")
            return IntentClassification(intent="discuss", confidence=0.3, reasoning="分类失败，默认讨论")

    @staticmethod
    def _correct_read_only_intent(user_message: str, intent: str) -> str:
        """把"明确的写作指令"被判成只读意图的情况纠正回来。

        为什么必须在这里（分类源头）纠正：这个结果既给前端展示、又作为 `state.intent`
        传进图里（图里优先级 0 直接采用）。在图里改会让"展示的意图 ≠ 执行的意图"，
        所以只能在源头纠正一次。

        线上实测：用户说"重写这一章"，LLM 分类器判成 request_analysis → 计划里没有任何写操作
        → 只查了项目状态却汇报"任务已完成 ✅"，用户反复"没看到修改"（2026-09 用户反馈）。
        只做单向纠正（只读 → 写作），不会把审查/查询这类真实意图改坏。
        """
        from app.core.plan_execute import _STRONG_INTENT_KEYWORDS

        read_only = {"query", "discuss", "request_analysis"}
        if intent not in read_only:
            return intent
        message = (user_message or "").lower()
        for target in ("request_generation", "modify_setting"):
            if any(kw in message for kw in _STRONG_INTENT_KEYWORDS.get(target, ())):
                return target
        return intent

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
                            cfg = project.config if isinstance(project.config, dict) else {}
                            g = cfg.get('genre', '')
                            context["genre"] = str(g.value) if hasattr(g, 'value') else str(g) if g else ''
                            context["world_setting"] = cfg.get('world_setting', '') or ''

            # 角色列表
            if self.entity_manager:
                try:
                    characters = await self.entity_manager.list_entities(
                        project_id=project_id, entity_type="character"
                    )
                    # 全量取回（以前只取 15 个），再在组装提示词时决定"谁详细、谁只列名字"。
                    # 角色名单很便宜（一个名字几个字），丢掉名单才是真损失：
                    # 讨论配角时模型不知道这个人存在，只能编。
                    context["characters"] = [
                        {
                            "name": c.get("name", ""),
                            "role": (c.get("attributes") or {}).get("role", c.get("role", "")),
                            "description": (c.get("description", "") or ""),
                            "entity_id": c.get("entity_id", ""),
                        }
                        for c in (characters or [])[:self.CHARACTER_ROSTER_LIMIT]
                    ]
                except Exception as e:
                    logger.warning(f"对话Agent加载角色列表失败（非致命）: {e}")

            # 大纲数据
            if self.db:
                from app.db.models import Outline as OutlineModel
                try:
                    with self.db.get_session() as session:
                        outline = (
                            session.query(OutlineModel)
                            .filter_by(project_id=project_id)
                            .order_by(OutlineModel.created_at.desc())
                            .first()
                        )
                        if outline:
                            parts = []
                            if outline.title:
                                parts.append(f"主题: {outline.title}")
                            if outline.theme:
                                parts.append(f"核心立意: {outline.theme}")
                            if outline.core_conflict:
                                parts.append(f"核心冲突: {outline.core_conflict}")
                            if outline.sections:
                                sections = outline.sections
                                if isinstance(sections, list):
                                    for i, s in enumerate(sections[:10]):
                                        if isinstance(s, dict):
                                            desc = s.get("description", s.get("title", ""))
                                            if desc:
                                                parts.append(f"第{i+1}部分: {desc[:80]}")
                            context["outline_summary"] = "\n".join(parts)
                except Exception as e:
                    logger.warning(f"对话Agent加载大纲失败（非致命）: {e}")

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

            # 世界设定（结构化）
            if self.db:
                from app.db.models import WorldSetting as WSModel
                try:
                    with self.db.get_session() as session:
                        ws = session.query(WSModel).filter_by(project_id=project_id).first()
                        if ws:
                            ws_parts = []
                            if ws.world_name:
                                ws_parts.append(f"世界名: {ws.world_name}")
                            rules = ws.hard_rules or []
                            if rules:
                                ws_parts.append(f"硬规则: {'; '.join(str(r) for r in rules[:5])}")
                            factions = ws.factions or []
                            if factions:
                                names = [f.get("name", "") for f in factions if isinstance(f, dict)]
                                ws_parts.append(f"势力: {', '.join(names[:5])}")
                            if ws_parts:
                                context["world_setting"] = "\n".join(ws_parts)
                except Exception as e:
                    logger.warning(f"对话Agent加载世界设定失败（非致命）: {e}")

            # 分卷信息
            if self.db:
                from app.db.models import Volume as VolModel
                try:
                    with self.db.get_session() as session:
                        vols = session.query(VolModel).filter_by(project_id=project_id).order_by(VolModel.volume_number).all()
                        if vols:
                            context["volumes"] = [
                                {
                                    "number": v.volume_number,
                                    "title": v.title or "",
                                    "range": f"第{v.chapter_start}-{v.chapter_end}章",
                                }
                                for v in vols[:8]
                            ]
                except Exception as e:
                    logger.warning(f"对话Agent加载分卷失败（非致命）: {e}")

            # 非角色实体（地点/物品/势力）
            if self.entity_manager:
                try:
                    for etype in ("location", "item", "faction"):
                        entities = await self.entity_manager.list_entities(
                            project_id=project_id, entity_type=etype
                        )
                        if entities:
                            context.setdefault("other_entities", []).extend([
                                {"name": e.get("name", ""), "type": etype, "description": (e.get("description", "") or "")[:60]}
                                for e in entities[:5]
                            ])
                except Exception as e:
                    logger.warning(f"对话Agent加载非角色实体失败（非致命）: {e}")
        except Exception as e:
            logger.warning(f"部分上下文装配失败: {e}")

        from app.services.writing_context import load_project_constraints
        context["project_constraints"] = load_project_constraints(self.db, project_id)
        return context

    def _build_system_prompt(self, novel_context: Dict[str, Any], focus: str = "") -> str:
        """构建包含小说状态的 system prompt（受 50% 预算约束）

        Args:
            novel_context: 组装好的项目上下文
            focus: 本轮用户消息，用于挑出"当前话题涉及的角色"给详情
        """
        project_budget = self._budget_tokens("project")

        # 项目摘要
        project_context = f"- 书名：{novel_context.get('title', '未知')}\n"
        project_context += f"- 题材：{novel_context.get('genre', '未知')}\n"
        ws = novel_context.get("world_setting") or "未设定"
        project_context += f"- 世界观：{str(ws)[:600]}"

        # 角色：**全部列名字**（便宜且避免"不知道这个人存在"），
        # 详细描述只给最相关的若干个（当前话题提到的人 + 主角前排）
        chars = novel_context.get("characters", [])
        detail_lines, roster_names = self._select_character_context(chars, focus)
        char_block = ""
        if roster_names:
            char_block += "全部角色名单：" + "、".join(roster_names) + "\n"
        char_block += "\n".join(detail_lines) if detail_lines else "（暂无角色详情）"
        character_context = char_block or "暂无角色"

        # 大纲摘要
        outline_summary = novel_context.get("outline_summary", "")
        outline_context = outline_summary if outline_summary else "暂无大纲"

        # 章节摘要（最近 5 章）
        chapters = novel_context.get("recent_chapters", [])
        ch_lines = []
        for ch in chapters[-5:]:
            ch_lines.append(f"第{ch['number']}章「{ch['title']}」({ch['word_count']}字)")
        chapter_context = "\n".join(ch_lines) if ch_lines else "暂无章节"

        # 补充分卷和其他实体到项目信息
        volumes = novel_context.get("volumes", [])
        if volumes:
            vol_lines = [f"  {v['title']}（{v['range']}）" for v in volumes[:5]]
            project_context += "\n- 分卷:\n" + "\n".join(vol_lines)

        other_entities = novel_context.get("other_entities", [])
        if other_entities:
            ent_lines = [f"  - {e['name']}（{e['type']}）：{(e['description'] or '')[:30]}" for e in other_entities[:8]]
            chapter_context += "\n其他实体:\n" + "\n".join(ent_lines)

        full = self.SYSTEM_PROMPT.format(
            project_context=project_context,
            outline_context=outline_context,
            character_context=character_context,
            chapter_context=chapter_context,
        )
        constraints = novel_context.get("project_constraints", "")
        if not constraints:
            return self._apply_budget(full, "project")
        from app.core.text_budget import fit_text
        total_chars = self._budget_tokens("project") * 2
        # 约束独享项目预算的 60%，剩余额度用于普通上下文；短约束的空余额度可复用。
        reserved = int(total_chars * 0.6)
        constraint_text = fit_text(constraints, reserved, "总纲/世界设定约束")
        ordinary_tokens = max(0, (total_chars - len(constraint_text) - 2) // 2)
        return self._apply_budget(full, "project", ordinary_tokens) + "\n\n" + constraint_text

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
        if self.db or novel_context is None or not novel_context.get("title"):
            novel_context = await self.assemble_context(project_id)

        # 2. 意图分类
        intent = await self.classify_intent(user_message, history)
        logger.info(f"意图: {intent.intent} (confidence={intent.confidence})")

        # 3. 构建消息列表（控制上下文预算）
        system_prompt = self._build_system_prompt(novel_context, focus=user_message)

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

    # ── LangGraph 驱动的对话（Phase B 新入口）──

    # 确认关键词
    CONFIRM_KEYWORDS = {"确认", "可以", "同意", "执行", "好的", "没问题", "继续", "是的", "ok", "yes", "确认执行", "帮我执行", "开始吧", "开始"}

    REJECT_KEYWORDS = {"拒绝", "取消", "不要", "算了", "放弃", "不行", "no", "取消执行"}

    DECISION_CONFIRM = "confirm"
    DECISION_REJECT = "reject"
    DECISION_AMBIGUOUS = "ambiguous"

    # 模糊句式只认"很短的肯定/否定"，其余一律问清楚（前端本来就有确认/取消按钮）
    DECISION_SHORT_LIMIT = 6
    # 否定词 + 拒绝词（如"不要取消""别放弃"）其实是想保留，不能当成拒绝
    DECISION_NEGATED_REJECT = re.compile(r"(不要|别|不用|无需|不必)\s*(取消|拒绝|放弃|算了|不行)")

    def classify_decision(self, message: str) -> str:
        """把用户对"待确认计划"的回复判成 confirm / reject / ambiguous。

        原实现的两个方向都不安全：
          - 确认要求**完全相等** → "好的，执行吧"不算确认，计划悬着；
          - 拒绝用**子串包含** → "不要取消，继续"被判成拒绝，**真的把计划取消了**。
        现在按优先级判定，拿不准就返回 ambiguous（交给图继续询问），
        绝不擅自在"没听懂"的情况下执行或取消：
          1. 完全等于确认/拒绝词
          2. 否定词 + 拒绝词 → ambiguous（想保留但表达含糊）
          3. 短句（≤6 字）以确认/拒绝词开头
          4. 其余 → ambiguous
        """
        raw_text = (message or "").strip().lower()
        if "?" in raw_text or "？" in raw_text:
            return self.DECISION_AMBIGUOUS
        text = raw_text.strip("。！!，, ")
        if not text:
            return self.DECISION_AMBIGUOUS

        if text in self.CONFIRM_KEYWORDS:
            return self.DECISION_CONFIRM
        if text in self.REJECT_KEYWORDS:
            return self.DECISION_REJECT

        if self.DECISION_NEGATED_REJECT.search(text):
            return self.DECISION_AMBIGUOUS

        # 明确的“不要执行/别开始”属于拒绝；带额外语义的否定句仍保持 ambiguous。
        if re.fullmatch(r"(?:不要|别|不用|无需|不必)(?:执行|开始|继续|确认)", text):
            return self.DECISION_REJECT

        if re.search(r"(别|不要|不用|无需|不必).{0,4}(执行|开始|继续|确认)", text):
            return self.DECISION_AMBIGUOUS
        if any(word in text for word in ("等等", "等一下", "稍等", "先等等", "稍后", "再说")):
            return self.DECISION_AMBIGUOUS

        if len(text) <= self.DECISION_SHORT_LIMIT:
            if re.fullmatch(r"(?:(?:好的|可以|同意|没问题)[，, ]*)?(?:请)?(?:确认|执行|开始|继续)(?:吧|了|即可)?", text):
                return self.DECISION_CONFIRM
            if re.fullmatch(r"(?:不要|别|不用|无需|不必)(?:执行|开始|继续|确认)?", text):
                return self.DECISION_REJECT

        return self.DECISION_AMBIGUOUS

    async def chat_via_graph(
        self,
        project_id: str,
        user_message: str,
        history: List[Message] = None,
        novel_context: Dict[str, Any] = None,
        pending_proposals: List = None,
        session_id: str = "",
        intent: str = "",
        current_chapter: int | None = None,
    ) -> ChatResponse:
        """
        使用 LangGraph Plan-and-Execute 处理用户消息。

        优先检查是否有 pending interrupt 等待确认：
        - 用户说"确认/可以" → resume_with_approval(True)
        - 用户说"取消/拒绝" → resume_with_approval(False)
        - 否则 → 启动新的图执行

        pending_proposals: 会话中保存的 task_proposals，用于 checkpoint 丢失时的后备恢复。
        intent: 调用方已经分类好的意图（可复用，避免同一句话被两套逻辑各判一次）。
        """
        if self._graph is None:
            logger.warning("[ConversationAgent] 图未注入，回退到手动模式")
            return await self.chat(project_id, user_message, history, novel_context)

        # 装配上下文
        if self.db or novel_context is None or not novel_context.get("title"):
            novel_context = await self.assemble_context(project_id)

        config = {"configurable": {"thread_id": session_id or project_id}}
        msg_lower = user_message.strip().lower().strip("。！!，, ")

        # ── 检查是否有 pending interrupt（优先 checkpoint，后备 pending_proposals）──
        has_interrupt = False
        try:
            state = await self._graph.aget_state(config)
            if hasattr(state, 'tasks') and state.tasks:
                for task in state.tasks:
                    if hasattr(task, 'interrupts') and task.interrupts:
                        has_interrupt = True
                        break

            if has_interrupt:
                decision = self.classify_decision(user_message)
                if decision != self.DECISION_AMBIGUOUS:
                    approved = decision == self.DECISION_CONFIRM
                    logger.info(f"[ConversationAgent] 恢复用户决策: approved={approved}（{decision}）")
                    response = await self.resume_with_approval(
                        project_id=project_id,
                        approved=approved,
                        novel_context=novel_context,
                        session_id=session_id,
                    )
                    for proposal in pending_proposals or []:
                        if proposal.status == "pending":
                            # 与路由层一致：缺字段时按 failed 处理，避免 KeyError 打断整轮对话
                            proposal.status = response.message.metadata.get("execution_status", "failed")
                    return response
                pending_plan = state.values.get("plan", [])
                if pending_plan:
                    plan_lines = "\n".join(f"{i+1}. {s.get('description', '')}" for i, s in enumerate(pending_plan))
                    return ChatResponse(
                        session_id="",
                        message=Message(
                            role="agent",
                            content=f"你有一个待确认的执行计划：\n{plan_lines}\n\n请回复「确认」执行，或「取消」放弃。",
                        ),
                        task_proposals=[
                            TaskProposal(
                                intent=state.values.get("intent", ""),
                                title=f"执行 {len(pending_plan)} 步计划",
                                description="\n".join(s.get("description", "") for s in pending_plan),
                                params={"plan": pending_plan, "project_id": project_id},
                            )
                        ],
                        novel_context=novel_context,
                    )
        except Exception as e:
            logger.debug(f"[ConversationAgent] 检查 interrupt 状态失败（非致命）: {e}")

        # ── 后备：checkpoint 丢失时从会话 task_proposals 恢复 ──
        if not has_interrupt:
            pending = pending_proposals or []
            active = [p for p in pending if getattr(p, 'status', '') == 'pending']
            logger.info(f"[ConversationAgent] 后备检查: has_interrupt=False, pending={len(pending)}, active={len(active)}, msg='{msg_lower}'")
            if active:
                first_plan = active[0].params.get("plan", []) if hasattr(active[0], 'params') else (
                    active[0].params.get("plan", []) if isinstance(active[0], dict) else []
                )
                decision = self.classify_decision(user_message)
                if decision == self.DECISION_CONFIRM:
                    logger.info(f"[ConversationAgent] 从会话恢复 {len(active)} 个待确认提案（checkpoint 丢失）")
                    return await self._execute_proposal_plan(project_id, active[0], novel_context)
                if decision == self.DECISION_REJECT:
                    for p in active:
                        if hasattr(p, 'status'):
                            p.status = "cancelled"
                    return ChatResponse(
                        session_id="",
                        message=Message(role="agent", content="已取消执行。"),
                        novel_context=novel_context,
                    )
                if first_plan:
                    plan_lines = "\n".join(
                        f"{i+1}. {s.get('description', '')}" for i, s in enumerate(first_plan)
                    )
                    return ChatResponse(
                        session_id="",
                        message=Message(
                            role="agent",
                            content=f"你有一个待确认的执行计划：\n{plan_lines}\n\n请回复「确认」执行，或「取消」放弃。",
                        ),
                        task_proposals=active,
                        novel_context=novel_context,
                    )

        # ── 正常图执行（新消息）──
        logger.info(f"[ConversationAgent] 执行正常图流程，无 pending interrupt/proposals")

        # 意图只分类一次：调用方给的就复用，没给就这里判一次，
        # 并作为 state 传进图里（图内 classify_intent_node 会直接采用）。
        # 以前前端显示的意图和图里真正执行的意图可以是两个答案，用户看到 A、执行的是 B。
        resolved_intent = intent
        if not resolved_intent and user_message.strip():
            try:
                resolved_intent = (await self.classify_intent(user_message, history)).intent
            except Exception as e:
                logger.warning(f"[ConversationAgent] 意图预分类失败，交给图内分类: {e}")

        # 解析用户消息里的 @ 引用（@第3章 / @角色名）：结果进上下文，
        # 规划器与回复都以它为准，不再靠猜目标（线上工单里猜中过空的第 11 章）。
        # 与流式路径共用 attach_to_context，避免只有一条路生效。
        from app.core.user_references import attach_to_context

        novel_context = await attach_to_context(novel_context, user_message, project_id)

        graph_input = {
            "project_id": project_id,
            "user_message": user_message,
            "messages": [],
            "novel_context": novel_context,
            # 节点内要能读到"用户点了停止"的进程内信号（POST /stop 写的是进程内标记，
            # 正在跑的图不会自动刷新 state）
            "session_id": session_id or project_id,
            # 用户当前在看的章节（供规划器消歧："改正文"没指明章节时按这一章理解，
            # 避免它按"下一章"猜到一个空的占位章）
            "current_chapter": current_chapter,
        }
        if resolved_intent:
            graph_input["intent"] = resolved_intent

        if history:
            def _history_role(item) -> str:
                if isinstance(item, (tuple, list)) and item:
                    return str(item[0])
                return str(getattr(item, "role", ""))

            # 摘要位于历史头部，不能在截取最近消息时先丢掉。
            summary_history = [msg for msg in history if _history_role(msg) == "system"]
            regular_history = [msg for msg in history if _history_role(msg) != "system"]
            for msg in summary_history + regular_history[-10:]:
                if isinstance(msg, (tuple, list)) and len(msg) >= 2:
                    role, content = str(msg[0]), str(msg[1])
                else:
                    role, content = msg.role, msg.content
                role = "assistant" if role == "agent" else role
                graph_input["messages"].append((role, content))

        try:
            result = await self._graph.ainvoke(graph_input, config)
        except Exception as e:
            # LangGraph interrupt() 抛出的异常由内部捕获，此处仅处理其他异常
            from langgraph.errors import GraphInterrupt as _GI
            if isinstance(e, _GI):
                logger.info(f"[ConversationAgent] 图在 request_approval 节点暂停，等待用户确认")
                return await self._build_approval_response(e, result={}, project_id=project_id, novel_context=novel_context, config=config)
            logger.error(f"[ConversationAgent] 图执行异常: {e}")
            return ChatResponse(
                session_id="",
                message=Message(role="agent", content=f"处理失败：{e}"),
                novel_context=novel_context,
            )

        # 检查是否被 interrupt 暂停（Human-in-the-Loop，兼容旧版 LangGraph）
        if "__interrupt__" in result:
            return await self._build_approval_response(None, result, project_id=project_id, novel_context=novel_context, config=config)

        # 检查旧版 needs_user_approval（兼容无 interrupt 的图）
        if result.get("needs_user_approval") and not result.get("user_approved"):
            plan = result.get("plan", [])
            intent = result.get("intent", "")
            return ChatResponse(
                session_id="",
                message=Message(
                    role="agent",
                    content=f"我规划了 {len(plan)} 个步骤来完成你的请求，需要确认后执行：\n"
                    + "\n".join(f"{i+1}. {s.get('description', '')}" for i, s in enumerate(plan)),
                ),
                task_proposals=[
                    TaskProposal(
                        intent=intent,
                        title=f"执行 {len(plan)} 步计划",
                        description="\n".join(s.get("description", "") for s in plan),
                        params={"plan": plan},
                    )
                ],
                novel_context=novel_context,
            )

        final_response = result.get("final_response", "操作完成。")

        return ChatResponse(
            session_id="",
            message=Message(role="agent", content=final_response),
            novel_context=novel_context,
        )

    # ── 确认后恢复图执行 ──

    async def _build_approval_response(
        self,
        interrupt_exception=None,
        result: dict = None,
        project_id: str = "",
        novel_context: dict = None,
        config: dict = None,
    ) -> ChatResponse:
        """从 GraphInterrupt 异常或图状态中构建确认响应"""
        plan = []
        message = "需要确认以下操作"
        intent = ""

        # 从 GraphInterrupt 异常提取中断数据
        if interrupt_exception is not None:
            try:
                interrupt_data = interrupt_exception.args[0] if interrupt_exception.args else {}
                if isinstance(interrupt_data, dict):
                    plan = interrupt_data.get("plan", [])
                    message = interrupt_data.get("message", message)
                elif hasattr(interrupt_data, 'value'):
                    # LangGraph Interrupt 对象
                    value = interrupt_data.value
                    if isinstance(value, dict):
                        plan = value.get("plan", [])
                        message = value.get("message", message)
            except Exception:
                pass

        # 从结果中的 __interrupt__ 提取（兼容旧版 LangGraph）
        if result:
            interrupt_list = result.get("__interrupt__", [])
            if isinstance(interrupt_list, (list, tuple)) and interrupt_list:
                for item in interrupt_list:
                    if isinstance(item, dict):
                        plan = item.get("plan", plan or result.get("plan", []))
                        message = item.get("message", message)
                    elif hasattr(item, 'value'):
                        value = item.value
                        if isinstance(value, dict):
                            plan = value.get("plan", plan or [])
                            message = value.get("message", message)
            intent = result.get("intent", "")
            # ainvoke() 返回的 state dict 包含 make_plan_node 设置的 plan
            if not plan:
                plan = result.get("plan", [])

        # 终极兜底：从 graph checkpoint state 获取 plan
        if not plan and config and self._graph:
            try:
                state = await self._graph.aget_state(config)
                plan = state.values.get("plan", [])
                if not plan:
                    for task in (state.tasks or []):
                        if hasattr(task, 'interrupts') and task.interrupts:
                            for intr in task.interrupts:
                                v = getattr(intr, 'value', None)
                                if isinstance(v, dict):
                                    plan = v.get("plan", plan or [])
                                    message = v.get("message", message)
                                    break
                if not intent:
                    intent = state.values.get("intent", "")
            except Exception as e:
                logger.debug(f"[ConversationAgent] 从 state 获取 plan 失败: {e}")

        # 构建计划摘要
        plan_lines = []
        for i, s in enumerate(plan):
            desc = s.get('description', s.get('tool', ''))
            plan_lines.append(f"{i+1}. {desc}")

        return ChatResponse(
            session_id="",
            message=Message(
                role="agent",
                content=f"{message}：\n" + "\n".join(plan_lines) if plan_lines else message,
            ),
            task_proposals=[
                TaskProposal(
                    intent=intent,
                    title=f"执行 {len(plan)} 步计划",
                    description="\n".join(s.get("description", "") for s in plan),
                    params={"plan": plan, "project_id": project_id},
                )
            ] if plan else [],
            novel_context=novel_context,
        )

    async def _has_pending_interrupt(self, config: dict) -> tuple[bool, str]:
        """当前会话是否存在挂起的 interrupt（+ checkpoint 是否存在）。

        resume 之前必须问一句，否则会从入口重跑整图 —— 对写操作来说等于"未确认即执行"。
        """
        try:
            snapshot = await self._graph.aget_state(config)
        except Exception as e:
            return False, f"无法读取会话状态（{e}）"
        tasks = getattr(snapshot, "tasks", None) or []
        for task in tasks:
            if getattr(task, "interrupts", ()):
                return True, ""
        return False, "会话状态里没有待确认的计划"

    async def resume_with_approval(
        self,
        project_id: str,
        approved: bool = True,
        novel_context: Dict[str, Any] = None,
        session_id: str = "",
    ) -> ChatResponse:
        """用户确认/拒绝后恢复 LangGraph 图执行。

        使用 Command(resume=...) 从 interrupt() 暂停点继续。
        """
        if self._graph is None:
            return ChatResponse(
                session_id="",
                message=Message(role="agent", content="系统未就绪。"),
            )

        from langgraph.types import Command

        config = {"configurable": {"thread_id": session_id or project_id}}
        resume_value = {"approved": approved}

        # 前置校验：没有挂起的 interrupt 时绝不能"恢复"。
        # LangGraph 会把 Command(resume=...) 当成新输入从入口重跑整图（含 reset_turn → 重新规划 → 再次执行写工具），
        # 这正是"用户没确认就执行 / 重复执行"的来源。
        pending, reason = await self._has_pending_interrupt(config)
        if not pending:
            logger.warning(f"[ConversationAgent] 无挂起中断，拒绝 resume: {reason}")
            return ChatResponse(
                session_id="",
                message=Message(
                    role="agent",
                    content=f"当前没有待确认的计划，未执行任何操作（{reason}）。请直接说明你想做什么。",
                    metadata={"execution_status": "failed"},
                ),
                novel_context=novel_context,
            )

        try:
            result = await self._graph.ainvoke(
                Command(resume=resume_value),
                config,
            )
        except Exception as e:
            logger.error(f"[ConversationAgent] 恢复执行失败: {e}")
            return ChatResponse(
                session_id="",
                message=Message(role="agent", content=f"执行失败：{e}", metadata={"execution_status": "failed"}),
                novel_context=novel_context,
            )

        execution_status = "executed" if approved else "cancelled"
        if any(step.get("status") == "error" for step in result.get("plan", [])):
            execution_status = "failed"
        return ChatResponse(
            session_id="",
            message=Message(
                role="agent",
                content=result.get("final_response", "执行完成。"),
                metadata={"execution_status": execution_status},
            ),
            novel_context=novel_context,
        )

    async def resume_with_approval_stream(
        self,
        project_id: str,
        approved: bool = True,
        session_id: str = "",
    ) -> AsyncIterator[Dict[str, Any]]:
        """SSE 流式恢复图执行，逐步 yield step_start / step_done / result 事件。

        调用方包裹在 StreamingResponse 里发送给前端。
        """
        if self._graph is None:
            yield {"type": "error", "data": {"message": "系统未就绪。"}}
            return

        from langgraph.types import Command

        config = {"configurable": {"thread_id": session_id or project_id}}
        resume_value = {"approved": approved}

        # 与 resume_with_approval 同样必须先确认存在挂起中断，否则会从头重跑整图
        pending, reason = await self._has_pending_interrupt(config)
        if not pending:
            logger.warning(f"[ConversationAgent] 无挂起中断，拒绝流式 resume: {reason}")
            yield {
                "type": "error",
                "data": {"message": f"当前没有待确认的计划，未执行任何操作（{reason}）"},
            }
            return

        final_response = ""
        execution_status = "executed" if approved else "cancelled"
        try:
            async for event in self._graph.astream(
                Command(resume=resume_value),
                config,
                stream_mode="updates",
            ):
                node_name = list(event.keys())[0] if event else ""
                node_data = event.get(node_name, {})

                if node_name == "execute_step":
                    current = node_data.get("current_step", 0)
                    plan = node_data.get("plan", [])
                    if any(step.get("status") == "error" for step in plan):
                        execution_status = "failed"
                    if current > 0 and plan:
                        step = plan[current - 1]
                        yield {
                            "type": "step_done",
                            "data": {
                                "step": step.get("step"),
                                "tool": step.get("tool"),
                                "description": step.get("description"),
                                "status": step.get("status"),
                                "result": str(step.get("result", ""))[:300],
                                # 工具调用入参与结果：前端据此展开"传了什么、返回了什么"
                                "tool_trace": trace_view(step.get("tool_trace")),
                            },
                        }
                    if current < len(plan):
                        next_step = plan[current]
                        yield {
                            "type": "step_start",
                            "data": {
                                "step": next_step.get("step"),
                                "tool": next_step.get("tool"),
                                "description": next_step.get("description"),
                            },
                        }

                # 用户点"停止"：确认计划后的执行同样是长任务，必须在节点边界收尾。
                # （以前只处理了聊天流，这条路走下来照样把后续写操作跑完。）
                if is_stop_requested(session_id):
                    stop_notice = build_stop_notice(node_data.get("plan") or [])
                    clear_stop(session_id)
                    execution_status = "stopped"
                    final_response = stop_notice
                    yield {"type": "stopped", "data": {"message": stop_notice}}
                    break

                elif node_name in ("aggregate_response", "chat_reply"):
                    final_response = node_data.get("final_response", "")

        except Exception as e:
            logger.error(f"[ConversationAgent] 流式恢复失败: {e}")
            yield {"type": "error", "data": {"message": f"执行失败：{e}"}}
            return

        if not final_response:
            # 以前这里一律回"执行完成。"，导致用户点"取消"或中途失败时也收到"执行完成"
            if execution_status == "failed":
                final_response = "执行过程中出现失败，请查看上面的步骤结果后再决定是否重试。"
            elif execution_status == "cancelled":
                final_response = "已取消，未执行任何步骤。"
            elif execution_status == "stopped":
                final_response = "已按你的要求停止，后续步骤没有执行。"
            else:
                final_response = "执行完成。"
        yield {
            "type": "result",
            "data": {"content": final_response, "execution_status": execution_status},
        }

    async def _execute_proposal_plan(
        self,
        project_id: str,
        proposal,  # TaskProposal
        novel_context: Dict[str, Any] = None,
    ) -> ChatResponse:
        """直接执行 task_proposal 中的 plan（checkpoint 丢失时的后备路径）。

        不依赖 LangGraph checkpoint，直接用 ReActExecutor 逐步骤执行。
        """
        from app.core.react_executor import get_react_executor

        executor = get_react_executor()
        if not executor:
            return ChatResponse(
                session_id="",
                message=Message(role="agent", content="执行器未就绪，请稍后重试。"),
                novel_context=novel_context,
            )

        # 提取 plan
        params = getattr(proposal, 'params', {}) or {}
        if isinstance(proposal, dict):
            params = proposal.get('params', {})
        plan = params.get("plan", [])

        if not plan:
            return ChatResponse(
                session_id="",
                message=Message(role="agent", content="计划为空，无法执行。"),
                novel_context=novel_context,
            )

        # 标记提案状态
        if hasattr(proposal, 'status'):
            proposal.status = "executing"

        # 逐步骤执行
        results = []
        try:
            for i, step in enumerate(plan):
                logger.info(f"[ConversationAgent] 直接执行 Step {i+1}/{len(plan)}: {step.get('description', '')}")
                result = await executor.execute_step(
                    project_id=project_id,
                    step=step,
                    plan_context="",
                )
                step["status"] = result.get("status", "error")
                step["result"] = result.get("result", "")
                results.append(result)

            if hasattr(proposal, 'status'):
                proposal.status = "executed"

            # 构建汇总消息
            completed = sum(1 for r in results if r.get("status") == "completed")
            failed = sum(1 for r in results if r.get("status") == "error")
            summary = f"执行完成：{completed}/{len(plan)} 步骤成功"
            if failed:
                summary += f"，{failed} 步失败"

            details = "\n".join(
                f"{i+1}. [{s.get('status', '?')}] {s.get('tool', '')}: {str(s.get('result', ''))[:200]}"
                for i, s in enumerate(plan)
            )
            content = f"{summary}\n\n{details}"

            return ChatResponse(
                session_id="",
                message=Message(role="agent", content=content),
                novel_context=novel_context,
            )
        except Exception as e:
            logger.error(f"[ConversationAgent] 直接执行失败: {e}")
            if hasattr(proposal, 'status'):
                proposal.status = "failed"
            return ChatResponse(
                session_id="",
                message=Message(role="agent", content=f"执行失败：{e}"),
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
                if self._graph and "chapter_number" in task.params:
                    return {
                        "status": "pending",
                        "message": "请通过对话 Agent 的 Plan-and-Execute 流程执行生成任务",
                        "hint": "发送「生成第{}章」让 AI 规划并执行".format(task.params["chapter_number"]),
                    }
                return {"status": "error", "message": "缺少 chapter_number 参数或图未就绪"}

            elif task.intent == "request_analysis":
                chapter_number = task.params.get("chapter_number")
                if not chapter_number:
                    return {"status": "error", "message": "缺少 chapter_number 参数"}
                return {
                    "status": "pending",
                    "message": "请通过对话 Agent 的 Plan-and-Execute 流程执行审查任务",
                    "hint": "发送「审查第{}章」让 AI 规划并执行".format(chapter_number),
                }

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
