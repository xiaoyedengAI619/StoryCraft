"""
章节审查路由
挂载于 /api/v1/projects/{project_id}
"""
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Request
from typing import Dict, Any, Optional
from loguru import logger

router = APIRouter(tags=["review"])


def _get_quality_agent(request: Request):
    agent = getattr(request.app.state, "quality_agent", None)
    if not agent:
        raise HTTPException(status_code=503, detail="审查 Agent 未初始化")
    return agent


def _get_genre_agent(request: Request):
    agent = getattr(request.app.state, "genre_agent", None)
    if not agent:
        raise HTTPException(status_code=503, detail="题材审查 Agent 未初始化")
    return agent


def _get_entity_manager(request: Request):
    mgr = getattr(request.app.state, "entity_manager", None)
    if not mgr:
        raise HTTPException(status_code=503, detail="实体管理器未初始化")
    return mgr


def _get_state_manager(request: Request):
    mgr = getattr(request.app.state, "state_manager", None)
    if not mgr:
        raise HTTPException(status_code=503, detail="状态管理器未初始化")
    return mgr


async def _prepare_context(
    project_id: str,
    chapter_number: int,
    entity_manager,
    state_manager,
) -> Dict[str, Any]:
    """准备审查所需的上下文"""
    context: Dict[str, Any] = {}

    from app.db.models import Project as ProjectModel, Chapter
    from app.services.writing_context import load_project_constraints, read_chapter_outline, format_chapter_outline
    context["known_settings"] = load_project_constraints(state_manager.db, project_id)
    with state_manager.db.get_session() as session:
        project = session.query(ProjectModel).filter_by(project_id=project_id).first()
        if project and project.config:
            g = project.config.get('genre', '') if isinstance(project.config, dict) else getattr(project.config, 'genre', '')
            context["genre"] = str(g.value) if hasattr(g, 'value') else str(g) if g else ''
        else:
            context["genre"] = ""
        chapter = session.query(Chapter).filter_by(project_id=project_id, chapter_number=chapter_number).first()
        outline = read_chapter_outline(chapter.chapter_outline) if chapter else None
        if outline:
            context["chapter_outline"] = format_chapter_outline(outline)

    try:
        characters = await entity_manager.list_entities(
            project_id=project_id, entity_type="character"
        )
        context["character_profiles"] = "\n".join([
            f"- {c['name']}: {c.get('description', '无描述')}"
            for c in characters
        ])
    except Exception:
        context["character_profiles"] = ""

    try:
        project_state = await state_manager.load_state(project_id)
        tracker = project_state.strand_tracker
        recent = tracker.recent_chapters[-10:] if tracker.recent_chapters else []
        total = len(recent) or 1
        quest_count = sum(1 for r in recent if r.strand.value == "quest")
        fire_count = sum(1 for r in recent if r.strand.value == "fire")
        constellation_count = sum(1 for r in recent if r.strand.value == "constellation")
        context["pacing_data"] = {
            "recent_strands": "\n".join([
                f"第{r.chapter}章: {r.strand.value}"
                for r in tracker.recent_chapters[-10:]
            ]),
            "quest_ratio": round(quest_count / total * 100, 1),
            "fire_ratio": round(fire_count / total * 100, 1),
            "constellation_ratio": round(constellation_count / total * 100, 1),
            "pacing_warnings": tracker.warnings,
        }
    except Exception:
        context["pacing_data"] = {}

    if chapter_number > 1:
        import os
        from app.db.models import Chapter as ChapterModel
        try:
            with state_manager.db.get_session() as session:
                prev = session.query(ChapterModel).filter(
                    ChapterModel.project_id == project_id,
                    ChapterModel.chapter_number == chapter_number - 1,
                ).first()
                if prev and prev.file_path and os.path.exists(prev.file_path):
                    with open(prev.file_path, "r", encoding="utf-8") as f:
                        content = f.read()
                        context["previous_ending"] = content[-300:] if len(content) > 300 else content
                else:
                    context["previous_ending"] = ""
        except Exception:
            context["previous_ending"] = ""
    else:
        context["previous_ending"] = ""

    return context


def _merge_results(quality_result: Dict, genre_result: Optional[Dict]) -> Dict:
    total_score = quality_result.get("total_score", 0)
    dimension_scores = quality_result.get("dimension_scores", {})

    if genre_result and genre_result.get("genre_score"):
        dimension_scores["genre"] = {
            "overall_score": genre_result.get("genre_score", 0),
            "pass": genre_result.get("pass", True),
            "issues": genre_result.get("issues", []),
            "metrics": genre_result.get("metrics", {}),
            "summary": genre_result.get("summary", ""),
        }
        genre_score = genre_result.get("genre_score", 0)
        if total_score > 0:
            total_score = round(total_score * 0.9 + genre_score * 0.1, 1)

    key_issues = list(quality_result.get("key_issues", []))
    suggestions = list(quality_result.get("suggestions", []))
    if genre_result:
        for issue in genre_result.get("issues", []):
            if isinstance(issue, dict):
                key_issues.append(issue.get("description", str(issue)))
                if issue.get("suggestion"):
                    suggestions.append(issue["suggestion"])

    if total_score >= 90:
        assessment = "优秀"
    elif total_score >= 80:
        assessment = "良好"
    elif total_score >= 70:
        assessment = "及格"
    elif total_score >= 60:
        assessment = "需改进"
    else:
        assessment = "不及格"

    return {
        "total_score": total_score,
        "dimension_scores": dimension_scores,
        "overall_assessment": assessment,
        "key_issues": key_issues[:5],
        "suggestions": suggestions[:5],
    }


@router.post("/chapters/{chapter_number:int}/review")
async def review_chapter(
    project_id: str,
    chapter_number: int,
    request_body: Dict[str, Any],
    request: Request,
):
    """POST /api/v1/projects/{project_id}/chapters/{chapter_number}/review"""
    try:
        chapter_content = request_body.get("content", "")
        if not chapter_content:
            raise HTTPException(status_code=400, detail="章节内容不能为空")

        quality_agent = _get_quality_agent(request)
        genre_agent = _get_genre_agent(request)
        entity_manager = _get_entity_manager(request)
        state_manager = _get_state_manager(request)

        context = await _prepare_context(
            project_id, chapter_number, entity_manager, state_manager
        )
        supplied_context = request_body.get("context")
        if isinstance(supplied_context, dict):
            # 用户补充可覆盖参考信息，但不能移除项目设定和本章章纲。
            context.update({key: value for key, value in supplied_context.items() if key not in ("known_settings", "chapter_outline")})

        genre = context.get("genre", "")

        quality_task = quality_agent.analyze(
            chapter_content=chapter_content,
            chapter_number=chapter_number,
            context=context,
        )
        genre_task = genre_agent.analyze(
            chapter_content=chapter_content,
            genre=genre,
            chapter_number=chapter_number,
        )

        quality_result, genre_result = await asyncio.gather(quality_task, genre_task)
        result = _merge_results(quality_result, genre_result)
        return {"success": True, "data": result}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"审查章节失败: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"审查失败: {str(e)}")


@router.get("/chapters/{chapter_number:int}/review")
async def get_review(
    project_id: str,
    chapter_number: int,
    request: Request,
):
    """GET /api/v1/projects/{project_id}/chapters/{chapter_number}/review"""
    try:
        from app.db.models import ReviewMetric, Chapter
        from sqlalchemy import and_
        entity_manager = _get_entity_manager(request)
        dimension_scores = {}
        total = 0
        assessment = ""
        issues = []
        reviewed_at = None

        with entity_manager.db.get_session() as session:
            metric = (
                session.query(ReviewMetric)
                .join(Chapter, ReviewMetric.chapter_id == Chapter.chapter_id)
                .filter(and_(
                    Chapter.project_id == project_id,
                    Chapter.chapter_number == chapter_number,
                ))
                .order_by(ReviewMetric.created_at.desc())
                .first()
            )
            if not metric:
                session.expunge_all()
            else:
                if metric.consistency_score is not None:
                    dimension_scores["consistency"] = metric.consistency_score
                if metric.ooc_score is not None:
                    dimension_scores["ooc"] = metric.ooc_score
                if metric.pacing_score is not None:
                    dimension_scores["pacing"] = metric.pacing_score
                if metric.reading_power is not None:
                    dimension_scores["reading_power"] = metric.reading_power

                scores = list(dimension_scores.values())
                total = sum(scores) / len(scores) if scores else 0

                if total >= 90:
                    assessment = "优秀"
                elif total >= 80:
                    assessment = "良好"
                elif total >= 70:
                    assessment = "及格"
                elif total >= 60:
                    assessment = "需改进"
                else:
                    assessment = "不及格"

                issues = metric.issues or [] if isinstance(metric.issues, list) else []
                reviewed_at = metric.created_at.isoformat() if metric.created_at else None

        if not reviewed_at:
            raise HTTPException(status_code=404, detail="审查结果不存在")

        return {"success": True, "data": {
            "total_score": round(total, 1),
            "dimension_scores": dimension_scores,
            "overall_assessment": assessment,
            "key_issues": issues,
            "suggestions": [],
            "reviewed_at": reviewed_at,
        }}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取审查结果失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
