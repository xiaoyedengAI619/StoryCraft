"""
章节生成器（Chapter Generator）
负责生成章节正文，通过 DAG 编排引擎调度子任务
"""

import os
import uuid
from typing import Optional, Dict, Any, List
from datetime import datetime
from pathlib import Path
from loguru import logger

from app.db import DatabaseManager, Chapter
from app.core.word_count import count_words
from app.db.models import ChapterVersion
from app.services.context_agent import ContextAgent
from app.services.data_agent import DataAgent
from app.llm.llm_client import LLMClient


class ChapterGenerator:
    """章节生成器（DAG 编排）"""

    @staticmethod
    def _render_chapter(title: str, content: str, previous_title: str = "") -> tuple[str, str]:
        """文件统一为标题加正文；仅剥离与章节标题一致的文件头，保留正文内标题。"""
        body = content.replace("\r\n", "\n")
        for candidate in (title, previous_title):
            prefix = f"# {candidate}\n\n"
            if candidate and body.startswith(prefix):
                body = body[len(prefix):]
                break
        return f"# {title}\n\n{body}", body

    def __init__(
        self,
        db_manager: DatabaseManager,
        context_agent: ContextAgent,
        data_agent: DataAgent,
        llm_client: LLMClient,
        relationship_agent=None,  # Phase 2: 可选注入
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
        self.llm_client = llm_client
        self.relationship_agent = relationship_agent
        self.quality_agent = quality_agent
        self.genre_agent = genre_agent
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.chapter_linter = chapter_linter
        self.diagnostics_agent = diagnostics_agent
        self.word_count_controller = word_count_controller
        self.volume_manager = volume_manager

        logger.info("章节生成器初始化完成")
# ── DEAD CODE (replaced by stream route) ──
# DEAD_CODE: )

# DEAD_CODE:     async def generate_chapter(
# DEAD_CODE:         self,
# DEAD_CODE:         project_id: str,
# DEAD_CODE:         chapter_number: int,
# DEAD_CODE:         outline_id: Optional[str] = None
# DEAD_CODE:     ) -> Dict[str, Any]:
# DEAD_CODE:         """
# DEAD_CODE:         生成章节（DAG 编排模式）

# DEAD_CODE:         Args:
# DEAD_CODE:             project_id: 项目 ID
# DEAD_CODE:             chapter_number: 章节号
# DEAD_CODE:             outline_id: 大纲 ID（可选）

# DEAD_CODE:         Returns:
# DEAD_CODE:             章节数据 + 审查结果
# DEAD_CODE:         """
# DEAD_CODE:         try:
# DEAD_CODE:             logger.info(f"开始生成第 {chapter_number} 章 (DAG 编排)...")

# DEAD_CODE:             return await self._generate_chapter_sequential(
# DEAD_CODE:                 project_id, chapter_number
# DEAD_CODE:             )

# DEAD_CODE:         except Exception as e:
# DEAD_CODE:             logger.error(f"生成章节失败: {e}")
# DEAD_CODE:             raise

# DEAD_CODE:     async def _generate_chapter_sequential(
# DEAD_CODE:         self,
# DEAD_CODE:         project_id: str,
# DEAD_CODE:         chapter_number: int,
# DEAD_CODE:     ) -> Dict[str, Any]:
# DEAD_CODE:         """传统串行生成（编排器不可用时的 fallback）"""
# DEAD_CODE:         logger.warning("使用传统串行模式生成章节")

# DEAD_CODE:         writing_brief = await self.context_agent.generate_writing_brief(
# DEAD_CODE:             project_id=project_id,
# DEAD_CODE:             chapter_number=chapter_number,
# DEAD_CODE:         )
# DEAD_CODE:         chapter_content = await self._generate_content(writing_brief)
# DEAD_CODE:         chapter_id = await self._save_chapter(
# DEAD_CODE:             project_id=project_id,
# DEAD_CODE:             chapter_number=chapter_number,
# DEAD_CODE:             title=writing_brief["task_brief"]["core_mission"]["goal"][:50],
# DEAD_CODE:             content=chapter_content,
# DEAD_CODE:         )
# DEAD_CODE:         extraction_result = await self.data_agent.process_chapter(
# DEAD_CODE:             project_id=project_id,
# DEAD_CODE:             chapter_number=chapter_number,
# DEAD_CODE:             chapter_content=chapter_content,
# DEAD_CODE:         )
# DEAD_CODE:         relationship_result = None
# DEAD_CODE:         if self.relationship_agent:
# DEAD_CODE:             relationship_result = await self.relationship_agent.process_chapter(
# DEAD_CODE:                 project_id=project_id,
# DEAD_CODE:                 chapter_id=chapter_id,
# DEAD_CODE:                 chapter_number=chapter_number,
# DEAD_CODE:                 chapter_content=chapter_content,
# DEAD_CODE:             )

# DEAD_CODE:         return {
# DEAD_CODE:             "chapter_id": chapter_id,
# DEAD_CODE:             "chapter_number": chapter_number,
# DEAD_CODE:             "word_count": len(chapter_content),
# DEAD_CODE:             "extraction_result": extraction_result,
# DEAD_CODE:             "relationship_result": relationship_result,
# DEAD_CODE:         }

# DEAD_CODE:     async def _generate_content(
# DEAD_CODE:         self,
# DEAD_CODE:         writing_brief: Dict[str, Any],
# DEAD_CODE:         min_words: int = 3000,
# DEAD_CODE:         max_words: int = 5000,
# DEAD_CODE:         word_budget: Any = None,
# DEAD_CODE:     ) -> str:
# DEAD_CODE:         """生成章节正文（§10 含字数控制）"""
# DEAD_CODE:         logger.info("调用 AI 生成章节正文...")

# DEAD_CODE:         prompt = self._build_generation_prompt(writing_brief, min_words, max_words, word_budget)

# DEAD_CODE:         try:
# DEAD_CODE:             response = await self.llm_client.chat(
# DEAD_CODE:                 messages=[
# DEAD_CODE:                     {
# DEAD_CODE:                         "role": "system",
# DEAD_CODE:                         "content": "你是一个专业的网络小说作家，擅长创作引人入胜的章节。"
# DEAD_CODE:                     },
# DEAD_CODE:                     {
# DEAD_CODE:                         "role": "user",
# DEAD_CODE:                         "content": prompt
# DEAD_CODE:                     }
# DEAD_CODE:                 ],
# DEAD_CODE:                 temperature=0.9,  # 高温度，增加创意
# DEAD_CODE:                 max_tokens=4000  # 约 3000-4000 字
# DEAD_CODE:             )

# DEAD_CODE:             content = response.strip()
# DEAD_CODE:             logger.info(f"章节生成完成: {len(content)} 字")

# DEAD_CODE:             return content

# DEAD_CODE:         except Exception as e:
# DEAD_CODE:             logger.error(f"AI 生成失败: {e}")
# DEAD_CODE:             raise

# DEAD_CODE:     def _build_generation_prompt(
# DEAD_CODE:         self,
# DEAD_CODE:         writing_brief: Dict[str, Any],
# DEAD_CODE:         min_words: int = 3000,
# DEAD_CODE:         max_words: int = 5000,
# DEAD_CODE:         word_budget: Any = None,
# DEAD_CODE:     ) -> str:
# DEAD_CODE:         """构建章节生成提示词（§10 含字数控制）"""
# DEAD_CODE:         task_brief = writing_brief["task_brief"]
# DEAD_CODE:         contract = writing_brief["writing_contract"]
# DEAD_CODE:         execution = writing_brief["execution_package"]

        # 提取关键信息
# DEAD_CODE:         core_mission = task_brief["core_mission"]
# DEAD_CODE:         characters = task_brief["characters"]
# DEAD_CODE:         scene = task_brief["scene_constraints"]
# DEAD_CODE:         previous_hook = task_brief["previous_chapter_hook"]

        # 构建人物信息
# DEAD_CODE:         char_info = "\n".join([
# DEAD_CODE:             f"- {c['name']}: {c['emotion_baseline']}, 当前状态: {c['current_state']}"
# DEAD_CODE:             for c in characters[:3]  # 只显示前3个主要人物
# DEAD_CODE:         ])

        # §11.3 角色状态冲突警告
# DEAD_CODE:         status_warnings = task_brief.get("character_status_warnings", {})
# DEAD_CODE:         status_warning_text = ""
# DEAD_CODE:         if status_warnings:
# DEAD_CODE:             unavailable = status_warnings.get("unavailable", [])
# DEAD_CODE:             limited = status_warnings.get("limited", [])
# DEAD_CODE:             if unavailable:
# DEAD_CODE:                 status_warning_text += f"\n⚠️ 以下角色当前不可出场（已死亡/封印/失踪）: {', '.join(unavailable)}"
# DEAD_CODE:             if limited:
# DEAD_CODE:                 status_warning_text += f"\n⚠️ 以下角色行动受限（受伤/被俘/闭关）: {', '.join(limited)}"

        # P0: 世界设定硬约束
# DEAD_CODE:         world_constraints = task_brief.get("world_constraints", {})
# DEAD_CODE:         world_constraint_text = ""
# DEAD_CODE:         if world_constraints.get("has_constraints"):
# DEAD_CODE:             hard_rules = world_constraints.get("hard_rules", [])
# DEAD_CODE:             power_ctx = world_constraints.get("power_system_context", "")
# DEAD_CODE:             if hard_rules:
# DEAD_CODE:                 world_constraint_text += f"\n## 世界硬规则（绝对不可违反）\n{chr(10).join('- ' + r for r in hard_rules)}"
# DEAD_CODE:             if power_ctx:
# DEAD_CODE:                 world_constraint_text += f"\n{power_ctx}"

        # P0: 硬约束检查结果
# DEAD_CODE:         constraint_checks = task_brief.get("constraint_checks", {})
# DEAD_CODE:         constraint_text = ""
# DEAD_CODE:         if constraint_checks:
# DEAD_CODE:             all_passed = constraint_checks.get("all_hard_passed", True)
# DEAD_CODE:             hard_checks = constraint_checks.get("hard", [])
# DEAD_CODE:             violated = [c for c in hard_checks if c.get("violated")]
# DEAD_CODE:             if violated:
# DEAD_CODE:                 constraint_text = "\n## ⚠️ 以下硬约束未通过，请在创作中修复：\n"
# DEAD_CODE:                 constraint_text += "\n".join(f"- {c['description']}" for c in violated)
# DEAD_CODE:             elif not all_passed:
# DEAD_CODE:                 constraint_text = "\n## 所有硬约束已通过 ✓"

# DEAD_CODE:         return f"""
# DEAD_CODE: 请根据以下创作任务书，写一个精彩的章节。

## 核心任务
# DEAD_CODE: - 目标: {core_mission['goal']}
# DEAD_CODE: - 阻力: {core_mission['obstacle']}
# DEAD_CODE: - 代价: {core_mission['cost']}
# DEAD_CODE: - 冲突: {core_mission['conflict_summary']}

## 出场人物
# DEAD_CODE: {char_info}

## 场景设定
# DEAD_CODE: - 地点: {scene['location']}
# DEAD_CODE: - 环境: {scene['environment']}
# DEAD_CODE: {status_warning_text}
# DEAD_CODE: {world_constraint_text}
# DEAD_CODE: {constraint_text}

## 接住上章
# DEAD_CODE: - 上章钩子: {previous_hook['last_hook']}
# DEAD_CODE: - 开头建议: {previous_hook['opening_suggestion']}

## 章节节拍
# DEAD_CODE: - 开场: {execution['beat_structure']['opening']}
# DEAD_CODE: - 发展: {execution['beat_structure']['development']}
# DEAD_CODE: - 反转: {execution['beat_structure']['reversal']}
# DEAD_CODE: - 结尾: {execution['beat_structure']['ending']}

## 写作要求
# DEAD_CODE: 1. 字数: 严格控制在 {min_words}-{max_words} 字之间（{f'目标 {word_budget.suggested} 字，节奏密度: {word_budget.density}' if word_budget else f'建议 {(min_words + max_words) // 2} 字'}）
# DEAD_CODE: 2. 风格: {task_brief['style_guide']['suggestion']}
# DEAD_CODE: 3. 节奏: {contract['emotion_rhythm']}
# DEAD_CODE: 4. 必须完成: {', '.join(core_mission['must_complete'])}
# DEAD_CODE: 5. 绝对不能: {', '.join(core_mission['must_not_do'])}

## 禁止事项
# DEAD_CODE: {chr(10).join(['- ' + item for item in execution['forbidden'][:5]])}

## 追读力设计
# DEAD_CODE: - 钩子类型: {task_brief['reading_power']['hook_type']}
# DEAD_CODE: - 钩子强度: {task_brief['reading_power']['hook_strength']}
# DEAD_CODE: - 章末必须留下悬念

# DEAD_CODE: 请开始创作，直接输出章节正文，不要包含任何说明或注释。
# DEAD_CODE: """

# ── END DEAD CODE ──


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

    def _snapshot_previous_content(self, project_id: str, chapter_number: int, previous_text: str) -> None:
        """把被覆盖前的正文存成一个版本（独立事务，先落盘再覆盖文件）。

        失败只记日志不阻断保存：宁可这次没有快照，也不能让用户的保存整个失败；
        但会明确报错到日志，便于发现"版本链断了"。
        """
        try:
            with self.db.get_session() as session:
                chapter = (
                    session.query(Chapter)
                    .filter_by(project_id=project_id, chapter_number=chapter_number)
                    .first()
                )
                if chapter is None:
                    return
                latest = (
                    session.query(ChapterVersion)
                    .filter_by(chapter_id=chapter.chapter_id)
                    .order_by(ChapterVersion.version_number.desc())
                    .first()
                )
                session.add(ChapterVersion(
                    version_id=f"ver_{uuid.uuid4().hex[:8]}",
                    chapter_id=chapter.chapter_id,
                    project_id=project_id,
                    chapter_number=chapter_number,
                    version_number=(latest.version_number + 1) if latest else 1,
                    content=previous_text,
                    word_count=count_words(previous_text),
                    change_summary="覆盖保存前的自动快照",
                    created_at=datetime.now(),
                ))
            logger.info(f"[upsert_chapter] 已为第 {chapter_number} 章留存覆盖前快照")
        except Exception as e:
            logger.error(f"[upsert_chapter] 覆盖前快照失败（保存继续）: {e}")

    async def upsert_chapter(
        self,
        project_id: str,
        chapter_number: int,
        title: str,
        content: str,
        chapter_outline: str = None,
        status: str = "completed",
    ) -> str:
        """统一的章节保存入口：已存在则更新，不存在则新建。
        
        所有路径（流式、Agent 工具、API）都通过此方法保存。
        """
        logger.info(f"[upsert_chapter] 保存第{chapter_number}章...")

        chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"

        # ── 正文落盘顺序与快照 ──
        # Chapter 表没有 content 列：正文**只存在 .md 文件**里。原实现直接覆盖文件、
        # 之前不写快照，于是"改一次旧稿永久消失"；写入过程中崩溃还会留下半截章节。
        # 现在：① 覆盖前把旧正文存成版本（独立事务，先落盘）→ ② 临时文件 + 原子替换 → ③ 更新元数据。
        project_dir = Path(f"./projects/{project_id}/chapters")
        project_dir.mkdir(parents=True, exist_ok=True)
        file_path = project_dir / f"chapter_{chapter_number:04d}.md"
        rendered, content = self._render_chapter(title, content)

        previous_text = ""
        if file_path.exists():
            try:
                previous_text = file_path.read_text(encoding="utf-8")
            except Exception as e:
                logger.warning(f"[upsert_chapter] 读取旧正文失败（跳过快照）: {e}")
        content_changed = previous_text.strip() != rendered.strip()

        if previous_text and content_changed:
            self._snapshot_previous_content(project_id, chapter_number, previous_text)

        tmp_path = file_path.with_name(f"{file_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp_path.write_text(rendered, encoding="utf-8")
            os.replace(tmp_path, file_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()

        # 查找匹配的卷
        volume_id = await self._resolve_volume_id(project_id, chapter_number)

        # 保存/更新数据库
        with self.db.get_session() as session:
            existing = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            if existing:
                existing.title = title
                existing.status = status
                existing.word_count = count_words(content)
                existing.file_path = str(file_path)
                existing.volume_id = volume_id
                if chapter_outline is not None:
                    existing.chapter_outline = chapter_outline
                chapter_id = existing.chapter_id
            else:
                chapter = Chapter(
                    chapter_id=chapter_id,
                    project_id=project_id,
                    chapter_number=chapter_number,
                    title=title,
                    status=status,
                    word_count=count_words(content),
                    file_path=str(file_path),
                    volume_id=volume_id,
                    chapter_outline=chapter_outline,
                    created_at=datetime.now()
                )
                session.add(chapter)

        logger.info(f"[upsert_chapter] 第{chapter_number}章{'更新' if existing else '保存'}: {file_path}")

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
        """创建新章节——已存在则直接返回（幂等）"""
        with self.db.get_session() as session:
            existing = session.query(Chapter).filter_by(
                project_id=project_id, chapter_number=chapter_number
            ).first()
            if existing:
                return {
                    "chapter_id": existing.chapter_id,
                    "chapter_number": existing.chapter_number,
                    "title": existing.title,
                    "word_count": existing.word_count or 0,
                    "status": existing.status,
                }

        chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"
        volume_id = await self._resolve_volume_id(project_id, chapter_number)

        with self.db.get_session() as session:
            chapter = Chapter(
                chapter_id=chapter_id,
                project_id=project_id,
                chapter_number=chapter_number,
                title=title or f"第{chapter_number}章",
                status="writing",
                word_count=count_words(content),
                volume_id=volume_id,
                file_path="",
                created_at=datetime.now()
            )
            session.add(chapter)

        if content:
            project_dir = Path(f"./projects/{project_id}/chapters")
            project_dir.mkdir(parents=True, exist_ok=True)
            file_path = project_dir / f"chapter_{chapter_number:04d}.md"
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(f"# {title or f'第{chapter_number}章'}\n\n")
                f.write(content)
            with self.db.get_session() as session:
                ch = session.query(Chapter).filter_by(chapter_id=chapter_id).first()
                if ch:
                    ch.file_path = str(file_path)
                    ch.word_count = count_words(content)

        logger.info(f"章节已创建: {chapter_id}, 字数: {count_words(content)}")
        return {
            "chapter_id": chapter_id,
            "chapter_number": chapter_number,
            "title": title or f"第{chapter_number}章",
            "word_count": count_words(content)
        }

    async def update_chapter(
        self,
        chapter_id: str,
        content: str,
        title: Optional[str] = None,
        chapter_outline: Optional[str] = None,
        expected_revision: Optional[str] = None,
    ) -> Dict[str, Any]:
        """更新章节内容（content 为空字符串则仅更新元数据）"""
        with self.db.get_session() as session:
            chapter = session.query(Chapter).filter_by(chapter_id=chapter_id).first()

            if not chapter:
                raise ValueError(f"章节不存在: {chapter_id}")

            if expected_revision is not None:
                from app.core.read_budget import chapter_revision

                current_path = Path(chapter.file_path) if chapter.file_path else None
                current_text = current_path.read_text(encoding="utf-8") if current_path and current_path.exists() else ""
                if chapter_revision(current_text) != expected_revision:
                    raise ValueError("章节已被修改，请重新读取正文后再提交，未覆盖当前内容")

            updated_content = False
            previous_title = chapter.title
            # 更新标题
            if title:
                chapter.title = title

            # 更新章纲
            if chapter_outline is not None:
                chapter.chapter_outline = chapter_outline

            # 更新正文内容
            if content:
                rendered, content = self._render_chapter(
                    chapter.title or f"第{chapter.chapter_number}章", content, previous_title
                )
                chapter.word_count = count_words(content)
                updated_content = True

                if not chapter.file_path:
                    project_dir = Path(f"./projects/{chapter.project_id}/chapters")
                    project_dir.mkdir(parents=True, exist_ok=True)
                    chapter.file_path = str(project_dir / f"chapter_{chapter.chapter_number:04d}.md")

                file_path = Path(chapter.file_path)
                file_path.parent.mkdir(parents=True, exist_ok=True)
                previous_text = ""
                if file_path.exists():
                    previous_text = file_path.read_text(encoding="utf-8")

                # 同一输入无论来自编辑器还是生成器，都落为同一种 Markdown 格式。
                content_changed = previous_text != rendered
                if content_changed:
                    if previous_text:
                        self._snapshot_previous_content(
                            chapter.project_id, chapter.chapter_number, previous_text
                        )
                    tmp_path = file_path.with_name(
                        f"{file_path.name}.{uuid.uuid4().hex}.tmp"
                    )
                    try:
                        tmp_path.write_text(rendered, encoding="utf-8")
                        os.replace(tmp_path, file_path)
                    finally:
                        if tmp_path.exists():
                            tmp_path.unlink()

            session.commit()

            if updated_content:
                logger.info(f"章节更新成功: {chapter_id}, 字数: {chapter.word_count}")
            else:
                logger.info(f"章节元数据更新: {chapter_id} (未变更正文)")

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
                "chapter_outline": chapter.chapter_outline,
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

    async def list_versions(self, project_id: str, chapter_number: int) -> List[Dict[str, Any]]:
        """列出某章的历史版本（新的在前）。用于"和哪一版对比"。"""
        with self.db.get_session() as session:
            rows = (
                session.query(ChapterVersion)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .order_by(ChapterVersion.version_number.desc())
                .all()
            )
            return [
                {
                    "version_number": r.version_number,
                    "word_count": r.word_count,
                    "change_summary": r.change_summary or "",
                    "created_at": str(r.created_at) if r.created_at else "",
                    "chars": len(r.content or ""),
                }
                for r in rows
            ]

    async def get_version_content(
        self, project_id: str, chapter_number: int, version_number: int
    ) -> str:
        """取某个历史版本的正文；版本不存在时抛 ValueError（调用方转成明确提示）。"""
        with self.db.get_session() as session:
            row = (
                session.query(ChapterVersion)
                .filter_by(project_id=project_id, chapter_number=chapter_number,
                           version_number=version_number)
                .first()
            )
            if row is None:
                raise ValueError(f"第 {chapter_number} 章没有 v{version_number} 版本")
            return row.content or ""

    async def rollback_chapter(
        self, project_id: str, chapter_number: int, reason: str = "",
        version_number: int | None = None,
    ) -> Dict[str, Any]:
        """回退章节内容。

        两种模式：
        - `version_number=None`（默认，旧行为）：回退到**最新**版本，并把状态置为 draft；
        - 指定 `version_number`：恢复**指定版本**的内容（用于"找回被误覆盖的正文"）。

        为什么需要指定版本：事故里第 1 章被截断后，最新版本恰恰是**截断稿**，
        默认回退只会把截断稿再写一遍。要找回归原文，必须能挑版本。
        指定版本时**保留章节当前状态**：用户是在找回内容，不是在标记"这章要重写"。
        """
        from pathlib import Path as PathLib

        with self.db.get_session() as session:
            chapter = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            if not chapter:
                raise ValueError(f"第 {chapter_number} 章不存在")

            # 查找版本记录
            versions = (
                session.query(ChapterVersion)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .order_by(ChapterVersion.version_number.desc())
                .all()
            )
            latest_version = versions[0] if versions else None

            target_version = latest_version
            if version_number is not None:
                target_version = next(
                    (v for v in versions if v.version_number == version_number), None
                )
                if target_version is None:
                    available = "、".join(f"v{v.version_number}({v.word_count}字)" for v in reversed(versions))
                    raise ValueError(
                        f"第 {chapter_number} 章没有 v{version_number} 版本。"
                        f"现有版本: {available or '无'}"
                    )

            current_content = ""
            if chapter.file_path and PathLib(chapter.file_path).exists():
                current_content = PathLib(chapter.file_path).read_text(encoding="utf-8")

            # 保存当前内容为新版本（防止误回退）
            next_version = (latest_version.version_number + 1) if latest_version else 1
            version_record = ChapterVersion(
                version_id=f"ver_{uuid.uuid4().hex[:8]}",
                chapter_id=chapter.chapter_id,
                project_id=project_id,
                chapter_number=chapter_number,
                version_number=next_version,
                content=current_content,
                word_count=count_words(current_content),
                change_summary=f"[回退前备份] {reason}" if reason else "[回退前备份]",
            )
            session.add(version_record)

            if target_version:
                restored_content = target_version.content or ""
                if chapter.file_path:
                    path = PathLib(chapter.file_path)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(restored_content, encoding="utf-8")
                chapter.word_count = count_words(restored_content)
                if version_number is None:
                    chapter.status = "draft"
                session.commit()
                logger.info(
                    f"章节已回退到 v{target_version.version_number}: "
                    f"ch{chapter_number}, 字数={count_words(restored_content)}, "
                    f"备份为 v{next_version}"
                )
                return {
                    "chapter_id": chapter.chapter_id,
                    "chapter_number": chapter_number,
                    "rollback_to_version": target_version.version_number,
                    "word_count": count_words(restored_content),
                    "status": chapter.status,
                    "backup_version": next_version,
                    "reason": reason,
                }
            else:
                # 无历史版本，清空内容
                if chapter.file_path:
                    path = PathLib(chapter.file_path)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("", encoding="utf-8")
                chapter.word_count = 0
                chapter.status = "draft"
                session.commit()
                logger.info(f"章节已清空（无历史版本）: ch{chapter_number}")
                return {
                    "chapter_id": chapter.chapter_id,
                    "chapter_number": chapter_number,
                    "rollback_to_version": 0,
                    "word_count": 0,
                    "reason": reason,
                }
