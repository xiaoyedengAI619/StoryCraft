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
        chapter_number: int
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
            basic_info = await self._collect_basic_info(project_id, chapter_number)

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
        chapter_number: int
    ) -> Dict[str, Any]:
        """收集基础信息"""
        logger.info("收集基础信息...")

        # 1. 获取项目配置
        project = await self.project_manager.get_project(project_id)

        # 2. 获取大纲（简化版，实际应该从 outline 表获取）
        outline = await self._get_chapter_outline(project_id, chapter_number)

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
            # 板块 1：本章核心任务
            "core_mission": {
                "goal": outline.get("chapter_goal", "推进剧情"),
                "obstacle": outline.get("obstacle", "未指定"),
                "cost": outline.get("cost", "未指定"),
                "conflict_summary": outline.get("conflict", "未指定"),
                "must_complete": outline.get("must_complete", []),
                "must_not_do": outline.get("must_not_do", []),
                "antagonist_level": outline.get("antagonist_level", "无")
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
            )
        }

    async def _get_chapter_outline(
        self,
        project_id: str,
        chapter_number: int
    ) -> Dict[str, Any]:
        """从数据库读取真实的章节大纲"""
        from app.db.models import Outline as OutlineModel

        try:
            with self.db.get_session() as session:
                outline = session.query(OutlineModel).filter(
                    OutlineModel.project_id == project_id
                ).order_by(OutlineModel.created_at.desc()).first()

                if not outline or not outline.sections:
                    logger.warning(f"项目 {project_id} 没有大纲数据，使用默认值")
                    return self._get_default_chapter_outline(chapter_number)

                # 遍历 sections → chapters 查找匹配章节
                for section in outline.sections:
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
        """从 ChromaDB 检索前几章摘要"""
        if top_k is None:
            top_k = self.RAG_TOP_K

        try:
            collection_name = f"project_{project_id}_content"

            # 检查集合是否存在
            try:
                collection = self.rag_engine.chroma_client.get_collection(collection_name)
            except Exception:
                logger.warning(f"集合 {collection_name} 不存在，返回空摘要")
                return []

            # 构建查询
            query = f"第 {chapter_number} 章的相关内容"

            # 向量检索
            results = collection.query(
                query_texts=[query],
                n_results=top_k
            )

            # 安全检查：确保结果结构完整
            if not results:
                logger.warning("ChromaDB 返回空结果")
                return []

            documents = results.get("documents")
            if not documents or not isinstance(documents, list) or len(documents) == 0:
                logger.warning("ChromaDB 返回的 documents 为空")
                return []

            # 确保第一层列表不为空
            if len(documents[0]) == 0:
                logger.warning("ChromaDB 返回的 documents[0] 为空")
                return []

            # 提取摘要
            summaries = []
            metadatas = results.get("metadatas", [[]])
            for i, doc in enumerate(documents[0]):
                metadata = metadatas[0][i] if metadatas and len(metadatas) > 0 and i < len(metadatas[0]) else {}
                summaries.append({
                    "chapter": metadata.get("chapter_number", i+1),
                    "summary": doc
                })

            return summaries

        except Exception as e:
            logger.error(f"检索前几章摘要失败: {e}")
            return []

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

        suggestion = f"风格：{', '.join(config.emotion_tags if hasattr(config, 'emotion_tags') else [])}"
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
            "rhythm_suggestion": f"建议本章重点：{pacing_guidance.get('suggested_strand', 'quest')}"
        }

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

        # 格式化角色信息
        characters_text = "\n".join([
            f"**{c.get('name', '未知')}**：\n"
            f"- 状态：{c.get('state', '未知')}\n"
            f"- 动机：{c.get('motivation', '未知')}\n"
            f"- 情绪：{c.get('emotion', '未知')}\n"
            f"- 说话风格：{c.get('speech_style', '未知')}"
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

        # 使用模板生成完整输出
        return ContextAgentTemplate.build_complete_brief(
            task_brief_params=task_brief_params,
            contract_params=contract_params,
            execution_params=execution_params
        )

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
