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
from app.core.read_budget import chapter_revision, outline_revision
from app.core.word_count import count_words
from app.db.models import ChapterVersion, DeletedChapter, PendingChapterIndex
from app.services.chapter_store import ConcurrentWriteConflict
from app.services.context_agent import ContextAgent
from app.services.data_agent import DataAgent
from app.services.chapter_store import ChapterStore, StaleRevisionError
from app.llm.llm_client import LLMClient


def _title_from_content(content: str) -> str:
    """从正文首行 `# 标题` 里取标题（恢复章节时用来补标题）。"""
    first = (content or "").split("\n", 1)[0].strip()
    return first[2:].strip() if first.startswith("# ") else ""


def resolve_chapter_id(db_manager, project_id: str, chapter_number: int) -> str:
    """按"项目 + 章号"取**真实**的 chapter_id；找不到返回空串。

    为什么需要它：下游（关系事件、状态变更、场景）都按 chapter_id 关联章节，
    而历史上有些入口是**把 ID 拼出来的**（`chapter_{n}`、`{project_id}_ch{n}`），
    真实 ID 是 `chapter_ab12cd34` / `chap_xxxxxx` 这种随机串——拼出来的 ID 永远关联不上，
    于是那些记录悄悄成了孤儿（Codex 2026-09 P2 #16）。
    宁可显式报"找不到这一章"，也不要写一条指向不存在章节的记录。
    """
    if not db_manager or not project_id or not chapter_number:
        return ""
    try:
        with db_manager.get_session() as session:
            row = (
                session.query(Chapter.chapter_id)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            return row[0] if row else ""
    except Exception as e:  # noqa: BLE001 - 查不到就当没有，调用方按空串处理
        logger.warning(f"解析章节 ID 失败: project={project_id} ch={chapter_number} ({e})")
        return ""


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

    async def upsert_chapter(
        self,
        project_id: str,
        chapter_number: int,
        title: str,
        content: str,
        chapter_outline: str = None,
        status: str = "completed",
        expected_revision: Optional[str] = None,
        expected_chapter_id: Optional[str] = None,
        expect_new: bool = False,
    ) -> str:
        """统一的章节保存入口：已存在则更新，不存在则新建。

        所有路径（流式、Agent 工具、API）都通过此方法保存。
        正文落盘、版本记录与指针切换全部交给 `ChapterStore`（唯一写入口）：
        先落不可变版本文件，再在同一个事务里更新指针，提交失败时当前正文一字不变。

        `expected_chapter_id` / `expected_revision` / `expect_new` 是**落库那一刻**的基准
        再校验，不是"写前检查一次"：调用方从"读取"到"保存"之间隔着一段真实时间（流式生成
        是几分钟），编辑器或 AI 完全可能在这期间动过这一章。检查与写入在**同一个事务**里、
        正文落盘**之前**，不通过就抛 `StaleRevisionError`，一个字节都不写。

        - `expected_chapter_id`：读取时拿到的**稳定章节 ID**。只比正文指纹挡不住
          "删掉旧章 + 同章号、同内容重建"——那一章不是调用方读的那一章，写进去就是
          把结果落进另一个 chapter_id（版本链、审查、实体归属全跟着错）；
        - `expected_revision`：读取时拿到的正文指纹（`revision`）。对不上、或章节在期间
          被删掉，都拒绝写入；
        - `expect_new=True`：调用方读到的是"这一章还不存在"，落库时若已被创建则拒绝。
        """
        logger.info(f"[upsert_chapter] 保存第{chapter_number}章...")

        rendered, _body = self._render_chapter(title, content)

        # 查找匹配的卷
        volume_id = await self._resolve_volume_id(project_id, chapter_number)

        # 保存/更新数据库（正文由 ChapterStore 在同一事务里落盘）
        with self.db.get_session() as session:
            existing = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )

            if expect_new and existing is not None:
                raise StaleRevisionError(
                    f"第 {chapter_number} 章在你的操作期间已经被创建"
                    f"（你读取到的状态是「这一章还不存在」），本次内容没有写入。"
                    "请重新加载这一章，确认要保留哪一版再保存。"
                )

            # 身份校验放在指纹前面：指纹是**内容哈希**，"同章号 + 同内容重建"的一章
            # 指纹完全一致，只比指纹会放行并写进新 chapter_id（Codex 2026-09 P1）。
            if expected_chapter_id is not None:
                if existing is None or existing.chapter_id != expected_chapter_id:
                    now_id = existing.chapter_id if existing is not None else "这一章已经被删除"
                    raise StaleRevisionError(
                        f"第 {chapter_number} 章已经不是你看的那一章了"
                        f"（它在你操作期间被删除/重建：当前是 {now_id}，你基于 {expected_chapter_id}），"
                        "本次内容没有写入。请重新加载这一章，确认要保留哪一版再保存。"
                    )

            if expected_revision is not None:
                if existing is None:
                    raise StaleRevisionError(
                        f"第 {chapter_number} 章在你的操作期间被删除，本次内容没有写入"
                        "（已删章节的内容仍可找回，请先用回收站确认）。"
                    )
                current_text = ChapterStore.current_content(existing)
                current_rev = chapter_revision(current_text)
                if current_rev != expected_revision:
                    raise StaleRevisionError(
                        f"第 {chapter_number} 章在你的操作期间被改过"
                        f"（当前指纹 {current_rev[:12]}…，你基于 {str(expected_revision)[:12]}…），"
                        "本次内容没有写入。请重新加载这一章，确认要保留哪一版再保存。"
                    )

            if existing:
                chapter = existing
                chapter.title = title
                chapter.status = status
                chapter.volume_id = volume_id
                if chapter_outline is not None:
                    chapter.chapter_outline = chapter_outline
                chapter_id = existing.chapter_id
            else:
                chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"
                chapter = Chapter(
                    chapter_id=chapter_id,
                    project_id=project_id,
                    chapter_number=chapter_number,
                    title=title,
                    status=status,
                    word_count=0,
                    file_path="",
                    volume_id=volume_id,
                    chapter_outline=chapter_outline,
                    created_at=datetime.now()
                )
                session.add(chapter)

            outcome = ChapterStore.write(
                session, chapter, rendered, summary=f"保存第 {chapter_number} 章"
            )
            is_update = existing is not None

        logger.info(
            f"[upsert_chapter] 第{chapter_number}章{'更新' if is_update else '保存'}完成: "
            f"v{outcome.version_number or '未变更'} {outcome.file_path}"
        )

        return chapter_id

    async def get_chapter(self, chapter_id: str) -> Optional[Dict[str, Any]]:
        """获取章节（带 `revision`：保存时必须原样回传，见 update_chapter）"""
        with self.db.get_session() as session:
            chapter = session.query(Chapter).filter_by(chapter_id=chapter_id).first()

            if not chapter:
                return None

            content = ChapterStore.current_content(chapter)

            return {
                "chapter_id": chapter.chapter_id,
                "project_id": chapter.project_id,
                "chapter_number": chapter.chapter_number,
                "title": chapter.title,
                "status": chapter.status,
                "word_count": chapter.word_count,
                "content": content,
                # 读-改-写的基准：客户端保存时带回来，过期就会被拒绝（409）
                "revision": chapter_revision(content),
                # 与按章号的读取接口保持一致：编辑器/章纲视图都要能拿到它
                "chapter_outline": chapter.chapter_outline,
                "outline_revision": outline_revision(chapter.chapter_outline),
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
        rendered = ""
        if content:
            rendered, _body = self._render_chapter(
                title or f"第{chapter_number}章", content
            )

        with self.db.get_session() as session:
            chapter = Chapter(
                chapter_id=chapter_id,
                project_id=project_id,
                chapter_number=chapter_number,
                title=title or f"第{chapter_number}章",
                status="writing",
                word_count=0,
                volume_id=volume_id,
                file_path="",
                created_at=datetime.now()
            )
            session.add(chapter)
            # 建章时的正文也走同一条写入路径（旧实现是 open(w) 截断写：写一半崩了就留半截）
            if rendered:
                ChapterStore.write(
                    session, chapter, rendered, summary=f"创建第 {chapter_number} 章"
                )

        logger.info(f"章节已创建: {chapter_id}, 字数: {count_words(content)}")
        return {
            "chapter_id": chapter_id,
            "chapter_number": chapter_number,
            "title": title or f"第{chapter_number}章",
            "word_count": count_words(rendered) if rendered else 0
        }

    async def update_chapter(
        self,
        chapter_id: str,
        content: str,
        title: Optional[str] = None,
        chapter_outline: Optional[str] = None,
        expected_revision: Optional[str] = None,
        clear_content: bool = False,
        expected_outline_revision: Optional[str] = None,
    ) -> Dict[str, Any]:
        """更新章节内容（`content` 为空且 `clear_content=False` 时只改元数据）。

        正文写入统一走 `ChapterStore`：写前做版本冲突校验（`expected_revision`），
        写入落成新的不可变版本文件并原子切换指针，绝不截断写。

        `expected_revision` 是**读的时候**拿到的版本指纹（读取接口返回的 `revision`）。
        它管的是"整个编辑过程"：用户/编辑器拿着旧稿来保存、而这期间 AI 已经改过正文时，
        必须拒绝（`StaleRevisionError`）——只靠存储层的事务内 CAS 挡不住这种情况
        （CAS 比较的是保存请求开始时的指针，那时已经是 AI 的新稿了）。
        响应里回带**新的** `revision`，客户端接着用即可，不必每次都重新读取。

        `clear_content=True` 表示"明确要求清空正文"：空串以前被当成"没提供正文"，
        于是清空操作假成功（接口 200、重新加载旧正文还在）。
        """
        with self.db.get_session() as session:
            chapter = session.query(Chapter).filter_by(chapter_id=chapter_id).first()

            if not chapter:
                raise ValueError(f"章节不存在: {chapter_id}")

            if expected_revision is not None:
                current_text = ChapterStore.current_content(chapter)
                if chapter_revision(current_text) != expected_revision:
                    raise StaleRevisionError(
                        "章节已被修改：你基于的版本已经过期（很可能是 AI 或另一个会话刚改过），"
                        "本次保存未写入任何内容。请重新读取正文、确认要保留哪一版，再提交。"
                    )

            # 章纲的独立校验：只在**确实要改章纲**时校验（否则"只改标题"会被旧章纲指纹挡住）
            if expected_outline_revision is not None and chapter_outline is not None:
                current_outline_rev = outline_revision(chapter.chapter_outline)
                if current_outline_rev != expected_outline_revision:
                    raise StaleRevisionError(
                        "章纲已被修改：你基于的章纲版本已经过期（很可能是 AI 刚生成的章纲），"
                        "本次保存未写入任何内容。请重新读取章纲、确认要保留哪一版，再提交。"
                    )

            updated_content = False
            previous_title = chapter.title
            # 更新标题
            if title:
                chapter.title = title

            # 更新章纲
            if chapter_outline is not None:
                ChapterStore.write_outline(session, chapter, chapter_outline)

            # 更新正文内容（明确要求清空时 content 可以是空串）
            if content or clear_content:
                rendered, _body = self._render_chapter(
                    chapter.title or f"第{chapter.chapter_number}章", content, previous_title
                )
                outcome = ChapterStore.write(
                    session, chapter, rendered,
                    summary=f"编辑保存第 {chapter.chapter_number} 章",
                )
                updated_content = not outcome.unchanged

            if updated_content:
                logger.info(f"章节更新成功: {chapter_id}, 字数: {chapter.word_count}")
            else:
                logger.info(f"章节元数据更新: {chapter_id} (未变更正文)")

            return {
                "chapter_id": chapter.chapter_id,
                "chapter_number": chapter.chapter_number,
                "title": chapter.title,
                "word_count": chapter.word_count,
                # 保存后的新基准：客户端拿它继续保存，不用每次都重新读取
                "revision": chapter_revision(ChapterStore.current_content(chapter)),
                # 章纲的独立基准（章纲改了、正文没改时它也变，见 outline_revision）
                "outline_revision": outline_revision(chapter.chapter_outline),
            }

    async def get_chapter_by_number(
        self, project_id: str, chapter_number: int
    ) -> Optional[Dict[str, Any]]:
        """按章节号查找章节（带 `revision`：保存时必须原样回传，见 update_chapter）"""
        with self.db.get_session() as session:
            chapter = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            if not chapter:
                return None
            content = ChapterStore.current_content(chapter)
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
                # 章纲的独立基准：保存章纲时带回来，过期就 409（正文指纹管不到章纲）
                "outline_revision": outline_revision(chapter.chapter_outline),
                # 读-改-写的基准：编辑器保存时带回来，过期就 409（不覆盖别人的新稿）
                "revision": chapter_revision(content),
                "created_at": chapter.created_at.isoformat() if chapter.created_at else None,
            }

    async def delete_chapter(self, chapter_id: str) -> bool:
        """删除章节。

        **只删记录，不删任何正文文件**：
        - 旧实现先 `unlink()` 再删记录，提交失败（例如 review_metrics 外键挡住）时
          接口报"删除失败"、章节记录还在、正文文件却没了——不可逆丢稿；
        - 新模型下 `file_path` 指向的就是一份**版本文件**，删掉它等于删掉最新版本，
          与"版本历史保留、删错可找回"的承诺自相矛盾（Codex 2026-09 评审 P2）。
        所以这里只 `session.delete()` + 提交，磁盘上的正文一律原地保留：
        版本文件、旧布局备份都是"删错了还能找回"的凭据。
        代价是磁盘上会留下不再被引用的文件——彻底清理留给后续"软删除/彻底删除"批次，
        删整个项目时 `ProjectManager.delete_project` 会 rmtree 项目目录一并清掉。
        """
        with self.db.get_session() as session:
            chapter = session.query(Chapter).filter_by(chapter_id=chapter_id).first()
            if not chapter:
                return False
            # 旧布局和只有章纲的章节可能没有版本，删除前补齐恢复凭据。
            current = ChapterStore.current_content(chapter)
            if not current and chapter.word_count:
                raise ValueError("当前正文不可读，请先恢复正文再删除")
            latest = session.query(ChapterVersion).filter_by(chapter_id=chapter_id).order_by(
                ChapterVersion.version_number.desc()).first()
            if latest is None or latest.content != current:
                session.add(ChapterStore._version_row(
                    chapter, (latest.version_number if latest else 0) + 1, current, "删除前快照"))
            session.add(DeletedChapter(chapter_id=chapter_id, project_id=chapter.project_id,
                                       title=chapter.title, chapter_outline=chapter.chapter_outline))
            session.delete(chapter)
            # 这里可能因外键约束失败：此时什么都没动，正文与记录都在
            session.commit()
        return True

    def recover_pending_indexes(self) -> None:
        """启动时只重试未确认的索引更新，不重复执行章节重排。"""
        with self.db.get_session() as session:
            projects = [pid for pid, in session.query(PendingChapterIndex.project_id)]
        for project_id in projects:
            self._sync_pending_index(project_id)

    def _sync_pending_index(self, project_id: str) -> bool:
        from filelock import FileLock, Timeout
        from hashlib import sha256

        try:
            # 多个工作进程可能同时启动；持锁后重新读取，避免旧任务覆盖下一轮。
            key = sha256(project_id.encode()).hexdigest()
            lock = Path(self.db.db_path).resolve().with_suffix(f".{key}.index.lock")
            with FileLock(lock, timeout=0):
                with self.db.get_session() as session:
                    pending = session.get(PendingChapterIndex, project_id)
                    if pending is None:
                        return True
                    moves = {int(n): (cid, new) for n, (cid, new) in pending.moves.items()}
                # 向量库调用不占用数据库写事务。
                self.data_agent.rag_engine.remap_chapters(project_id, moves)
                with self.db.get_session() as session:
                    session.query(PendingChapterIndex).filter_by(project_id=project_id).delete()
                return True
        except Timeout:
            return False
        except Exception:
            logger.exception(f"项目 {project_id} 检索索引同步失败，保留待同步记录")
            return False

    async def reorder_chapters(self, project_id: str, chapter_order: List[int]) -> bool:
        """重排章节顺序（chapter_order 为新的 chapter_number 列表，按顺序对应现有章节）。

        两个必须一起做的事（以前只做改号，于是既会撞唯一约束、又会留下错指针）：
        1. **两阶段改号**：先把所有章节改成临时负数并 `flush()`，再落到目标号。
           直接改写时 `[1,2] → [2,1]` 会在第二步就撞上 `chapter_number` 的唯一约束。
        2. **正文先与章号脱钩**：改号前把仍在旧布局（`chapter_NNNN.md`）的正文复制进
           `versions/<chapter_id>/`（`ChapterStore.ensure_managed`），指针改指版本文件。
           于是**重排不改任何文件名**，也就不可能覆盖谁；`chapter_versions.chapter_number`
           仍按 chapter_id 对齐。

        为什么不再"按新章号重命名文件"：旧布局文件在迁移后会**按设计保留为备份**，
        于是正常迁移留下的 `chapter_0001.md` 会挡住另一章落到 1（实测：A 已迁移、B 仍
        旧布局时互换直接失败）。迁移式重排让这个冲突从根上不存在。
        """
        rag = getattr(getattr(self, "data_agent", None), "rag_engine", None)
        if rag and not self._sync_pending_index(project_id):
            raise ConcurrentWriteConflict("上次重排的检索索引尚未同步，请稍后再试")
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
            if len(set(chapter_order)) != len(chapter_order):
                raise ValueError(f"重排序号有重复: {chapter_order}")

            # 报错信息必须用**原始**章节号 + 稳定 ID：改号已经发生（并且 flush 过），
            # 回滚后数据库里是旧号，若按新号提示，用户会去找错章节。
            original_numbers = {c.chapter_id: c.chapter_number for c in existing}
            original_paths = {c.chapter_id: c.file_path for c in existing}

            try:
                moves = {original_numbers[c.chapter_id]: (c.chapter_id, n)
                         for c, n in zip(existing, chapter_order) if original_numbers[c.chapter_id] != n}
                # ① 章节号两阶段：先挪到临时负数区。**必须 flush**——
                # 只在内存里改两次、最终一次提交的话，SQLAlchemy 只发目标号那一次 UPDATE，
                # 唯一约束照样会撞（实测 [1,2] → [2,1] 变成 UNIQUE constraint failed）。
                for offset, chapter in enumerate(existing):
                    chapter.chapter_number = -(offset + 1)
                session.flush()

                # ② 让正文与章号彻底脱钩：把仍在旧布局（chapter_NNNN.md）的正文复制进
                # versions/<chapter_id>/（ChapterStore.ensure_managed，只复制不搬动）。
                # 于是重排**一个文件都不用改名**，也就不可能覆盖任何文件。
                #
                # 为什么不继续"按新章号重命名文件"：迁移后旧文件会按设计保留为备份，
                # 于是正常迁移留下的 chapter_0001.md 会挡住 B 的 chapter_0002.md 落到 1
                # （实测：A 已迁移、B 仍旧布局时互换直接失败）。迁移之后再改号，这个冲突
                # 从根上不存在——空占位章同理，它的指针根本不必再指向任何按章号命名的路径。
                missing_with_content: list[str] = []
                for chapter in existing:
                    if not chapter.file_path:
                        continue
                    if ChapterStore.is_managed(chapter.file_path, chapter.chapter_id):
                        continue
                    if not Path(chapter.file_path).exists():
                        # 记录里有正文却没文件 → 视为正文丢失，拒绝整次重排：
                        # 静默放行会让这一章之后读到别人的文件（指针仍指向按章号命名的路径）
                        if (chapter.word_count or 0) > 0:
                            missing_with_content.append(
                                f"第 {original_numbers.get(chapter.chapter_id)} 章"
                                f"[{chapter.chapter_id}]"
                                f"（{original_paths.get(chapter.chapter_id) or '无'}）"
                            )
                            continue
                        # 从未落盘的空占位章：没有正文也没有文件 → 把指针清空。
                        # 留着这个指向不存在文件的旧路径没有好处，反而是个隐患：
                        # 那个名字上以后出现陌生文件，就会被当成这一章的正文。
                        # 下一次保存会按 chapter_id 重新算出路径（与章号无关）。
                        chapter.file_path = ""
                        continue
                    ChapterStore.ensure_managed(session, chapter)

                if missing_with_content:
                    raise ValueError(
                        "以下章节的记录显示有正文，但正文文件不存在，拒绝重排以免读到别人的正文："
                        + "、".join(missing_with_content)
                        + "。请先用版本回退恢复这些文件，再重排。"
                    )

                # ③ 旧号已全部让出，落到目标号；再 flush 一次，
                # 让"数据库会不会拒绝"在提交之前就暴露出来
                for chapter, new_number in zip(existing, chapter_order):
                    chapter.chapter_number = new_number
                    if original_numbers[chapter.chapter_id] != new_number:
                        chapter.content_hash = ""
                session.flush()

                # ④ 版本表的章号按 chapter_id 对齐（chapter_id 不变，不会有外键问题）
                number_by_chapter_id = {c.chapter_id: c.chapter_number for c in existing}
                versions = (
                    session.query(ChapterVersion).filter_by(project_id=project_id).all()
                )
                for version in versions:
                    new_number = number_by_chapter_id.get(version.chapter_id)
                    if new_number is not None:
                        version.chapter_number = new_number

                if rag and moves:
                    session.add(PendingChapterIndex(project_id=project_id, moves=moves))
                session.commit()
            except Exception:
                # 正文是"复制"进版本目录的：回滚只会留下几个没有记录的孤立版本文件，
                # 原文件与当前正文一个字都没动，所以这里不需要（也没有）文件补偿。
                session.rollback()
                raise

        return self._sync_pending_index(project_id) if rag and moves else True

    # ── 回收站：删除只删记录，正文与版本都还在，所以"删错了"可以正式恢复 ──

    async def list_deleted_chapters(self, project_id: str) -> List[Dict[str, Any]]:
        """可恢复的已删章节 = **有版本记录但没有章节记录**的那些 chapter_id。

        为什么可以这么判定：`delete_chapter` 只删章节记录，正文文件与 `chapter_versions`
        一律保留（"删错可找回"的凭据）。所以"已删"的判定就是"版本还在、记录没了"。
        """
        with self.db.get_session() as session:
            live = {
                cid for (cid,) in
                session.query(Chapter.chapter_id).filter_by(project_id=project_id).all()
            }
            rows = (
                session.query(ChapterVersion)
                .filter_by(project_id=project_id)
                .order_by(ChapterVersion.version_number.desc())
                .all()
            )
            seen: dict[str, Dict[str, Any]] = {}
            deleted = {d.chapter_id: d for d in session.query(DeletedChapter).filter_by(project_id=project_id)}
            for v in rows:                      # 已按版本号倒序：每个 chapter_id 第一条就是最新
                if v.chapter_id in live or v.chapter_id in seen:
                    continue
                content = v.content or ""
                metadata = deleted.get(v.chapter_id)
                seen[v.chapter_id] = {
                    "chapter_id": v.chapter_id,
                    "version_number": v.version_number,
                    "versions": sum(1 for x in rows if x.chapter_id == v.chapter_id),
                    "title": (metadata.title if metadata else None) or _title_from_content(content) or "(无标题)",
                    "word_count": count_words(content),
                    "deleted_at": str(metadata.deleted_at if metadata else v.created_at or ""),
                }
            return sorted(seen.values(), key=lambda d: d["deleted_at"], reverse=True)

    async def restore_chapter(
        self, project_id: str, chapter_id: str,
        chapter_number: Optional[int] = None, title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """把删掉的章节恢复回来（内容取自它的**最新版本记录**）。

        复用原来的 `chapter_id`：版本链是按 chapter_id 归属的，换 ID 会把历史断掉。
        新内容走统一写入层（新版本文件 + 指针切换 + CAS），所以恢复出来的章节
        与正常保存的章节完全没有区别，之后照样能回退/对比。
        """
        with self.db.get_session() as session:
            if session.query(Chapter).filter_by(chapter_id=chapter_id).first():
                raise ValueError("这一章还在项目里，不需要恢复")

            versions = (
                session.query(ChapterVersion)
                .filter_by(project_id=project_id, chapter_id=chapter_id)
                .order_by(ChapterVersion.version_number.desc())
                .all()
            )
            if not versions:
                raise ValueError(f"找不到 {chapter_id} 的版本记录，无法恢复")

            content = versions[0].content or ""
            metadata = session.query(DeletedChapter).filter_by(project_id=project_id, chapter_id=chapter_id).first()
            if metadata:
                session.delete(metadata)
            numbers = [
                n for (n,) in
                session.query(Chapter.chapter_number).filter_by(project_id=project_id).all()
            ]
            # 优先放回**原来那一章号**（版本记录里存着）；被占了才顺延到末尾
            original_number = versions[0].chapter_number
            if chapter_number:
                target = chapter_number
            elif original_number and original_number not in numbers:
                target = original_number
            else:
                target = max(numbers) + 1 if numbers else 1
            if target in numbers:
                raise ValueError(
                    f"第 {target} 章已经被占用，请指定其它章号（现有章节号: "
                    + "、".join(str(n) for n in sorted(numbers)[:20]) + "）"
                )

            chapter = Chapter(
                chapter_id=chapter_id,
                project_id=project_id,
                chapter_number=target,
                chapter_outline=metadata.chapter_outline if metadata else None,
                title=title or (metadata.title if metadata else None) or _title_from_content(content) or f"第{target}章",
                status="draft",
                word_count=0,
                file_path="",
                created_at=datetime.now(),
            )
            session.add(chapter)
            outcome = ChapterStore.write(
                session, chapter, content,
                summary=f"恢复已删章节（取自 v{versions[0].version_number}）",
                skip_if_unchanged=False,
            )
            logger.info(
                f"[restore_chapter] 第 {target} 章已恢复: {chapter_id} "
                f"(内容取自 v{versions[0].version_number}, 新版本 v{outcome.version_number})"
            )
            return {
                "chapter_id": chapter_id,
                "chapter_number": target,
                "title": chapter.title,
                "word_count": chapter.word_count,
                "restored_from_version": versions[0].version_number,
                "new_version_number": outcome.version_number,
                "versions_kept": len(versions),
            }

    async def list_versions(self, project_id: str, chapter_number: int) -> List[Dict[str, Any]]:
        """列出某章的历史版本（新的在前）。用于"和哪一版对比"。

        **按 chapter_id 过滤**，不按章号：已删章节的版本会保留（删错可找回），
        若按章号过滤，同号的新章节会读到上一章的版本。
        """
        with self.db.get_session() as session:
            chapter = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            if chapter is None:
                return []
            rows = (
                session.query(ChapterVersion)
                .filter_by(chapter_id=chapter.chapter_id)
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
            chapter = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            row = None
            if chapter is not None:
                row = (
                    session.query(ChapterVersion)
                    .filter_by(chapter_id=chapter.chapter_id,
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
        - `version_number=None`（默认）：回退到**上一个内容不同的版本**，并把状态置为 draft；
        - 指定 `version_number`：恢复**指定版本**的内容（用于"找回被误覆盖的正文"）。

        为什么默认不是"最新版本"：新存储模型下**最新版本就是当前正文**（每次写入都留一份），
        照"最新版本"回退等于把自己再写一遍（事故里第 1 章被截断后，最新版本恰恰是截断稿）。
        所以默认取"第一个内容 != 当前正文的版本"，也就是真正的"撤销上一次保存"。
        指定版本时**保留章节当前状态**：用户是在找回内容，不是在标记"这章要重写"。

        恢复动作本身就是一次普通写入：旧内容作为版本留在原地，回退也可再回退。
        """
        with self.db.get_session() as session:
            chapter = (
                session.query(Chapter)
                .filter_by(project_id=project_id, chapter_number=chapter_number)
                .first()
            )
            if not chapter:
                raise ValueError(f"第 {chapter_number} 章不存在")

            # 查找版本记录（按 chapter_id：已删章节的版本会保留，不能被同号新章节误读）
            versions = (
                session.query(ChapterVersion)
                .filter_by(chapter_id=chapter.chapter_id)
                .order_by(ChapterVersion.version_number.desc())
                .all()
            )

            current_content = ChapterStore.current_content(chapter)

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
            else:
                target_version = next(
                    (v for v in versions if (v.content or "") != current_content), None
                )
                if target_version is None:
                    raise ValueError(
                        f"第 {chapter_number} 章没有可回退的历史版本"
                        f"（当前正文与全部 {len(versions)} 个版本内容一致）。"
                    )

            # 回退前的正文必须留档：新模型下它通常已经是一个版本；若没有（旧布局、外部改动），
            # 补写一份备份版本，保证"回退本身也可回退"。
            backup_version = next(
                (v.version_number for v in versions if (v.content or "") == current_content),
                None,
            )
            if backup_version is None and current_content:
                backup_version = ChapterStore.write(
                    session, chapter, current_content,
                    summary=f"[回退前备份] {reason}" if reason else "[回退前备份]",
                    skip_if_unchanged=False,
                ).version_number

            restored_content = target_version.content or ""
            outcome = ChapterStore.write(
                session, chapter, restored_content,
                summary=f"回退到 v{target_version.version_number}"
                        + (f"（{reason}）" if reason else ""),
                skip_if_unchanged=False,
            )
            if version_number is None:
                chapter.status = "draft"

            logger.info(
                f"章节已回退到 v{target_version.version_number}: "
                f"ch{chapter_number}, 字数={chapter.word_count}, "
                f"备份为 v{backup_version}"
            )
            return {
                "chapter_id": chapter.chapter_id,
                "chapter_number": chapter_number,
                "rollback_to_version": target_version.version_number,
                "word_count": chapter.word_count,
                "status": chapter.status,
                "backup_version": backup_version,
                "restored_version": outcome.version_number,
                "reason": reason,
            }
