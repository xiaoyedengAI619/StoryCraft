"""
章节审查服务（Chapter Review Service）
编排 QualityAgent + GenreAgent 对章节进行质量检查
Phase 3: 支持 DAG 编排模式
"""

import asyncio
from typing import Dict, Any, List, Optional
from loguru import logger

from app.ai_core.llm_client import LLMClient
from app.services.agents.quality_agent import QualityAgent
from app.services.agents.genre_agent import GenreAgent
from app.services.entity_manager import EntityManager
from app.services.state_manager import StateManager


class ChapterReviewService:
    """章节审查服务 —— 编排 QualityAgent + GenreAgent 并行审查"""

    def __init__(
        self,
        llm_client: LLMClient,
        entity_manager: EntityManager,
        state_manager: StateManager,
        quality_agent: QualityAgent = None,
        genre_agent: GenreAgent = None,
        orchestrator=None,  # Phase 3: 可选 DAG 编排器
    ):
        self.llm_client = llm_client
        self.entity_manager = entity_manager
        self.state_manager = state_manager
        self.quality_agent = quality_agent or QualityAgent(llm_client)
        self.genre_agent = genre_agent or GenreAgent(llm_client)
        self.orchestrator = orchestrator

        # Phase 3: 注册审查管道
        if self.orchestrator:
            self._register_pipeline()

        logger.info("章节审查服务初始化完成 (QualityAgent + GenreAgent" +
                     (" + DAG 编排)" if orchestrator else ")"))

    def _register_pipeline(self):
        """注册审查管道到编排器"""
        from app.core.pipeline_definitions import build_review_pipeline
        pipeline = build_review_pipeline(
            quality_agent=self.quality_agent,
            genre_agent=self.genre_agent,
            entity_manager=self.entity_manager,
            state_manager=self.state_manager,
        )
        self.orchestrator.register("chapter_review", pipeline)

    async def review_chapter(
        self,
        project_id: str,
        chapter_number: int,
        chapter_content: str,
        context: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """
        对章节进行审查（QualityAgent + GenreAgent 并行）

        Args:
            project_id: 项目 ID
            chapter_number: 章节号
            chapter_content: 章节内容
            context: 可选的预置上下文

        Returns:
            审查结果
        """
        try:
            if self.orchestrator and not context:
                # Phase 3: DAG 编排模式
                ctx = {
                    "project_id": project_id,
                    "chapter_number": chapter_number,
                    "chapter_content": chapter_content,
                }
                results = await self.orchestrator.execute("chapter_review", ctx)
                aggregate = results.get("aggregate", {})
                aggregate["_pipeline_timing"] = results.get("_timing", {})
                return aggregate
            else:
                # Phase 1/2 模式：直接并行调用
                if context is None:
                    context = await self._prepare_context(project_id, chapter_number)

                genre = context.get("genre", "")
                quality_task = self.quality_agent.analyze(
                    chapter_content=chapter_content,
                    chapter_number=chapter_number,
                    context=context,
                )
                genre_task = self.genre_agent.analyze(
                    chapter_content=chapter_content,
                    genre=genre,
                    chapter_number=chapter_number,
                )
                quality_result, genre_result = await asyncio.gather(
                    quality_task, genre_task
                )
                return self._merge_results(quality_result, genre_result)

        except Exception as e:
            logger.error(f"章节审查失败: {e}", exc_info=True)
            raise

    async def _prepare_context(
        self,
        project_id: str,
        chapter_number: int
    ) -> Dict[str, Any]:
        """准备审查所需的上下文"""
        context = {}

        # 获取已知世界观设定和题材
        try:
            from app.db.models import Project as ProjectModel
            with self.state_manager.db.get_session() as session:
                project = session.query(ProjectModel).filter_by(project_id=project_id).first()
                if project and project.config:
                    context["known_settings"] = project.config.get("world_setting", "")
                    context["genre"] = project.config.get("genre", "")
                else:
                    context["known_settings"] = ""
                    context["genre"] = ""
        except Exception:
            context["known_settings"] = ""
            context["genre"] = ""

        # 获取角色人设
        try:
            characters = await self.entity_manager.list_entities(
                project_id=project_id,
                entity_type="character"
            )
            context["character_profiles"] = "\n".join([
                f"- {c['name']}: {c.get('description', '无描述')}"
                for c in characters
            ])
        except Exception:
            context["character_profiles"] = ""

        # 获取节奏数据
        try:
            project_state = await self.state_manager.load_state(project_id)
            tracker = project_state.strand_tracker
            recent = tracker.recent_chapters[-10:] if tracker.recent_chapters else []
            total = len(recent) if recent else 1
            quest_count = sum(1 for r in recent if r.strand.value == "quest")
            fire_count = sum(1 for r in recent if r.strand.value == "fire")
            constellation_count = sum(1 for r in recent if r.strand.value == "constellation")
            context["pacing_data"] = {
                "recent_strands": "\n".join([
                    f"第{r.chapter}章: {r.strand.value}"
                    for r in tracker.recent_chapters[-10:]
                ]),
                "current_strand": tracker.recent_chapters[-1].strand.value if tracker.recent_chapters else "quest",
                "quest_streak": tracker.quest_streak,
                "fire_gap": tracker.fire_gap,
                "constellation_gap": tracker.constellation_gap,
                "quest_ratio": round(quest_count / total * 100, 1),
                "fire_ratio": round(fire_count / total * 100, 1),
                "constellation_ratio": round(constellation_count / total * 100, 1),
                "pacing_warnings": tracker.warnings
            }
        except Exception:
            context["pacing_data"] = {}

        # 获取上章结尾
        if chapter_number > 1:
            try:
                from app.db.models import Chapter as ChapterModel
                with self.state_manager.db.get_session() as session:
                    prev_chapter = session.query(ChapterModel).filter(
                        ChapterModel.project_id == project_id,
                        ChapterModel.chapter_number == chapter_number - 1
                    ).first()
                    if prev_chapter and prev_chapter.file_path:
                        import os
                        if os.path.exists(prev_chapter.file_path):
                            with open(prev_chapter.file_path, "r", encoding="utf-8") as f:
                                content = f.read()
                                context["previous_ending"] = content[-300:] if len(content) > 300 else content
                        else:
                            context["previous_ending"] = ""
                    else:
                        context["previous_ending"] = ""
            except Exception:
                context["previous_ending"] = ""
        else:
            context["previous_ending"] = ""

        return context

    def _merge_results(
        self,
        quality_result: Dict[str, Any],
        genre_result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """合并 QualityAgent 和 GenreAgent 的结果"""
        # QualityAgent 提供六维分数
        total_score = quality_result.get("total_score", 0)
        dimension_scores = quality_result.get("dimension_scores", {})

        # 合并 GenreAgent 分数
        if genre_result and genre_result.get("genre_score"):
            dimension_scores["genre"] = {
                "overall_score": genre_result.get("genre_score", 0),
                "pass": genre_result.get("pass", True),
                "issues": genre_result.get("issues", []),
                "metrics": genre_result.get("metrics", {}),
                "summary": genre_result.get("summary", ""),
            }
            # 题材分数占 10% 权重
            genre_score = genre_result.get("genre_score", 0)
            if total_score > 0:
                total_score = round(total_score * 0.9 + genre_score * 0.1, 1)

        # 收集所有问题
        key_issues = list(quality_result.get("key_issues", []))
        suggestions = list(quality_result.get("suggestions", []))
        if genre_result:
            for issue in genre_result.get("issues", []):
                if isinstance(issue, dict):
                    key_issues.append(issue.get("description", str(issue)))
                    if issue.get("suggestion"):
                        suggestions.append(issue["suggestion"])

        return {
            "total_score": total_score,
            "dimension_scores": dimension_scores,
            "overall_assessment": self._get_assessment(total_score),
            "key_issues": key_issues[:5],
            "suggestions": suggestions[:5],
        }

    @staticmethod
    def _get_assessment(total_score: float) -> str:
        if total_score >= 90:
            return "优秀"
        elif total_score >= 80:
            return "良好"
        elif total_score >= 70:
            return "及格"
        elif total_score >= 60:
            return "需改进"
        return "不及格"

    async def get_review(
        self, project_id: str, chapter_number: int
    ) -> Optional[Dict[str, Any]]:
        """获取已有的审查结果"""
        try:
            with self.entity_manager.db.get_session() as session:
                from app.db.models import ReviewMetric
                metrics = (
                    session.query(ReviewMetric)
                    .filter_by(project_id=project_id, chapter_number=chapter_number)
                    .order_by(ReviewMetric.created_at.desc())
                    .all()
                )
                if not metrics:
                    return None
                dimension_scores = {}
                for m in metrics:
                    dimension_scores[m.dimension] = m.score
                total_score = round(sum(dimension_scores.values()) / len(dimension_scores), 1) if dimension_scores else 0
                return {
                    "total_score": total_score,
                    "dimension_scores": dimension_scores,
                    "overall_assessment": self._get_assessment(total_score),
                    "key_issues": [],
                    "suggestions": [],
                    "reviewed_at": metrics[0].created_at.isoformat() if metrics[0].created_at else None,
                }
        except Exception as e:
            logger.warning(f"获取审查结果失败: {e}")
            return None
