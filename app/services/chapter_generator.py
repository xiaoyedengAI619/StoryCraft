"""
章节生成器（Chapter Generator）
负责生成章节正文，通过 DAG 编排引擎调度子任务
"""

import uuid
from typing import Optional, Dict, Any, List
from datetime import datetime
from pathlib import Path
from loguru import logger

from app.db import DatabaseManager, Chapter
from app.services.context_agent import ContextAgent
from app.services.data_agent import DataAgent
from app.services.outline_generator import OutlineGenerator
from app.ai_core.llm_client import LLMClient


class ChapterGenerator:
    """章节生成器（DAG 编排）"""

    def __init__(
        self,
        db_manager: DatabaseManager,
        context_agent: ContextAgent,
        data_agent: DataAgent,
        outline_generator: OutlineGenerator,
        llm_client: LLMClient,
        relationship_agent=None,  # Phase 2: 可选注入
        orchestrator=None,  # Phase 3: DAG 编排器
        quality_agent=None,  # Phase 3: 集成审查到生成管道
        genre_agent=None,  # Phase 3: 集成题材审查到生成管道
        entity_manager=None,  # Phase 3: 为审查上下文提供实体数据
        state_manager=None,  # Phase 3: 为审查上下文提供状态数据
        chapter_linter=None,  # P1: 章节 Lint 检查器
        diagnostics_agent=None,  # P1: 故事诊断 Agent
        word_count_controller=None,  # §10: 字数控制器
        volume_manager=None,  # P0: 卷管理器（自动归属卷）
    ):
        self.db = db_manager
        self.context_agent = context_agent
        self.data_agent = data_agent
        self.outline_generator = outline_generator
        self.llm_client = llm_client
        self.relationship_agent = relationship_agent
        self.orchestrator = orchestrator
        self.quality_agent = quality_agent
        self.genre_agent = genre_agent
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.chapter_linter = chapter_linter
        self.diagnostics_agent = diagnostics_agent
        self.word_count_controller = word_count_controller
        self.volume_manager = volume_manager

        # Phase 3: 注册管道定义
        if self.orchestrator:
            self._register_pipelines()

        logger.info("章节生成器初始化完成 (DAG 编排模式)")

    def _register_pipelines(self):
        """注册章节生成管道到编排器"""
        from app.core.pipeline_definitions import build_chapter_generation_pipeline
        pipeline = build_chapter_generation_pipeline(
            chapter_generator=self,
            context_agent=self.context_agent,
            data_agent=self.data_agent,
            llm_client=self.llm_client,
            relationship_agent=self.relationship_agent,
            quality_agent=self.quality_agent,
            genre_agent=self.genre_agent,
            entity_manager=self.entity_manager,
            state_manager=self.state_manager,
            chapter_linter=self.chapter_linter,
            diagnostics_agent=self.diagnostics_agent,
        )
        self.orchestrator.register("chapter_generation", pipeline)

    async def generate_chapter(
        self,
        project_id: str,
        chapter_number: int,
        outline_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        生成章节（DAG 编排模式）

        Args:
            project_id: 项目 ID
            chapter_number: 章节号
            outline_id: 大纲 ID（可选）

        Returns:
            章节数据 + 审查结果
        """
        try:
            logger.info(f"开始生成第 {chapter_number} 章 (DAG 编排)...")

            if self.orchestrator:
                # Phase 3: DAG 编排执行
                ctx = {
                    "project_id": project_id,
                    "chapter_number": chapter_number,
                    "outline_id": outline_id,
                }
                results = await self.orchestrator.execute("chapter_generation", ctx)
                aggregate = results.get("aggregate", {})
                timing = results.get("_timing", {})
                logger.info(
                    f"第 {chapter_number} 章生成完成 "
                    f"(总耗时 {timing.get('total', 0)}s, "
                    f"并行节省 {timing.get('parallel_saved', 0)}s)"
                )
                # 将 timing 信息附加到结果
                aggregate["_pipeline_timing"] = timing
                return aggregate
            else:
                # Fallback: 传统串行模式（无编排器时）
                return await self._generate_chapter_sequential(
                    project_id, chapter_number
                )

        except Exception as e:
            logger.error(f"生成章节失败: {e}")
            raise

    async def _generate_chapter_sequential(
        self,
        project_id: str,
        chapter_number: int,
    ) -> Dict[str, Any]:
        """传统串行生成（编排器不可用时的 fallback）"""
        logger.warning("使用传统串行模式生成章节")

        writing_brief = await self.context_agent.generate_writing_brief(
            project_id=project_id,
            chapter_number=chapter_number,
        )
        chapter_content = await self._generate_content(writing_brief)
        chapter_id = await self._save_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            title=writing_brief["task_brief"]["core_mission"]["goal"][:50],
            content=chapter_content,
        )
        extraction_result = await self.data_agent.process_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_content=chapter_content,
        )
        relationship_result = None
        if self.relationship_agent:
            relationship_result = await self.relationship_agent.process_chapter(
                project_id=project_id,
                chapter_id=chapter_id,
                chapter_number=chapter_number,
                chapter_content=chapter_content,
            )

        return {
            "chapter_id": chapter_id,
            "chapter_number": chapter_number,
            "word_count": len(chapter_content),
            "extraction_result": extraction_result,
            "relationship_result": relationship_result,
        }

    async def _generate_content(
        self,
        writing_brief: Dict[str, Any],
        min_words: int = 3000,
        max_words: int = 5000,
        word_budget: Any = None,
    ) -> str:
        """生成章节正文（§10 含字数控制）"""
        logger.info("调用 AI 生成章节正文...")

        prompt = self._build_generation_prompt(writing_brief, min_words, max_words, word_budget)

        try:
            response = await self.llm_client.chat(
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个专业的网络小说作家，擅长创作引人入胜的章节。"
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                temperature=0.9,  # 高温度，增加创意
                max_tokens=4000  # 约 3000-4000 字
            )

            content = response.strip()
            logger.info(f"章节生成完成: {len(content)} 字")

            return content

        except Exception as e:
            logger.error(f"AI 生成失败: {e}")
            raise

    def _build_generation_prompt(
        self,
        writing_brief: Dict[str, Any],
        min_words: int = 3000,
        max_words: int = 5000,
        word_budget: Any = None,
    ) -> str:
        """构建章节生成提示词（§10 含字数控制）"""
        task_brief = writing_brief["task_brief"]
        contract = writing_brief["writing_contract"]
        execution = writing_brief["execution_package"]

        # 提取关键信息
        core_mission = task_brief["core_mission"]
        characters = task_brief["characters"]
        scene = task_brief["scene_constraints"]
        previous_hook = task_brief["previous_chapter_hook"]

        # 构建人物信息
        char_info = "\n".join([
            f"- {c['name']}: {c['emotion_baseline']}, 当前状态: {c['current_state']}"
            for c in characters[:3]  # 只显示前3个主要人物
        ])

        # §11.3 角色状态冲突警告
        status_warnings = task_brief.get("character_status_warnings", {})
        status_warning_text = ""
        if status_warnings:
            unavailable = status_warnings.get("unavailable", [])
            limited = status_warnings.get("limited", [])
            if unavailable:
                status_warning_text += f"\n⚠️ 以下角色当前不可出场（已死亡/封印/失踪）: {', '.join(unavailable)}"
            if limited:
                status_warning_text += f"\n⚠️ 以下角色行动受限（受伤/被俘/闭关）: {', '.join(limited)}"

        # P0: 世界设定硬约束
        world_constraints = task_brief.get("world_constraints", {})
        world_constraint_text = ""
        if world_constraints.get("has_constraints"):
            hard_rules = world_constraints.get("hard_rules", [])
            power_ctx = world_constraints.get("power_system_context", "")
            if hard_rules:
                world_constraint_text += f"\n## 世界硬规则（绝对不可违反）\n{chr(10).join('- ' + r for r in hard_rules)}"
            if power_ctx:
                world_constraint_text += f"\n{power_ctx}"

        # P0: 硬约束检查结果
        constraint_checks = task_brief.get("constraint_checks", {})
        constraint_text = ""
        if constraint_checks:
            all_passed = constraint_checks.get("all_hard_passed", True)
            hard_checks = constraint_checks.get("hard", [])
            violated = [c for c in hard_checks if c.get("violated")]
            if violated:
                constraint_text = "\n## ⚠️ 以下硬约束未通过，请在创作中修复：\n"
                constraint_text += "\n".join(f"- {c['description']}" for c in violated)
            elif not all_passed:
                constraint_text = "\n## 所有硬约束已通过 ✓"

        return f"""
请根据以下创作任务书，写一个精彩的章节。

## 核心任务
- 目标: {core_mission['goal']}
- 阻力: {core_mission['obstacle']}
- 代价: {core_mission['cost']}
- 冲突: {core_mission['conflict_summary']}

## 出场人物
{char_info}

## 场景设定
- 地点: {scene['location']}
- 环境: {scene['environment']}
{status_warning_text}
{world_constraint_text}
{constraint_text}

## 接住上章
- 上章钩子: {previous_hook['last_hook']}
- 开头建议: {previous_hook['opening_suggestion']}

## 章节节拍
- 开场: {execution['beat_structure']['opening']}
- 发展: {execution['beat_structure']['development']}
- 反转: {execution['beat_structure']['reversal']}
- 结尾: {execution['beat_structure']['ending']}

## 写作要求
1. 字数: 严格控制在 {min_words}-{max_words} 字之间（{f'目标 {word_budget.suggested} 字，节奏密度: {word_budget.density}' if word_budget else f'建议 {(min_words + max_words) // 2} 字'}）
2. 风格: {task_brief['style_guide']['suggestion']}
3. 节奏: {contract['emotion_rhythm']}
4. 必须完成: {', '.join(core_mission['must_complete'])}
5. 绝对不能: {', '.join(core_mission['must_not_do'])}

## 禁止事项
{chr(10).join(['- ' + item for item in execution['forbidden'][:5]])}

## 追读力设计
- 钩子类型: {task_brief['reading_power']['hook_type']}
- 钩子强度: {task_brief['reading_power']['hook_strength']}
- 章末必须留下悬念

请开始创作，直接输出章节正文，不要包含任何说明或注释。
"""

    async def _resolve_volume_id(
        self,
        project_id: str,
        chapter_number: int,
    ) -> Optional[str]:
        """根据章节号查找匹配的卷ID"""
        if not self.volume_manager:
            return None
        try:
            return await self.volume_manager.find_volume_for_chapter(
                project_id, chapter_number
            )
        except Exception as e:
            logger.warning(f"解析卷归属失败（非致命）: {e}")
            return None

    async def _save_chapter(
        self,
        project_id: str,
        chapter_number: int,
        title: str,
        content: str
    ) -> str:
        """保存章节"""
        logger.info("保存章节到数据库和文件系统...")

        chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"

        # 创建项目目录
        project_dir = Path(f"./projects/{project_id}/chapters")
        project_dir.mkdir(parents=True, exist_ok=True)

        # 保存正文到文件
        file_path = project_dir / f"chapter_{chapter_number:04d}.md"
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(f"# {title}\n\n")
            f.write(content)

        # 查找匹配的卷
        volume_id = await self._resolve_volume_id(project_id, chapter_number)

        # 保存元数据到数据库
        with self.db.get_session() as session:
            chapter = Chapter(
                chapter_id=chapter_id,
                project_id=project_id,
                chapter_number=chapter_number,
                title=title,
                status="completed",
                word_count=len(content),
                file_path=str(file_path),
                volume_id=volume_id,
                created_at=datetime.now()
            )
            session.add(chapter)

        logger.info(f"章节已保存: {file_path} (卷: {volume_id or '未分配'})")

        return chapter_id

    async def get_chapter(self, chapter_id: str) -> Optional[Dict[str, Any]]:
        """获取章节"""
        with self.db.get_session() as session:
            chapter = session.query(Chapter).filter_by(chapter_id=chapter_id).first()

            if not chapter:
                return None

            # 读取正文
            content = ""
            if chapter.file_path and Path(chapter.file_path).exists():
                with open(chapter.file_path, "r", encoding="utf-8") as f:
                    content = f.read()

            return {
                "chapter_id": chapter.chapter_id,
                "project_id": chapter.project_id,
                "chapter_number": chapter.chapter_number,
                "title": chapter.title,
                "status": chapter.status,
                "word_count": chapter.word_count,
                "content": content,
                "created_at": chapter.created_at.isoformat()
            }

    async def list_chapters(self, project_id: str) -> List[Dict[str, Any]]:
        """获取项目的所有章节"""
        with self.db.get_session() as session:
            chapters = session.query(Chapter).filter_by(
                project_id=project_id
            ).order_by(Chapter.chapter_number).all()

            return [
                {
                    "chapter_id": c.chapter_id,
                    "chapter_number": c.chapter_number,
                    "title": c.title,
                    "status": c.status,
                    "word_count": c.word_count,
                    "created_at": c.created_at.isoformat()
                }
                for c in chapters
            ]

    async def create_chapter(
        self,
        project_id: str,
        chapter_number: int,
        title: str = "",
        content: str = ""
    ) -> Dict[str, Any]:
        """创建空章节（不含 AI 生成）"""
        chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"

        # 查找匹配的卷
        volume_id = await self._resolve_volume_id(project_id, chapter_number)

        with self.db.get_session() as session:
            chapter = Chapter(
                chapter_id=chapter_id,
                project_id=project_id,
                chapter_number=chapter_number,
                title=title or f"第{chapter_number}章",
                status="writing",
                word_count=len(content),
                volume_id=volume_id,
                file_path="",
                created_at=datetime.now()
            )
            session.add(chapter)

        # 如果有内容，保存到文件
        if content:
            data_dir = Path("data/chapters")
            data_dir.mkdir(parents=True, exist_ok=True)
            file_path = data_dir / f"{chapter_id}.txt"
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)
            with self.db.get_session() as session:
                ch = session.query(Chapter).filter_by(chapter_id=chapter_id).first()
                if ch:
                    ch.file_path = str(file_path)
                    ch.word_count = len(content)

        logger.info(f"章节已创建: {chapter_id}, 字数: {len(content)}")
        return {
            "chapter_id": chapter_id,
            "chapter_number": chapter_number,
            "title": title or f"第{chapter_number}章",
            "word_count": len(content)
        }

    async def update_chapter(
        self,
        chapter_id: str,
        content: str,
        title: Optional[str] = None
    ) -> Dict[str, Any]:
        """更新章节内容"""
        with self.db.get_session() as session:
            chapter = session.query(Chapter).filter_by(chapter_id=chapter_id).first()

            if not chapter:
                raise ValueError(f"章节不存在: {chapter_id}")

            # 更新标题
            if title:
                chapter.title = title

            # 更新字数
            chapter.word_count = len(content)

            # 保存内容到文件
            if not chapter.file_path:
                # 创建新文件路径
                data_dir = Path("data/chapters")
                data_dir.mkdir(parents=True, exist_ok=True)
                chapter.file_path = str(data_dir / f"{chapter_id}.txt")

            # 确保文件目录存在
            file_path = Path(chapter.file_path)
            file_path.parent.mkdir(parents=True, exist_ok=True)

            with open(chapter.file_path, "w", encoding="utf-8") as f:
                f.write(content)

            session.commit()

            logger.info(f"章节更新成功: {chapter_id}, 字数: {chapter.word_count}")

            return {
                "chapter_id": chapter.chapter_id,
                "title": chapter.title,
                "word_count": chapter.word_count
            }

    async def get_chapter_by_number(
        self, project_id: str, chapter_number: int
    ) -> Optional[Dict[str, Any]]:
        """按章节号查找章节"""
        with self.db.get_session() as session:
            chapter = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            if not chapter:
                return None
            content = ""
            if chapter.file_path and Path(chapter.file_path).exists():
                with open(chapter.file_path, "r", encoding="utf-8") as f:
                    content = f.read()
            return {
                "chapter_id": chapter.chapter_id,
                "project_id": chapter.project_id,
                "chapter_number": chapter.chapter_number,
                "title": chapter.title,
                "status": chapter.status,
                "word_count": chapter.word_count,
                "volume_id": chapter.volume_id,
                "content": content,
                "created_at": chapter.created_at.isoformat() if chapter.created_at else None,
            }

    async def delete_chapter(self, chapter_id: str) -> bool:
        """删除章节"""
        with self.db.get_session() as session:
            chapter = session.query(Chapter).filter_by(chapter_id=chapter_id).first()
            if not chapter:
                return False
            # 删除内容文件
            if chapter.file_path:
                file_path = Path(chapter.file_path)
                if file_path.exists():
                    file_path.unlink()
            session.delete(chapter)
            session.commit()
            return True

    async def reorder_chapters(self, project_id: str, chapter_order: List[int]) -> None:
        """重排章节顺序（chapter_order 为新的 chapter_number 列表，按顺序对应现有章节）"""
        with self.db.get_session() as session:
            existing = (
                session.query(Chapter)
                .filter_by(project_id=project_id)
                .order_by(Chapter.chapter_number)
                .all()
            )
            if len(chapter_order) != len(existing):
                raise ValueError(
                    f"章节数量不匹配: 传入 {len(chapter_order)} 个序号，数据库有 {len(existing)} 个章节"
                )
            for chapter, new_number in zip(existing, chapter_order):
                chapter.chapter_number = new_number
            session.commit()
