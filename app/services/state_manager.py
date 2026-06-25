"""
状态管理器

负责项目状态的加载、保存和更新：
- 加载/保存项目状态到数据库
- 更新 Strand 追踪
- 检查节奏预警
- 更新时间线
- 管理伏笔
"""

import asyncio
from typing import List, Optional
from loguru import logger

from app.pydantic_models.state_models import (
    ProjectState,
    StrandType,
    StrandRecord,
    StrandTracker,
    Foreshadowing,
    ForeshadowingPriority,
    ChapterMeta
)
from app.db.database import DatabaseManager
from app.db.models import ProjectState as DBProjectState


class StateManager:
    """状态管理器"""

    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager

    async def load_state(self, project_id: str) -> ProjectState:
        """
        加载项目状态

        Args:
            project_id: 项目ID

        Returns:
            ProjectState: 项目完整状态

        Raises:
            ValueError: 项目不存在
            RuntimeError: 数据库查询失败
        """
        def _load_from_db():
            """同步数据库查询（在线程池中执行）"""
            with self.db.get_session() as session:
                db_state = session.query(DBProjectState).filter(
                    DBProjectState.project_id == project_id
                ).first()

                if not db_state:
                    return None

                # 在 session 内部访问所有属性，避免 DetachedInstanceError
                world_state = db_state.world_state or {}
                return {
                    "world_state": world_state,
                    "characters_state": db_state.characters_state,
                    "strand_stats": db_state.strand_stats,
                    "foreshadowing": db_state.foreshadowing,
                    "current_chapter": db_state.current_chapter,
                    "chapter_meta": world_state.get("_chapter_meta", {}),
                    "total_words": world_state.get("_total_words", 0)
                }

        try:
            # 在线程池中执行同步数据库查询
            db_data = await asyncio.to_thread(_load_from_db)

            # 如果没有状态记录，返回默认状态（这是正常情况）
            if not db_data:
                logger.info(f"项目 {project_id} 无状态数据，返回默认状态")
                return ProjectState(project_id=project_id)

            # 构建 ProjectState
            state = ProjectState(
                project_id=project_id,
                progress=db_data["world_state"] or {},
                protagonist_state=db_data["characters_state"] or {},
                strand_tracker=StrandTracker(**db_data["strand_stats"]) if db_data["strand_stats"] else StrandTracker(),
                timeline=None,  # 时间线数据存储在 world_state 中，按需解析
                foreshadowing=[
                    Foreshadowing(**f) for f in (db_data["foreshadowing"] or [])
                ],
                chapter_meta=db_data.get("chapter_meta") or {},
                total_chapters=db_data["current_chapter"] or 0,
                total_words=db_data.get("total_words") or 0
            )

            logger.info(f"加载项目状态成功: {project_id}")
            return state

        except ValueError as e:
            # 业务逻辑错误（如项目不存在），直接抛出
            logger.error(f"加载项目状态失败: {project_id}, 错误: {e}")
            raise

        except Exception as e:
            # 系统错误（数据库连接失败、查询错误等），必须抛出
            # 绝不能返回空状态，否则可能覆盖用户数据
            logger.error(f"数据库查询失败: {project_id}, 错误: {e}")
            raise RuntimeError(f"加载项目状态失败: {e}") from e

    async def save_state(self, project_id: str, state: ProjectState):
        """
        保存项目状态

        Args:
            project_id: 项目ID
            state: 项目状态

        Raises:
            RuntimeError: 数据库保存失败
        """
        def _save_to_db():
            """同步数据库保存（在线程池中执行）"""
            # 转换为 JSON
            state_json = state.model_dump_json(indent=2)
            # 保存到数据库
            self.db.update_project_state(project_id, state_json)

        try:
            # 在线程池中执行同步数据库保存
            await asyncio.to_thread(_save_to_db)
            logger.info(f"保存项目状态成功: {project_id}")

        except Exception as e:
            logger.error(f"保存项目状态失败: {e}")
            raise RuntimeError(f"保存项目状态失败: {e}") from e

    async def update_strand(
        self,
        project_id: str,
        chapter: int,
        strand: StrandType
    ):
        """
        更新 Strand 追踪

        Args:
            project_id: 项目ID
            chapter: 章节号
            strand: Strand 类型
        """
        try:
            # 加载状态
            state = await self.load_state(project_id)

            # 添加新记录
            state.strand_tracker.recent_chapters.append(
                StrandRecord(chapter=chapter, strand=strand)
            )

            # 只保留最近 N 章
            if len(state.strand_tracker.recent_chapters) > StrandTracker.MAX_TRACK_HISTORY:
                state.strand_tracker.recent_chapters = state.strand_tracker.recent_chapters[-StrandTracker.MAX_TRACK_HISTORY:]

            # 更新统计
            self._update_strand_stats(state.strand_tracker)

            # 检查预警
            warnings = self._check_strand_warnings(state.strand_tracker)
            state.strand_tracker.warnings = warnings

            # 保存状态
            await self.save_state(project_id, state)

            logger.info(f"更新 Strand 成功: {project_id} 第{chapter}章 -> {strand.value}")

        except Exception as e:
            logger.error(f"更新 Strand 失败: {e}")
            raise

    def _update_strand_stats(self, tracker: StrandTracker):
        """更新 Strand 统计"""
        if not tracker.recent_chapters:
            return

        # 计算 Quest 连续数
        quest_streak = 0
        for record in reversed(tracker.recent_chapters):
            if record.strand == StrandType.QUEST:
                quest_streak += 1
            else:
                break
        tracker.quest_streak = quest_streak

        # 计算 Fire 断档数
        fire_gap = 0
        for record in reversed(tracker.recent_chapters):
            if record.strand == StrandType.FIRE:
                break
            fire_gap += 1
        tracker.fire_gap = fire_gap

        # 计算 Constellation 断档数
        constellation_gap = 0
        for record in reversed(tracker.recent_chapters):
            if record.strand == StrandType.CONSTELLATION:
                break
            constellation_gap += 1
        tracker.constellation_gap = constellation_gap

    def _check_strand_warnings(self, tracker: StrandTracker) -> List[str]:
        """检查节奏预警"""
        warnings = []

        # 检查 Quest 连续过多
        if tracker.quest_streak >= StrandTracker.MAX_QUEST_STREAK:
            warnings.append(
                f"⚠️ Quest 已连续 {tracker.quest_streak} 章，建议下一章切换到 Fire 或 Constellation"
            )

        # 检查 Fire 断档过久
        if tracker.fire_gap >= StrandTracker.MAX_FIRE_GAP:
            warnings.append(
                f"⚠️ Fire 已断档 {tracker.fire_gap} 章，建议尽快安排感情线内容"
            )

        # 检查 Constellation 断档过久
        if tracker.constellation_gap >= StrandTracker.MAX_CONSTELLATION_GAP:
            warnings.append(
                f"⚠️ Constellation 已断档 {tracker.constellation_gap} 章，建议安排世界观/日常内容"
            )

        return warnings

    async def check_strand_warnings(self, project_id: str) -> List[str]:
        """
        检查节奏预警

        Args:
            project_id: 项目ID

        Returns:
            List[str]: 预警列表
        """
        try:
            state = await self.load_state(project_id)
            return state.strand_tracker.warnings
        except Exception as e:
            logger.error(f"检查节奏预警失败: {e}")
            return []

    async def update_foreshadowing(
        self,
        project_id: str,
        foreshadowing: Foreshadowing
    ):
        """
        更新伏笔

        Args:
            project_id: 项目ID
            foreshadowing: 伏笔对象
        """
        try:
            state = await self.load_state(project_id)

            # 查找是否已存在
            existing_index = None
            for i, f in enumerate(state.foreshadowing):
                if f.id == foreshadowing.id:
                    existing_index = i
                    break

            # 更新或添加
            if existing_index is not None:
                state.foreshadowing[existing_index] = foreshadowing
            else:
                state.foreshadowing.append(foreshadowing)

            # 保存状态
            await self.save_state(project_id, state)

            logger.info(f"更新伏笔成功: {project_id} - {foreshadowing.id}")

        except Exception as e:
            logger.error(f"更新伏笔失败: {e}")
            raise

    async def get_urgent_foreshadowing(
        self,
        project_id: str,
        current_chapter: int
    ) -> List[Foreshadowing]:
        """
        获取紧急伏笔

        Args:
            project_id: 项目ID
            current_chapter: 当前章节号

        Returns:
            List[Foreshadowing]: 紧急伏笔列表
        """
        try:
            state = await self.load_state(project_id)

            urgent_list = []
            for f in state.foreshadowing:
                if f.resolved_chapter is not None:
                    continue  # 已回收

                # 重新计算优先级
                remaining = f.target_chapter - current_chapter
                f.remaining = remaining

                if remaining < 0:
                    f.priority = ForeshadowingPriority.OVERDUE
                    urgent_list.append(f)
                elif remaining <= 5:
                    f.priority = ForeshadowingPriority.URGENT
                    urgent_list.append(f)
                elif remaining <= 10:
                    f.priority = ForeshadowingPriority.HIGH
                    urgent_list.append(f)

            # 按优先级排序
            urgent_list.sort(key=lambda x: (
                0 if x.priority == ForeshadowingPriority.OVERDUE else
                1 if x.priority == ForeshadowingPriority.URGENT else
                2
            ))

            return urgent_list

        except Exception as e:
            logger.error(f"获取紧急伏笔失败: {e}")
            return []

    async def resolve_foreshadowing(
        self,
        project_id: str,
        foreshadowing_id: str,
        resolved_chapter: int
    ):
        """
        标记伏笔已回收

        Args:
            project_id: 项目ID
            foreshadowing_id: 伏笔ID
            resolved_chapter: 回收章节号
        """
        try:
            state = await self.load_state(project_id)

            # 查找伏笔
            f = next((item for item in state.foreshadowing if item.id == foreshadowing_id), None)
            if f:
                f.resolved_chapter = resolved_chapter
                await self.save_state(project_id, state)
                logger.info(f"标记伏笔已回收: {foreshadowing_id} 在第 {resolved_chapter} 章")
            else:
                logger.warning(f"尝试回收不存在的伏笔: {foreshadowing_id}")

        except Exception as e:
            logger.error(f"标记伏笔回收失败: {e}")
            raise

    async def get_project_state(self, project_id: str) -> Optional[dict]:
        """
        获取项目状态（字典格式，用于兼容旧代码）

        Args:
            project_id: 项目ID

        Returns:
            dict: 项目状态字典
        """
        try:
            state = await self.load_state(project_id)
            return state.model_dump()
        except Exception as e:
            logger.error(f"获取项目状态失败: {e}")
            return None

    async def get_character_state(
        self,
        project_id: str,
        character_id: str
    ) -> dict:
        """
        获取角色状态

        Args:
            project_id: 项目ID
            character_id: 角色ID

        Returns:
            dict: 角色状态
        """
        try:
            state = await self.load_state(project_id)
            # 从 protagonist_state 中获取角色信息
            return state.protagonist_state.get(character_id, {})
        except Exception as e:
            logger.error(f"获取角色状态失败: {e}")
            return {}

    async def get_strand_stats(self, project_id: str) -> dict:
        """
        获取 Strand 统计信息

        Args:
            project_id: 项目ID

        Returns:
            dict: Strand 统计
        """
        try:
            state = await self.load_state(project_id)
            tracker = state.strand_tracker

            # 统计各类型章节数
            quest_count = sum(1 for r in tracker.recent_chapters if r.strand == StrandType.QUEST)
            fire_count = sum(1 for r in tracker.recent_chapters if r.strand == StrandType.FIRE)
            constellation_count = sum(1 for r in tracker.recent_chapters if r.strand == StrandType.CONSTELLATION)

            return {
                "quest": quest_count,
                "fire": fire_count,
                "constellation": constellation_count,
                "quest_streak": tracker.quest_streak,
                "fire_gap": tracker.fire_gap,
                "constellation_gap": tracker.constellation_gap
            }
        except Exception as e:
            logger.error(f"获取 Strand 统计失败: {e}")
            return {"quest": 0, "fire": 0, "constellation": 0}

    async def check_strand_balance(self, project_id: str) -> dict:
        """
        检查 Strand 平衡

        Args:
            project_id: 项目ID

        Returns:
            dict: 平衡检查结果
        """
        try:
            state = await self.load_state(project_id)
            tracker = state.strand_tracker

            warnings = self._check_strand_warnings(tracker)

            return {
                "balanced": len(warnings) == 0,
                "warnings": warnings,
                "stats": await self.get_strand_stats(project_id)
            }
        except Exception as e:
            logger.error(f"检查 Strand 平衡失败: {e}")
            return {"balanced": True, "warnings": [], "stats": {}}

    async def list_unresolved_foreshadowing(
        self,
        project_id: str
    ) -> List[dict]:
        """
        列出所有未回收的伏笔

        Args:
            project_id: 项目ID

        Returns:
            List[dict]: 未回收伏笔列表
        """
        try:
            state = await self.load_state(project_id)

            unresolved = [
                f.model_dump()
                for f in state.foreshadowing
                if f.resolved_chapter is None
            ]

            return unresolved
        except Exception as e:
            logger.error(f"列出未回收伏笔失败: {e}")
            return []

    # ── 追读力趋势聚合（P1: 供前端审查仪表盘使用） ──

    async def get_reading_power_trends(
        self,
        project_id: str,
        window: int = 20,
    ) -> Dict[str, Any]:
        """
        聚合追读力趋势数据

        Args:
            project_id: 项目ID
            window: 滚动窗口大小（默认最近20章）

        Returns:
            {
                "hook_type_distribution": {...},    # 钩子类型占比
                "coolpoint_type_distribution": {...},# 爽点类型占比
                "coolpoint_density": float,          # 平均爽点密度
                "chapters_in_window": int,           # 实际统计的章节数
                "window_size": int,                  # 请求的窗口大小
            }
        """
        try:
            state = await self.load_state(project_id)
            all_meta = state.chapter_meta or {}
            # 取最近 N 章
            sorted_chapters = sorted(all_meta.items(), key=lambda x: int(x[0]))[-window:]

            # 从 review_metrics 表聚合评分趋势
            def _query_review_trends():
                from app.db.models import Chapter, ReviewMetric
                with self.db.get_session() as session:
                    results = (
                        session.query(Chapter.chapter_number, ReviewMetric)
                        .join(ReviewMetric, Chapter.chapter_id == ReviewMetric.chapter_id)
                        .filter(Chapter.project_id == project_id)
                        .order_by(Chapter.chapter_number.desc())
                        .limit(window)
                        .all()
                    )
                    return [
                        {
                            "chapter": c[0],
                            "overall_score": (
                                (c[1].consistency_score or 0)
                                + (c[1].ooc_score or 0)
                                + (c[1].pacing_score or 0)
                                + (c[1].reading_power or 0)
                            ) / 4 if c[1] else None,
                            "dimensions": {
                                "consistency": c[1].consistency_score if c[1] else None,
                                "ooc": c[1].ooc_score if c[1] else None,
                                "pacing": c[1].pacing_score if c[1] else None,
                                "reading_power": c[1].reading_power if c[1] else None,
                            } if c[1] else None,
                        }
                        for c in results
                    ]

            import asyncio
            review_scores = await asyncio.to_thread(_query_review_trends)

            # 聚合钩子类型
            hook_types = []
            for ch_str, meta in sorted_chapters:
                hook = meta.get("hook", {})
                if hook and hook.get("type"):
                    hook_types.append(hook["type"])

            # 聚合爽点类型
            coolpoint_types = []
            for ch_str, meta in sorted_chapters:
                cps = meta.get("cool_points", [])
                for cp in cps:
                    if cp.get("type"):
                        coolpoint_types.append(cp["type"])

            # 计算分布
            def _calc_distribution(items):
                total = len(items)
                if total == 0:
                    return {}
                from collections import Counter
                counts = Counter(items)
                return {
                    k: {"count": v, "ratio": round(v / total * 100, 1)}
                    for k, v in counts.most_common()
                }

            # 平均爽点密度
            total_cps = len(coolpoint_types)
            num_chapters = len(sorted_chapters)
            density = round(total_cps / num_chapters, 2) if num_chapters > 0 else 0

            return {
                "hook_type_distribution": _calc_distribution(hook_types),
                "coolpoint_type_distribution": _calc_distribution(coolpoint_types),
                "coolpoint_density": density,
                "review_trends": review_scores,
                "chapters_in_window": num_chapters,
                "window_size": window,
            }

        except Exception as e:
            logger.error(f"获取追读力趋势失败: {e}")
            return {
                "hook_type_distribution": {},
                "coolpoint_type_distribution": {},
                "coolpoint_density": 0,
                "review_trends": [],
                "chapters_in_window": 0,
                "window_size": window,
            }

