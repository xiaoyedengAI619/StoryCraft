"""
上下文代理（Context Agent）- 优化版

负责在章节生成前收集所有必要的上下文信息，组装成完整的"创作任务书"：
- 整合 Strand 节奏预警
- 查询紧急伏笔列表
- 使用 RAG 检索相关上下文
- 组装完整的写作简报
"""

import uuid
from typing import Optional, List, Dict, Any
from datetime import datetime
from loguru import logger

from app.db import DatabaseManager
from app.services.project_manager import ProjectManager
from app.services.entity_manager import EntityManager
from app.services.state_manager import StateManager
from app.rag.engine import RAGEngine
from app.knowledge.prompt_templates.context_agent_template import ContextAgentTemplate
from app.pydantic_models.state_models import StrandType


class ContextAgent:
    """上下文代理"""

    # ==================== 常量定义 ====================
    # 节奏控制阈值
    QUEST_STREAK_THRESHOLD = 3      # Quest 连续超过此值需要切换
    FIRE_GAP_THRESHOLD = 8          # Fire 断档超过此值需要补充
    CONSTELLATION_GAP_THRESHOLD = 12 # Constellation 断档超过此值需要补充

    # 伏笔显示数量
    MUST_HANDLE_FORESHADOWING_COUNT = 2  # 必须处理的伏笔数量
    OPTIONAL_FORESHADOWING_COUNT = 3     # 可选处理的伏笔数量

    # RAG 检索参数
    RAG_TOP_K = 3  # 检索前几章摘要的数量

    def __init__(
        self,
        db_manager: DatabaseManager,
        project_manager: ProjectManager,
        entity_manager: EntityManager,
        state_manager: StateManager,
        rag_engine: RAGEngine,
        setting_manager=None,  # P0: 设定集管理器（硬规则注入）
        volume_manager=None,   # P0: 卷管理器（节拍表上下文）
    ):
        self.db = db_manager
        self.project_manager = project_manager
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.rag_engine = rag_engine
        self.setting_manager = setting_manager
        self.volume_manager = volume_manager
        logger.info("上下文代理初始化完成")

    async def generate_writing_brief(
        self,
        project_id: str,
        chapter_number: int,
        chapter_outline: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        生成创作任务书

        Args:
            project_id: 项目 ID
            chapter_number: 章节号

        Returns:
            {
                "task_brief": {...},      # 9个板块
                "writing_contract": {...}, # 写作合同
                "execution_package": {...} # 执行包
            }
        """
        try:
            logger.info(f"开始生成第 {chapter_number} 章的创作任务书...")

            # Step 1: 收集基础信息
            basic_info = await self._collect_basic_info(project_id, chapter_number, chapter_outline)

            # Step 1.5: 加载世界设定硬约束（"设定即物理"）
            world_constraints = await self._load_world_constraints(project_id)

            # Step 2: 收集上下文
            context_info = await self._collect_context(project_id, chapter_number)

            # Step 3: 组装任务书
            task_brief = await self._assemble_task_brief(
                project_id,
                chapter_number,
                basic_info,
                context_info["urgent_foreshadowing"],
                context_info["pacing_guidance"],
                world_constraints
            )

            # Step 4: 生成写作合同
            writing_contract = await self._generate_writing_contract(task_brief)

            # Step 5: 生成执行包
            execution_package = await self._generate_execution_package(task_brief)

            # Step 5b: 硬约束事前检查（嵌入约束清单）
            task_brief = self._enforce_core_constraints(
                task_brief, project_id, chapter_number
            )

            # Step 6: 使用模板格式化完整输出
            formatted_brief = self._format_with_template(
                task_brief,
                writing_contract,
                execution_package,
                chapter_number
            )

            logger.info(f"创作任务书生成完成")

            return {
                "task_brief": task_brief,
                "writing_contract": writing_contract,
                "execution_package": execution_package,
                "formatted_output": formatted_brief  # 格式化后的完整输出
            }

        except Exception as e:
            logger.error(f"生成创作任务书失败: {e}")
            raise

    async def _collect_basic_info(
        self,
        project_id: str,
        chapter_number: int,
        chapter_outline: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """收集基础信息"""
        logger.info("收集基础信息...")

        # 1. 获取项目配置
        project = await self.project_manager.get_project(project_id)

        # 2. 使用本次确认的章纲，并读取共享大纲与世界设定
        outline = chapter_outline if chapter_outline is not None else await self._get_chapter_outline(project_id, chapter_number)
        from app.services.writing_context import load_project_constraints
        project_constraints = load_project_constraints(self.db, project_id)

        # 3. 获取出场人物
        characters = await self._get_chapter_characters(project_id)

        # 4. 获取项目状态
        project_state = await self.state_manager.get_project_state(project_id)

        # 5. P2: 加载顶层项目定义 (storycraft.toml)
        project_definition_ctx = ""
        try:
            from app.core.project_definition import ProjectDefinition
            proj_name = project.title if project else ""
            proj_config = project.config if project else {}
            definition = ProjectDefinition.load_or_create(project_id, proj_name, proj_config)
            project_definition_ctx = definition.to_prompt_context()
            logger.info("项目定义已加载 (storycraft.toml)")
        except Exception as e:
            logger.warning(f"加载项目定义失败（非致命）: {e}")

        return {
            "project": project,
            "outline": outline,
            "characters": characters,
            "project_state": project_state,
            "project_definition_ctx": project_definition_ctx,
            "project_constraints": project_constraints,
        }

    async def _collect_context(
        self,
        project_id: str,
        chapter_number: int
    ) -> Dict[str, Any]:
        """收集上下文信息"""
        logger.info("收集上下文信息...")

        # 1. 从 ChromaDB 检索前几章摘要
        previous_summaries = await self._retrieve_previous_summaries(
            project_id,
            chapter_number
        )

        # 2. 使用高级方法获取紧急伏笔列表
        urgent_foreshadowing = await self.get_urgent_foreshadowing_list(
            project_id,
            chapter_number
        )

        # 3. 使用高级方法获取节奏指导
        pacing_guidance = await self.get_pacing_guidance(project_id)

        return {
            "previous_summaries": previous_summaries,
            "urgent_foreshadowing": urgent_foreshadowing,
            "pacing_guidance": pacing_guidance
        }

    async def _assemble_task_brief(
        self,
        project_id: str,
        chapter_number: int,
        basic_info: Dict[str, Any],
        urgent_foreshadowing: List[Dict[str, Any]],
        pacing_guidance: Dict[str, Any],
        world_constraints: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """组装创作任务书（9个板块）"""
        logger.info("组装创作任务书...")

        outline = basic_info["outline"]
        characters = basic_info["characters"]
        project_state = basic_info["project_state"]

        # 获取前几章摘要（用于"接住上章"）
        previous_summaries = await self._retrieve_previous_summaries(
            project_id,
            chapter_number
        )

        return {
            # 板块 1：本章核心任务（字段名对齐 chapter_outline_generator 的输出）
            "core_mission": {
                "goal": outline.get("goal", outline.get("chapter_goal", "推进剧情")),
                "obstacle": outline.get("obstacle", outline.get("conflict", "未指定")),
                "cost": outline.get("cost", "未指定"),
                "conflict_summary": outline.get("conflict", outline.get("conflict_summary", "未指定")),
                "must_complete": outline.get("key_scenes", outline.get("must_complete", [])),
                "must_not_do": outline.get("must_not_do", []),
                "antagonist_level": outline.get("antagonist_level", "无"),
                "pov_character": outline.get("pov_character", ""),
                "locations": outline.get("locations", []),
                "pacing_label": outline.get("pacing_label", ""),
            },

            # 板块 2：接住上章
            "previous_chapter_hook": await self._build_previous_hook(
                chapter_number,
                previous_summaries
            ),

            # 板块 3：出场角色
            "characters": await self._build_character_info(
                project_id,
                characters
            ),

            # §11.3 板块 3b：角色状态冲突预警
            "character_status_warnings": await self._check_character_status_conflicts(
                characters
            ),

            # 板块 4：场景与力量约束
            "scene_constraints": await self._build_scene_constraints(
                outline,
                characters
            ),

            # 板块 4b：世界设定硬约束（"设定即物理"防幻觉）
            "world_constraints": world_constraints or {},
            "project_constraints": basic_info.get("project_constraints", ""),

            # 板块 5：时间约束
            "time_constraints": await self._build_time_constraints(
                project_state,
                outline
            ),

            # 板块 6：风格指导
            "style_guide": await self._build_style_guide(
                basic_info["project"],
                outline,
                basic_info.get("project_definition_ctx", ""),
            ),

            # 板块 7：连续性与伏笔
            "continuity": await self._build_continuity(
                urgent_foreshadowing,
                outline
            ),

            # 板块 8：追读力策略
            "reading_power": await self._build_reading_power(outline),

            # 板块 9：节奏控制
            "pacing_control": await self._build_pacing_control(
                pacing_guidance
            ),

            # P0: 热点实体（地点/物品/角色，按优先级，排除已死亡/销毁的）
            "hot_entities": await self._build_hot_entities(project_id, chapter_number),

            # P0: 板块 10：分卷约束（节拍表 + 时间线）
            "volume_constraints": await self._build_volume_context(
                project_id, chapter_number
            ),

            # P0: 题材写作指导
            "genre_guidance": self._load_genre_guidance(
                (lambda g: g.value if hasattr(g, 'value') else str(g or ""))(
                    getattr(getattr(basic_info.get("project", None), "config", {}), "genre", None)
                ) if basic_info.get("project") else "",
            ),

            # 板块 11：长期记忆（语义检索到的历史片段）
            "long_term_memory": await self._build_long_term_memory(
                project_id, chapter_number, outline
            ),
        }

    async def _build_long_term_memory(
        self,
        project_id: str,
        chapter_number: int,
        outline: Dict[str, Any],
    ) -> Dict[str, Any]:
        """板块 11：长期记忆。

        此前 `MemoryManager` 虽然被 main.py 构造并注册，但**没有任何调用方**，
        Tier-2 语义记忆对生成完全不可见。这里把它真正接进任务书。

        设计约束（避免拖垮生成成本）：
          - 检索 top_k 默认 5 条，每条截断到 300 字；
          - 用本章核心任务（goal/conflict）作为查询，而不是"第 N 章上下文"
            这类无信息量的字符串——记忆检索的意义在于语义相关；
          - 总字符数硬上限 1500，超出按顺序截断；
          - 任何异常都降级为"无记忆"，绝不阻断生成。
        """
        empty = {"memories": [], "count": 0, "formatted_output": ""}
        try:
            from app.core.memory import get_memory_manager
            manager = get_memory_manager()
            if manager is None:
                return empty

            goal = str(outline.get("goal", outline.get("chapter_goal", "")) or "")
            conflict = str(outline.get("conflict", outline.get("conflict_summary", "")) or "")
            query = f"{goal} {conflict}".strip() or f"第{chapter_number}章 剧情要点"

            hits = await manager.search_semantic(
                query=query,
                memory_type="chapter_content",
                project_id=project_id,
                top_k=5,
            )
            if not hits:
                return empty

            MAX_TOTAL = 1500
            used = 0
            memories = []
            for h in hits:
                text = str(h.get("content", "") or "").strip()
                if not text:
                    continue
                snippet = text[:300]
                if used + len(snippet) > MAX_TOTAL:
                    break
                used += len(snippet)
                md = h.get("metadata", {}) or {}
                memories.append({
                    "chapter": md.get("chapter") or md.get("chapter_range") or "",
                    "content": snippet,
                    "score": round(float(h.get("score", 0) or 0), 4),
                })

            if not memories:
                return empty

            formatted = "\n".join(
                f"- [{m['chapter']}] {m['content']}" for m in memories
            )
            logger.info(f"长期记忆已注入任务书: {len(memories)} 条 / {used} 字")
            return {
                "memories": memories,
                "count": len(memories),
                "formatted_output": formatted,
            }
        except Exception as e:
            # 记忆是增强项，任何失败都不应影响生成
            logger.warning(f"长期记忆检索失败（降级为空）: {e}")
            return empty

    async def _get_chapter_outline(
        self,
        project_id: str,
        chapter_number: int
    ) -> Dict[str, Any]:
        """读取章节大纲——优先查 Chapter 表，兜底查 Outline.sections"""
        from app.db.models import Outline as OutlineModel
        from app.db.models import Chapter as ChapterModel

        try:
            with self.db.get_session() as session:
                # 优先：直接从 Chapter 表读取章纲（generate_chapter_outline 保存的）
                chapter = session.query(ChapterModel).filter_by(
                    project_id=project_id, chapter_number=chapter_number
                ).first()
                if chapter and chapter.chapter_outline:
                    from app.services.writing_context import read_chapter_outline
                    co = read_chapter_outline(chapter.chapter_outline)
                    if co:
                        logger.info(f"从 Chapter 表加载第{chapter_number}章章纲: goal={co.get('goal', '')[:30]}")
                        session.expunge_all()
                        return co

                # 兜底：从 Outline.sections 遍历查找
                outline = session.query(OutlineModel).filter(
                    OutlineModel.project_id == project_id
                ).order_by(OutlineModel.created_at.desc()).first()

                if not outline or not outline.sections:
                    logger.warning(f"未找到第 {chapter_number} 章的章纲数据，使用默认值")
                    session.expunge_all()
                    return self._get_default_chapter_outline(chapter_number)

                sections = outline.sections
                if isinstance(sections, str):
                    import json
                    sections = json.loads(sections)

                # 遍历 sections → chapters 查找匹配章节
                for section in sections:
                    # 兼容 sections 内部元素仍是 JSON 字符串的情况
                    if isinstance(section, str):
                        import json
                        try:
                            section = json.loads(section)
                        except json.JSONDecodeError:
                            continue
                    if not isinstance(section, dict):
                        continue
                    for chapter in section.get("chapters", []):
                        if chapter.get("chapter_number") == chapter_number:
                            strand = chapter.get("strand_type", "quest")
                            chapter_type_map = {
                                "quest": "主线推进章",
                                "fire": "感情发展章",
                                "constellation": "世界观展开章"
                            }
                            logger.info(
                                f"找到第 {chapter_number} 章大纲: "
                                f"goal={chapter.get('goal')}, strand={strand}"
                            )
                            return {
                                "chapter_number": chapter_number,
                                "title": chapter.get("title", f"第{chapter_number}章"),
                                "chapter_goal": chapter.get("goal", "推进剧情"),
                                "obstacle": chapter.get("conflict", "未指定"),
                                "cost": "由剧情自然产生",
                                "conflict": chapter.get("conflict", "未指定"),
                                "chapter_outcome": chapter.get("outcome", ""),
                                "hook": chapter.get("hook", ""),
                                "strand_type": strand,
                                "must_complete": [
                                    chapter.get("goal", "完成本章目标"),
                                    f"章末设置钩子：{chapter.get('hook', '留下悬念')}"
                                ],
                                "must_not_do": [
                                    "偏离本章目标",
                                    "引入无关人物",
                                    "违反世界观设定"
                                ],
                                "antagonist_level": "中",
                                "location": "根据剧情延续",
                                "time_anchor": "紧接上章",
                                "time_span": "不超过1天",
                                "chapter_type": chapter_type_map.get(strand, "剧情推进章"),
                                "environment": "根据场景设定"
                            }

                logger.warning(f"未找到第 {chapter_number} 章的大纲数据")
                return self._get_default_chapter_outline(chapter_number)

        except Exception as e:
            logger.error(f"获取章节大纲失败: {e}")
            return self._get_default_chapter_outline(chapter_number)

    def _get_default_chapter_outline(self, chapter_number: int) -> Dict[str, Any]:
        """当无法获取真实章纲时的默认回退"""
        return {
            "chapter_number": chapter_number,
            "title": f"第 {chapter_number} 章",
            "chapter_goal": "推进主线剧情",
            "obstacle": "遇到困难",
            "cost": "付出代价",
            "conflict": "主角面临挑战",
            "chapter_outcome": "",
            "hook": "",
            "strand_type": "quest",
            "must_complete": ["完成目标"],
            "must_not_do": ["不能违反设定"],
            "antagonist_level": "中",
            "location": "未指定",
            "time_anchor": "未指定",
            "time_span": "不超过1天",
            "chapter_type": "剧情推进章",
            "environment": "正常环境"
        }

    async def _get_chapter_characters(
        self,
        project_id: str
    ) -> List[Dict[str, Any]]:
        """获取章节出场人物（含状态冲突检测）"""
        characters = await self.entity_manager.list_entities(
            project_id=project_id,
            entity_type="character"
        )
        return characters

    async def _check_character_status_conflicts(
        self,
        characters: List[Dict[str, Any]],
    ) -> Dict[str, List[str]]:
        """§11.3 防冲突检测：检查角色状态是否允许出场"""
        from app.pydantic_models.character import CharacterStatus
        unavailable = []
        limited = []
        for char in (characters or []):
            attrs = char.get("attributes", {}) or {}
            status = attrs.get("status", "healthy")
            if status in {s.value for s in CharacterStatus.unavailable_for_scene()}:
                unavailable.append(char.get("name", "?"))
            elif status in {s.value for s in CharacterStatus.limited_mobility()}:
                limited.append(char.get("name", "?"))
        return {"unavailable": unavailable, "limited": limited}

    async def _retrieve_previous_summaries(
        self,
        project_id: str,
        chapter_number: int,
        top_k: int = None
    ) -> List[Dict[str, Any]]:
        """检索本章之前最近 N 章的章节摘要。

        为什么不用向量检索：写入方（services/data_agent.py:_update_rag）为每章写入
        1 条 `chapter_{n}_summary`（metadata type="summary"）+ 若干条
        `chapter_{n}_chunk_{i}`（type="content_chunk"）。摘要的定位是**确定性**的
        （按章节号即可），语义相似度反而会引入两个错误：
          1. 原先用 `query_texts=["第 N 章的相关内容"]` 这种无信息量的查询串做语义检索，
             结果与"前几章"无关（实测请求第 3 章却全部返回第 7 章的文档）；
          2. 原先不做 type 过滤，正文片段与摘要混在一起喂给生成。
        因此这里改为：按 type=summary 过滤 → 按 chapter 倒序 → 取最近 top_k 章。

        同时兼容两种集合命名：写入路径历史上分别用过
        `project_{id}`（app/agents/data.py）与 `project_{id}_content`
        （app/services/data_agent.py），磁盘上两种都存在且各有数据。
        """
        if top_k is None:
            top_k = self.RAG_TOP_K

        candidates = [f"project_{project_id}_content", f"project_{project_id}"]
        collection = None
        for name in candidates:
            try:
                col = self.rag_engine.chroma_client.get_collection(name)
            except Exception:
                continue
            try:
                if col.count() > 0:
                    collection = col
                    break
            except Exception:
                continue

        if collection is None:
            logger.warning(f"项目 {project_id} 无可用内容集合，返回空摘要")
            return []

        try:
            got = collection.get(
                where={"type": "summary"},
                include=["metadatas", "documents"],
            )
        except Exception as e:
            logger.error(f"读取章节摘要失败: {e}")
            return []

        rows = []
        for i, doc in enumerate(got.get("documents") or []):
            md = (got.get("metadatas") or [])[i] if i < len(got.get("metadatas") or []) else {}
            if not isinstance(md, dict):
                md = {}
            raw_ch = md.get("chapter")
            try:
                ch = int(raw_ch)
            except (TypeError, ValueError):
                # 无法解析章节号时，退化为按 id 解析 chapter_{n}_summary
                cid = (got.get("ids") or [])[i] if i < len(got.get("ids") or []) else ""
                try:
                    ch = int(str(cid).split("_")[1])
                except (IndexError, ValueError):
                    continue
            if ch >= chapter_number:      # 只取本章之前
                continue
            rows.append({"chapter": ch, "summary": doc})

        rows.sort(key=lambda r: r["chapter"], reverse=True)
        return rows[:top_k]

    async def _build_previous_hook(
        self,
        chapter_number: int,
        previous_summaries: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """构建"接住上章"板块"""
        if chapter_number == 1:
            return {
                "last_hook": "无（第一章）",
                "reader_expectation": "读者期待了解故事背景和主角",
                "opening_suggestion": "从引人入胜的场景开始"
            }

        last_summary = previous_summaries[0] if previous_summaries else {}

        return {
            "last_hook": last_summary.get("summary", "上一章的结尾")[-100:],  # 取最后100字
            "reader_expectation": "读者期待看到剧情如何发展",
            "opening_suggestion": "紧接上章，保持连贯性"
        }

    async def _build_character_info(
        self,
        project_id: str,
        characters: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """构建角色信息板块"""
        result = []

        for char in characters:
            # 获取角色当前状态
            current_state = await self.entity_manager.get_entity_current_state(
                char["entity_id"]
            )

            # 获取角色关系
            relationships = await self.entity_manager.get_entity_relationships(
                char["entity_id"]
            )

            # 获取角色在项目状态中的信息
            char_state = await self.state_manager.get_character_state(
                project_id,
                char["entity_id"]
            )

            result.append({
                "entity_id": char["entity_id"],
                "name": char["name"],
                "current_state": {**current_state, **char_state},
                "motivation": char.get("attributes", {}).get("motivation", "未指定"),
                "emotion_baseline": char.get("description", ""),
                "speaking_style": char.get("attributes", {}).get("speaking_style", "正常"),
                "red_lines": [
                    f"不能OOC（偏离{char['name']}的人设）",
                    "不能突然获得未学过的能力"
                ],
                "relationships": [
                    {
                        "name": rel["other_entity"]["name"],
                        "type": rel["relationship_type"],
                        "strength": rel["strength"]
                    }
                    for rel in relationships
                ]
            })

        return result

    async def _build_scene_constraints(
        self,
        outline: Dict[str, Any],
        characters: List[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """构建场景与力量约束板块"""
        # 从出场人物的 attributes 中提取能力列表
        available_abilities = ["基础能力"]
        if characters:
            all_abilities = []
            for c in characters:
                attrs = c.get("attributes", {})
                if isinstance(attrs, dict):
                    for key, val in attrs.items():
                        if key.endswith("技能") or key.endswith("能力") or "skill" in key.lower():
                            all_abilities.append(f"{val}({c.get('name', '未知')})")
            if all_abilities:
                available_abilities = all_abilities[:10]

        return {
            "location": outline.get("location", "未指定"),
            "available_abilities": available_abilities,
            "forbidden_abilities": ["未学会的能力"],
            "environment": outline.get("environment", "正常环境")
        }

    async def _build_time_constraints(
        self,
        project_state: Optional[Dict[str, Any]],
        outline: Dict[str, Any]
    ) -> Dict[str, Any]:
        """构建时间约束板块"""
        world_state = project_state.get("world_state", {}) if project_state else {}

        return {
            "last_chapter_anchor": world_state.get("last_time_anchor", "未记录"),
            "this_chapter_anchor": outline.get("time_anchor", "未指定"),
            "time_gap": "根据剧情需要",
            "allowed_span": outline.get("time_span", "不超过1天"),
            "transition_requirement": "如有时间跳跃需要简单交代",
            "countdown_status": world_state.get("countdown", "无")
        }

    async def _build_style_guide(
        self,
        project: Any,
        outline: Dict[str, Any],
        definition_ctx: str = "",
    ) -> Dict[str, Any]:
        """构建风格指导板块"""
        config = project.config if project else {}

        suggestion = f"风格：{', '.join(getattr(config, 'emotion_tags', []) or [])}"
        if definition_ctx:
            suggestion += f"\n\n权威设定参考：\n{definition_ctx}"

        return {
            "chapter_type": outline.get("chapter_type", "剧情推进章"),
            "reference_sample": "参考项目整体风格",
            "recent_pattern": "保持连贯性",
            "suggestion": suggestion,
        }

    async def _build_continuity(
        self,
        urgent_foreshadowing: List[Dict[str, Any]],
        outline: Dict[str, Any]
    ) -> Dict[str, Any]:
        """构建连续性与伏笔板块"""
        # 显式按优先级排序（确保高优先级在前）
        # 注意：get_urgent_foreshadowing_list 已经返回排序后的列表，这里再次确认
        sorted_foreshadowing = sorted(
            urgent_foreshadowing,
            key=lambda f: (
                # 优先级排序：high > medium > low
                {"high": 0, "medium": 1, "low": 2}.get(f.get("priority", "low"), 3),
                # 次要排序：剩余章节数（越少越紧急）
                f.get("remaining", 999)
            )
        )

        return {
            "time_continuity": "紧接上章",
            "location_continuity": "保持位置连贯",
            "emotion_continuity": "延续情绪基调",
            "must_handle_foreshadowing": [
                {
                    "chapter": f["planted_chapter"],
                    "description": f["content"],
                    "action": "适时推进或回收"
                }
                for f in sorted_foreshadowing[:self.MUST_HANDLE_FORESHADOWING_COUNT]
            ],
            "optional_foreshadowing": [
                {
                    "chapter": f["planted_chapter"],
                    "description": f["content"],
                    "action": "可以提及"
                }
                for f in sorted_foreshadowing[
                    self.MUST_HANDLE_FORESHADOWING_COUNT:
                    self.MUST_HANDLE_FORESHADOWING_COUNT + self.OPTIONAL_FORESHADOWING_COUNT
                ]
            ]
        }

    async def _build_reading_power(
        self,
        outline: Dict[str, Any]
    ) -> Dict[str, Any]:
        """构建追读力策略板块"""
        strand = outline.get("strand_type", "quest")
        hook = outline.get("hook", "")
        outcome = outline.get("chapter_outcome", "")
        goal = outline.get("chapter_goal", "推进剧情")

        strand_hook_map = {
            "quest": {"type": "悬念钩子", "strength": "强"},
            "fire": {"type": "情感钩子", "strength": "中"},
            "constellation": {"type": "世界观钩子", "strength": "中"}
        }
        hook_info = strand_hook_map.get(strand, {"type": "悬念钩子", "strength": "中"})

        return {
            "unclosed_questions": [
                f"本章目标能否达成：{goal}？",
                f"冲突如何解决：{outline.get('conflict', '未知')}？"
            ],
            "hook_type": hook_info["type"],
            "hook_strength": hook_info["strength"],
            "micro_payoff": outcome or "完成阶段性目标",
            "differentiation": f"本章重点是{outline.get('chapter_type', '剧情推进')}",
            "chapter_hook": hook
        }

    async def _build_pacing_control(
        self,
        pacing_guidance: Dict[str, Any]
    ) -> Dict[str, Any]:
        """构建节奏控制板块"""
        return {
            "strand_focus": pacing_guidance.get("suggested_strand", "quest"),
            "recent_strands": pacing_guidance.get("recent_strands", []),
            "balance_warning": pacing_guidance.get("warnings", []),
            "rhythm_suggestion": f"建议本章重点：{pacing_guidance.get('suggested_strand', 'quest')}",
            "quest_streak": pacing_guidance.get("quest_streak", 0),
            "fire_gap": pacing_guidance.get("fire_gap", 0),
            "constellation_gap": pacing_guidance.get("constellation_gap", 0),
        }

    async def _build_hot_entities(
        self, project_id: str, chapter_number: int,
    ) -> Dict[str, Any]:
        """构建热点实体板块（角色/地点/物品 + 世界规则）"""
        result = {"characters": "", "locations": "", "items": "", "rules": ""}
        try:
            chars = await self.entity_manager.get_hot_entities(project_id, "character")
            locs = await self.entity_manager.get_hot_entities(project_id, "location")
            items = await self.entity_manager.get_hot_entities(project_id, "item")
            rules = await self.entity_manager.get_active_rules(project_id, chapter_number)
            result["characters"] = ", ".join(c["name"] for c in chars) if chars else "无"
            result["locations"] = ", ".join(l["name"] for l in locs) if locs else "无"
            result["items"] = ", ".join(i["name"] for i in items) if items else "无"
            result["rules"] = "\n".join(rules) if rules else "无"
        except Exception as e:
            logger.debug(f"获取热点实体失败（非致命）: {e}")
        return result

    async def _build_volume_context(
        self,
        project_id: str,
        chapter_number: int,
    ) -> Dict[str, Any]:
        """读取当前章所属分卷的节拍表和时间线，注入写作简报"""
        result = {
            "volume_title": "",
            "volume_number": 0,
            "chapter_in_volume": f"{chapter_number}",
            "core_conflict": "",
            "promise": [],
            "catalyst": {},
            "crisis_chain": [],
            "mid_reversal": {},
            "lowest_point": {},
            "payoff": [],
            "time_anchor": "",
            "time_span": "",
            "countdown_status": "",
        }
        if not self.volume_manager:
            return result

        try:
            from app.db.models import Volume as VolumeModel
            from app.db.models import Chapter as ChapterModel
            with self.db.get_session() as session:
                vol = (
                    session.query(VolumeModel)
                    .filter(
                        VolumeModel.project_id == project_id,
                        VolumeModel.chapter_start <= chapter_number,
                        VolumeModel.chapter_end >= chapter_number,
                    )
                    .order_by(VolumeModel.volume_number)
                    .first()
                )
                if not vol:
                    return result

                result["volume_title"] = vol.title or ""
                result["volume_number"] = vol.volume_number or 0
                result["chapter_in_volume"] = f"第{chapter_number}章（卷内第{chapter_number - (vol.chapter_start or 1) + 1}章）"
                result["core_conflict"] = vol.core_conflict or ""

                if vol.promise and isinstance(vol.promise, dict):
                    result["promise"] = vol.promise.get("items", vol.promise.get("content", []))
                    if isinstance(result["promise"], str):
                        result["promise"] = [result["promise"]]
                elif vol.promise:
                    result["promise"] = [str(vol.promise)]

                if vol.catalyst and isinstance(vol.catalyst, dict):
                    result["catalyst"] = vol.catalyst
                if vol.mid_reversal and isinstance(vol.mid_reversal, dict):
                    result["mid_reversal"] = vol.mid_reversal
                if vol.lowest_point and isinstance(vol.lowest_point, dict):
                    result["lowest_point"] = vol.lowest_point
                if vol.climax:
                    result["payoff"] = [f"卷末高潮: {vol.climax}"]

                if vol.crisis_chain and isinstance(vol.crisis_chain, list):
                    result["crisis_chain"] = vol.crisis_chain

                # 时间线：新版格式 [{event, span}]，取事件描述作为时间上下文
                if vol.timeline and isinstance(vol.timeline, list):
                    timeline_events = [e.get("event", "") for e in vol.timeline if isinstance(e, dict)]
                    if timeline_events:
                        result["time_anchor"] = " → ".join(timeline_events[:3])
                        result["time_span"] = timeline_events[0] if timeline_events else ""
                    # 旧版格式兼容 {chapters: [{chapter_number, time_anchor}]}
                elif vol.timeline and isinstance(vol.timeline, dict):
                    chapters_timeline = vol.timeline.get("chapters", [])
                    if isinstance(chapters_timeline, list):
                        for entry in chapters_timeline:
                            if isinstance(entry, dict) and entry.get("chapter_number") == chapter_number:
                                result["time_anchor"] = entry.get("time_anchor", "")
                                result["time_span"] = entry.get("time_span", "")
                                result["countdown_status"] = entry.get("countdown_status", "")
                                break

                session.expunge_all()
        except Exception as e:
            logger.warning(f"读取分卷上下文失败（非致命）: {e}")

        return result

    def _load_genre_guidance(self, genre: str) -> str:
        """加载题材写作指导（来自 prompt/templates/genres/ 和 prompt/genres/）"""
        if not genre or not str(genre).strip():
            return ""
        # 处理枚举类型
        if hasattr(genre, 'value'):
            genre = genre.value
        try:
            from app.knowledge.genre_templates import GenreTemplates

            # 加载总纲级题材指导（已在 generate_overall_outline 时用过的）
            outline_guidance = GenreTemplates.get_outline_guidance(genre=genre, num_chapters=100)
            if not outline_guidance:
                return ""

            # 加载题材模板（含战斗/修炼/情节等具体指导）
            template_text = ""
            try:
                template_text = GenreTemplates.get_template(genre)
            except Exception:
                pass

            # 合并输出（只取关键指导，避免 prompt 过长）
            parts = [f"## 题材写作指导：{genre}"]
            if template_text:
                parts.append(template_text[:1500])
            if outline_guidance and outline_guidance != template_text:
                parts.append(f"\n### 大纲指导\n{outline_guidance[:800]}")
            return "\n".join(parts)
        except Exception as e:
            logger.warning(f"加载题材指导失败（非致命）: {e}")
            return ""

    async def _generate_writing_contract(
        self,
        task_brief: Dict[str, Any]
    ) -> Dict[str, Any]:
        """生成写作合同"""
        core_mission = task_brief["core_mission"]
        reading_power = task_brief["reading_power"]

        return {
            "goal": core_mission["goal"],
            "obstacle": core_mission["obstacle"],
            "cost": core_mission["cost"],
            "this_chapter_change": core_mission["goal"],
            "unclosed_questions": reading_power["unclosed_questions"],
            "core_conflict": core_mission["conflict_summary"],
            "opening_type": task_brief["previous_chapter_hook"]["opening_suggestion"],
            "emotion_rhythm": "起 → 承 → 转 → 合",
            "info_density": "中",
            "is_transition": any(kw in task_brief.get("style_guide", {}).get("chapter_type", "") for kw in ["铺垫", "过渡", "转场", "承接"]),
            "reading_power_design": {
                "hook_type": reading_power["hook_type"],
                "strength": reading_power["hook_strength"],
                "micro_payoff_list": core_mission["must_complete"],
                "highlight_pattern": "根据章节类型确定"
            }
        }

    async def _generate_execution_package(
        self,
        task_brief: Dict[str, Any]
    ) -> Dict[str, Any]:
        """生成执行包"""
        core_mission = task_brief["core_mission"]

        return {
            "beat_structure": {
                "opening": "开场触发事件",
                "development": "推进/受阻",
                "reversal": "反转/兑现",
                "ending": "章末钩子"
            },

            "immutable_facts": {
                "outline_facts": core_mission["must_complete"],
                "setting_facts": [
                    "遵守世界观设定",
                    "遵守力量体系"
                ],
                "continuity_facts": [
                    "保持时间连贯",
                    "保持位置连贯",
                    "保持人物状态连贯"
                ]
            },

            "forbidden": [
                "主角突然使用未学过的能力",
                "无因果的力量提升",
                "违反设定的行为",
                "剧情硬拐"
            ] + core_mission["must_not_do"],

            "final_checklist": {
                "must_satisfy": core_mission["must_complete"] + [
                    "字数3000-5000字",
                    "保持人物一致性",
                    "推进剧情"
                ],
                "fail_conditions": core_mission["must_not_do"] + [
                    "人物OOC",
                    "违反设定",
                    "剧情不连贯"
                ]
            }
        }

    def _format_with_template(
        self,
        task_brief: Dict[str, Any],
        writing_contract: Dict[str, Any],
        execution_package: Dict[str, Any],
        chapter_number: int
    ) -> str:
        """使用模板格式化完整的创作任务书"""

        # 准备任务书参数
        core_mission = task_brief.get("core_mission", {})
        previous_hook = task_brief.get("previous_chapter_hook", {})
        characters = task_brief.get("characters", [])
        scene_constraints = task_brief.get("scene_constraints", {})
        time_constraints = task_brief.get("time_constraints", {})
        style_guide = task_brief.get("style_guide", {})
        continuity = task_brief.get("continuity", {})
        reading_power = task_brief.get("reading_power", {})
        pacing = task_brief.get("pacing_control", {})
        volume_ctx = task_brief.get("volume_constraints", {})

        # 格式化角色信息
        characters_text = "\n".join([
            f"**{c.get('name', '未知')}**：\n"
            f"- 状态：{c.get('current_state', c.get('state', '未知'))}\n"
            f"- 动机：{c.get('motivation', '未知')}\n"
            f"- 情绪：{c.get('emotion_baseline', c.get('emotion', '未知'))}\n"
            f"- 说话风格：{c.get('speaking_style', c.get('speech_style', '未知'))}"
            for c in characters
        ])

        # §11.3 角色状态冲突预警
        status_warnings = task_brief.get("character_status_warnings", {})
        status_warning_text = ""
        unavailable = status_warnings.get("unavailable", [])
        limited = status_warnings.get("limited", [])
        if unavailable:
            status_warning_text += f"⚠️ 绝对不可出场（已死亡/封印/失踪）：{', '.join(unavailable)}\n"
        if limited:
            status_warning_text += f"⚠️ 行动受限（受伤/被俘/闭关中）：{', '.join(limited)}\n"
        if not status_warning_text:
            status_warning_text = "无"

        task_brief_params = {
            "chapter_number": chapter_number,
            "goal": core_mission.get("goal", "未指定"),
            "obstacle": core_mission.get("obstacle", "未指定"),
            "cost": core_mission.get("cost", "未指定"),
            "conflict": core_mission.get("conflict_summary", "未指定"),
            "must_complete": "\n".join(f"- {item}" for item in core_mission.get("must_complete", [])),
            "must_not": "\n".join(f"- {item}" for item in core_mission.get("must_not_do", [])),
            "villain_level": core_mission.get("antagonist_level", "无"),
            "previous_hook": previous_hook.get("last_hook", "无"),
            "reader_expectation": previous_hook.get("reader_expectation", "无"),
            "opening_suggestion": previous_hook.get("opening_suggestion", "无"),
            "characters_info": characters_text,
            "location": scene_constraints.get("location", "未指定"),
            "available_abilities": "\n".join(f"- {a}" for a in scene_constraints.get("available_abilities", [])),
            "forbidden_abilities": "\n".join(f"- {a}" for a in scene_constraints.get("forbidden_abilities", [])),
            "previous_time": time_constraints.get("last_chapter_anchor", "未知"),
            "current_time": time_constraints.get("this_chapter_anchor", "未知"),
            "time_span": time_constraints.get("allowed_span", "未知"),
            "time_transition": time_constraints.get("transition_requirement", "无"),
            "countdown_status": time_constraints.get("countdown_status", "无"),
            "chapter_type": style_guide.get("chapter_type", "未知"),
            "reference_samples": style_guide.get("reference_sample", "无"),
            "recent_patterns": style_guide.get("recent_pattern", "无"),
            "style_suggestion": style_guide.get("suggestion", "无"),
            "continuity": f"{continuity.get('time_continuity', '')} / {continuity.get('location_continuity', '')} / {continuity.get('emotion_continuity', '')}",
            "must_handle_foreshadowing": "\n".join(
                f"- 第{f['chapter']}章：{f['description']}"
                for f in continuity.get("must_handle_foreshadowing", [])
            ),
            "optional_foreshadowing": "\n".join(
                f"- 第{f['chapter']}章：{f['description']}"
                for f in continuity.get("optional_foreshadowing", [])
            ),
            "open_questions": "\n".join(f"- {q}" for q in reading_power.get("unclosed_questions", [])),
            "hook_type_strength": f"{reading_power.get('hook_type', '未知')} / {reading_power.get('hook_strength', '未知')}",
            "micro_payoff": reading_power.get("micro_payoff", "无"),
            "differentiation": reading_power.get("differentiation", "无"),
            "strand_type": pacing.get("strand_focus", "未知"),
            "quest_streak": pacing.get("quest_streak", 0),
            "fire_gap": pacing.get("fire_gap", 0),
            "constellation_gap": pacing.get("constellation_gap", 0),
            "pacing_warning": "\n".join(f"- {w}" for w in pacing.get("balance_warning", [])),
            "status_warning": status_warning_text,
        }

        # 准备写作合同参数
        reading_power_design = writing_contract.get("reading_power_design", {})
        contract_params = {
            "goal": writing_contract.get("goal", "未指定"),
            "obstacle": writing_contract.get("obstacle", "未指定"),
            "cost": writing_contract.get("cost", "未指定"),
            "chapter_change": writing_contract.get("this_chapter_change", "未指定"),
            "open_questions": "\n".join(f"- {q}" for q in writing_contract.get("unclosed_questions", [])),
            "core_conflict": writing_contract.get("core_conflict", "未指定"),
            "opening_type": writing_contract.get("opening_type", "未指定"),
            "emotion_rhythm": writing_contract.get("emotion_rhythm", "未指定"),
            "info_density": writing_contract.get("info_density", "未指定"),
            "is_transition": writing_contract.get("is_transition", False),
            "hook_type": reading_power_design.get("hook_type", "未指定"),
            "hook_strength": reading_power_design.get("strength", "未指定"),
            "micro_payoffs": "\n".join(f"- {p}" for p in reading_power_design.get("micro_payoff_list", [])),
            "cool_point_pattern": reading_power_design.get("highlight_pattern", "未指定")
        }

        # 准备执行包参数
        beat_structure = execution_package.get("beat_structure", {})
        immutable_facts = execution_package.get("immutable_facts", {})
        final_checklist = execution_package.get("final_checklist", {})

        execution_params = {
            "opening_trigger": beat_structure.get("opening", "未指定"),
            "progress_or_block": beat_structure.get("development", "未指定"),
            "reversal_or_payoff": beat_structure.get("reversal", "未指定"),
            "ending_hook": beat_structure.get("ending", "未指定"),
            "outline_facts": "\n".join(f"- {f}" for f in immutable_facts.get("outline_facts", [])),
            "setting_facts": "\n".join(f"- {f}" for f in immutable_facts.get("setting_facts", [])),
            "continuation_facts": "\n".join(f"- {f}" for f in immutable_facts.get("continuity_facts", [])),
            "forbidden_power_ups": "\n".join(f"- {f}" for f in execution_package.get("forbidden", [])),
            "forbidden_jumps": "无因果的场景跳转",
            "setting_conflicts": "违反已有设定",
            "plot_force": "为剧情强行改变人物行为",
            "must_satisfy": "\n".join(f"- {m}" for m in final_checklist.get("must_satisfy", [])),
            "fail_conditions": "\n".join(f"- {f}" for f in final_checklist.get("fail_conditions", []))
        }

        # 构建卷级约束文本
        volume_section = ""
        if volume_ctx and volume_ctx.get("volume_title"):
            vol_lines = [f"## 卷级约束：{volume_ctx['volume_title']}"]
            vol_lines.append(f"章节位置：{volume_ctx.get('chapter_in_volume', '')}")
            if volume_ctx.get("core_conflict"):
                vol_lines.append(f"**卷核心冲突**：{volume_ctx['core_conflict']}")
            if volume_ctx.get("promise") and isinstance(volume_ctx["promise"], list):
                vol_lines.append("**开卷承诺**：")
                for p in volume_ctx["promise"]:
                    vol_lines.append(f"  - {p}")
            if volume_ctx.get("catalyst") and isinstance(volume_ctx["catalyst"], dict):
                cat = volume_ctx["catalyst"]
                if cat.get("event"):
                    vol_lines.append(f"**催化事件**：{cat.get('event', '')} —— {cat.get('irreversible_change', '')}")
            if volume_ctx.get("crisis_chain") and isinstance(volume_ctx["crisis_chain"], list):
                vol_lines.append("**危机链**：")
                for i, cr in enumerate(volume_ctx["crisis_chain"][:3]):
                    if isinstance(cr, dict):
                        vol_lines.append(f"  {i+1}. {cr.get('event', cr.get('crisis', ''))}")
            if volume_ctx.get("mid_reversal") and isinstance(volume_ctx["mid_reversal"], dict):
                rev = volume_ctx["mid_reversal"]
                if rev.get("event"):
                    vol_lines.append(f"**中段反转**：{rev.get('event', '')}")
            if volume_ctx.get("payoff") and isinstance(volume_ctx["payoff"], list):
                vol_lines.append("**卷末兑现**：")
                for p in volume_ctx["payoff"]:
                    vol_lines.append(f"  - {p}")
            if volume_ctx.get("time_anchor"):
                vol_lines.append(f"**时间锚点**：{volume_ctx['time_anchor']}")
            if volume_ctx.get("time_span"):
                vol_lines.append(f"**本章时间跨度**：{volume_ctx['time_span']}")
            if volume_ctx.get("countdown_status"):
                vol_lines.append(f"⚠️ **倒计时**：{volume_ctx['countdown_status']}")
            volume_section = "\n".join(vol_lines)

        # 热点实体提示
        hot = task_brief.get("hot_entities", {})
        hot_section = ""
        if hot:
            hot_lines = ["## 场景参考实体（优先使用）"]
            if hot.get("characters", "无") != "无":
                hot_lines.append(f"- 可用角色: {hot['characters']}")
            if hot.get("locations", "无") != "无":
                hot_lines.append(f"- 可用地点: {hot['locations']}")
            if hot.get("items", "无") != "无":
                hot_lines.append(f"- 可用物品: {hot['items']}")
            if hot.get("rules", "无") != "无":
                hot_lines.append(f"- 世界规则:\n{hot['rules']}")
            hot_section = "\n".join(hot_lines)

        # 题材写作指导
        genre_section = task_brief.get("genre_guidance", "")

        # 长期记忆（Tier-2 语义记忆）—— 三段式记忆首次进入生成 prompt 的通道
        memory = task_brief.get("long_term_memory", {}) or {}
        memory_section = ""
        if memory.get("memories"):
            memory_section = (
                "## 长期记忆（语义检索到的历史片段，供理解前情参考）\n"
                + str(memory.get("formatted_output", ""))
            )

        # 使用模板生成完整输出
        formatted = ContextAgentTemplate.build_complete_brief(
            task_brief_params=task_brief_params,
            contract_params=contract_params,
            execution_params=execution_params,
            volume_section=volume_section,
            genre_section=genre_section,
            hot_section=hot_section,
            memory_section=memory_section,
        )
        import json
        constraints = task_brief.get("world_constraints") or {}
        return "\n\n".join(part for part in (
            task_brief.get("project_constraints", ""),
            "## 世界观硬约束（必须遵守）\n" + json.dumps(constraints, ensure_ascii=False) if constraints else "",
            formatted,
        ) if part)

    # ==================== 新增：整合状态系统的方法 ====================

    async def get_pacing_guidance(self, project_id: str) -> Dict[str, Any]:
        """获取节奏指导（整合 Strand 系统）"""
        try:
            state = await self.state_manager.load_state(project_id)
            tracker = state.strand_tracker

            # 建议的 Strand
            suggested_strand = self._suggest_next_strand(tracker)

            return {
                "suggested_strand": suggested_strand,
                "warnings": tracker.warnings,
                "quest_streak": tracker.quest_streak,
                "fire_gap": tracker.fire_gap,
                "constellation_gap": tracker.constellation_gap,
                "recent_strands": [
                    {"chapter": r.chapter, "strand": r.strand.value}
                    for r in tracker.recent_chapters[-5:]
                ]
            }
        except Exception as e:
            logger.error(f"获取节奏指导失败: {e}")
            return {"suggested_strand": "quest", "warnings": [], "quest_streak": 0, "fire_gap": 0, "constellation_gap": 0, "recent_strands": []}

    def _suggest_next_strand(self, strand_tracker) -> str:
        """建议下一章的 Strand"""
        # Quest 连续过多，建议切换
        if strand_tracker.quest_streak >= self.QUEST_STREAK_THRESHOLD:
            if strand_tracker.fire_gap > strand_tracker.constellation_gap:
                return StrandType.FIRE.value
            else:
                return StrandType.CONSTELLATION.value

        # Fire 断档过久
        if strand_tracker.fire_gap >= self.FIRE_GAP_THRESHOLD:
            return StrandType.FIRE.value

        # Constellation 断档过久
        if strand_tracker.constellation_gap >= self.CONSTELLATION_GAP_THRESHOLD:
            return StrandType.CONSTELLATION.value

        return StrandType.QUEST.value

    async def get_urgent_foreshadowing_list(
        self,
        project_id: str,
        chapter_number: int
    ) -> List[Dict[str, Any]]:
        """获取紧急伏笔列表"""
        try:
            urgent_list = await self.state_manager.get_urgent_foreshadowing(
                project_id,
                chapter_number
            )
            
            return [
                {
                    "id": f.id,
                    "content": f.content,
                    "planted_chapter": f.planted_chapter,
                    "remaining": f.remaining,
                    "priority": f.priority.value
                }
                for f in urgent_list
            ]
        except Exception as e:
            logger.error(f"获取紧急伏笔失败: {e}")
            return []

    # ── 世界设定硬约束加载（P0: "设定即物理"防幻觉） ──

    async def _load_world_constraints(self, project_id: str) -> Dict[str, Any]:
        """从 SettingManager 加载世界设定的硬约束"""
        try:
            if not self.setting_manager:
                return {}
            hard_rules = await self.setting_manager.get_hard_rules(project_id)
            power_context = await self.setting_manager.get_power_system_context(project_id)
            return {
                "hard_rules": hard_rules,
                "power_system_context": power_context,
                "has_constraints": bool(hard_rules or power_context),
            }
        except Exception as e:
            logger.warning(f"加载世界约束失败（非致命）: {e}")
            return {}

    # ── 硬约束事前检查（P0: 防幻觉三定律的前置拦截） ──

    REQUIRED_CONSTRAINTS = {
        "hard": [
            ("chapter_readability", "读者能回答：发生了什么、谁在做什么、为什么"),
            ("chapter_progression", "本章有清晰推进：问题/目标/代价/关系变化/信息变化至少一项"),
            ("hook_fulfillment", "上章钩子必须在本章回应（允许部分兑现）"),
            ("no_placeholder", "禁止输出占位正文如[待补充][TODO]"),
        ],
        "soft": [
            ("early_engagement", "开头200-400字进入冲突/风险/强情绪"),
            ("end_anchor", "章末或后段有未闭合问题或期待锚点"),
            ("micropayoff_density", "微兑现频率按题材profile执行"),
        ],
    }

    def _enforce_core_constraints(
        self,
        task_brief: Dict[str, Any],
        project_id: str,
        chapter_number: int,
    ) -> Dict[str, Any]:
        """在写作简报中嵌入硬约束检查清单"""
        import json

        hard_checks = []
        for check_id, desc in self.REQUIRED_CONSTRAINTS["hard"]:
            violated = self._check_single_constraint(
                check_id, task_brief, chapter_number
            )
            hard_checks.append({
                "id": check_id,
                "description": desc,
                "violated": violated,
                "severity": "MUST_FIX" if violated else "PASSED",
            })

        soft_checks = []
        for check_id, desc in self.REQUIRED_CONSTRAINTS["soft"]:
            violated = self._check_single_constraint(
                check_id, task_brief, chapter_number
            )
            soft_checks.append({
                "id": check_id,
                "description": desc,
                "violated": violated,
                "severity": "RECOMMENDED" if violated else "OK",
            })

        task_brief["constraint_checks"] = {
            "hard": hard_checks,
            "soft": soft_checks,
            "all_hard_passed": all(not c["violated"] for c in hard_checks),
        }
        return task_brief

    def _check_single_constraint(
        self,
        check_id: str,
        task_brief: Dict[str, Any],
        chapter_number: int,
    ) -> bool:
        """检查单条约束是否违反。返回 True = 违反。"""
        outline = task_brief.get("core_mission", {})
        if check_id == "chapter_readability":
            # 检查 outline 是否有清晰的目标/冲突
            if not outline.get("goal") or outline["goal"] == "推进剧情":
                return True
            if not outline.get("conflict_summary") or outline["conflict_summary"] == "未指定":
                return True
            return False

        if check_id == "chapter_progression":
            # 检查至少有一个推进点
            if (
                not outline.get("goal")
                and not outline.get("conflict_summary")
                and not task_brief.get("reading_power", {}).get("hook")
            ):
                return True
            return False

        if check_id == "hook_fulfillment":
            # 第一章不需要满足上章钩子
            if chapter_number <= 1:
                return False
            prev = task_brief.get("previous_chapter_hook", {})
            last_hook = prev.get("last_hook", "")
            if not last_hook or last_hook.startswith("无"):
                return False  # 没有上章钩子数据，不报错
            # 检查 opening_suggestion 是否回应了上章钩子
            opening = prev.get("opening_suggestion", "")
            if not opening or opening in ("自然过渡", "待定", ""):
                return True  # 有钩子但无回应策略 → 违反
            return False

        if check_id == "no_placeholder":
            # 检查 task_brief 关键字段是否包含占位符
            placeholder_patterns = ["[待补充]", "[TODO]", "[占位]", "待定待定"]
            mission = task_brief.get("core_mission", {})
            check_fields = [
                mission.get("goal", ""),
                mission.get("conflict_summary", ""),
                str(mission.get("must_complete", [])),
            ]
            for field_text in check_fields:
                for pat in placeholder_patterns:
                    if pat in field_text:
                        return True
            # 注入禁令到 style_guide
            style = task_brief.get("style_guide", {})
            if "禁止占位" not in style.get("suggestion", ""):
                style["suggestion"] = (
                    style.get("suggestion", "")
                    + " 【硬约束：禁止输出[待补充][TODO]等占位符，所有内容必须完整创作】"
                )
                task_brief["style_guide"] = style
            return False

        if check_id == "early_engagement":
            style = task_brief.get("style_guide", {})
            if style.get("opening_style") == "平铺直叙":
                return True
            return False

        if check_id == "end_anchor":
            rp = task_brief.get("reading_power", {})
            if not rp.get("hook"):
                return True
            return False

        if check_id == "micropayoff_density":
            rp = task_brief.get("reading_power", {})
            if not rp.get("micropayoff_suggestions"):
                return True
            return False

        return False
