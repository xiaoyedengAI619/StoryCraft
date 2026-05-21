"""
大纲相关路由
挂载于 /api/v1/projects/{project_id}
"""
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from loguru import logger

from app.services.outline_generator import OutlineGenerator
from app.services.project_manager import ProjectManager
from app.services.chapter_generator import ChapterGenerator

router = APIRouter(tags=["outlines"])


def get_outline_generator(request: Request) -> OutlineGenerator:
    generator = getattr(request.app.state, "outline_generator", None)
    if not generator:
        raise HTTPException(status_code=503, detail="大纲生成器未初始化")
    return generator


def get_project_manager(request: Request) -> ProjectManager:
    manager = getattr(request.app.state, "project_manager", None)
    if not manager:
        raise HTTPException(status_code=503, detail="项目管理器未初始化")
    return manager


def get_chapter_generator(request: Request) -> ChapterGenerator:
    generator = getattr(request.app.state, "chapter_generator", None)
    if not generator:
        raise HTTPException(status_code=503, detail="章节生成器未初始化")
    return generator


class GenerateOutlineRequest(BaseModel):
    num_chapters: int = 10


class ChapterData(BaseModel):
    chapter_number: int
    title: str
    word_count: Optional[int] = 0


class SaveOutlineRequest(BaseModel):
    outline: Dict[str, Any]
    chapters: List[ChapterData]


class UpdateOutlineContentRequest(BaseModel):
    content: str


# ── 大纲 CRUD ──

@router.put("/outline")
async def save_outline(
    project_id: str,
    request_body: SaveOutlineRequest,
    chapter_generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """PUT /api/v1/projects/{project_id}/outline"""
    try:
        from app.db import Chapter as DBChapter, Outline as DBOutline
        from datetime import datetime
        import uuid

        db = chapter_generator.db

        volume_map = {}
        for chapter_data in request_body.chapters:
            vid = await chapter_generator._resolve_volume_id(
                project_id, chapter_data.chapter_number
            )
            volume_map[chapter_data.chapter_number] = vid

        with db.get_session() as session:
            outline_data = request_body.outline
            existing = session.query(DBOutline).filter_by(project_id=project_id).first()
            if existing:
                existing.title = outline_data.get("title", existing.title)
                existing.theme = outline_data.get("theme", existing.theme)
                existing.core_conflict = outline_data.get("core_conflict", existing.core_conflict)
                existing.sections = outline_data.get("sections", existing.sections)
            else:
                outline = DBOutline(
                    outline_id=f"out_{uuid.uuid4().hex[:8]}",
                    project_id=project_id,
                    title=outline_data.get("title", "未命名大纲"),
                    theme=outline_data.get("theme", ""),
                    core_conflict=outline_data.get("core_conflict", ""),
                    sections=outline_data.get("sections", []),
                    created_at=datetime.now()
                )
                session.add(outline)

            session.query(DBChapter).filter_by(project_id=project_id).delete()
            for chapter_data in request_body.chapters:
                chapter = DBChapter(
                    chapter_id=f"chap_{uuid.uuid4().hex[:8]}",
                    project_id=project_id,
                    chapter_number=chapter_data.chapter_number,
                    title=chapter_data.title,
                    status="draft",
                    word_count=chapter_data.word_count or 0,
                    volume_id=volume_map.get(chapter_data.chapter_number),
                    file_path=f"./projects/{project_id}/chapters/chapter_{chapter_data.chapter_number:04d}.md",
                    created_at=datetime.now()
                )
                session.add(chapter)
            session.commit()

        return {"success": True, "message": f"保存成功，共 {len(request_body.chapters)} 个章节"}
    except Exception as e:
        logger.error(f"保存大纲失败: {e}")
        raise HTTPException(status_code=500, detail=f"保存失败: {str(e)}")


@router.get("/outline/{outline_id}")
async def get_outline(
    outline_id: str,
    generator: OutlineGenerator = Depends(get_outline_generator)
):
    """GET /api/v1/projects/{project_id}/outline/{outline_id}"""
    try:
        outline = await generator.get_outline(outline_id)
        if not outline:
            raise HTTPException(status_code=404, detail="大纲不存在")
        return {"success": True, "data": outline}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取大纲失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取大纲失败: {str(e)}")


@router.get("/outline/{outline_id}/chapters/{chapter_number}")
async def get_chapter_outline(
    outline_id: str,
    chapter_number: int,
    generator: OutlineGenerator = Depends(get_outline_generator)
):
    """GET /api/v1/projects/{project_id}/outline/{outline_id}/chapters/{chapter_number}"""
    try:
        chapter_outline = await generator.get_chapter_outline(
            outline_id=outline_id,
            chapter_number=chapter_number
        )
        if not chapter_outline:
            raise HTTPException(status_code=404, detail="章节大纲不存在")
        return {"success": True, "data": chapter_outline}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取章节大纲失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取章节大纲失败: {str(e)}")


# ── 细纲 ──

@router.get("/detailed-outline")
async def get_detailed_outline(
    project_id: str,
    generator: OutlineGenerator = Depends(get_outline_generator)
):
    """GET /api/v1/projects/{project_id}/detailed-outline"""
    try:
        result = await generator.get_detailed_outline(project_id)
        return {"success": True, "data": result}
    except Exception as e:
        logger.error(f"获取细纲失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/detailed-outline")
async def save_detailed_outline(
    project_id: str,
    request_body: UpdateOutlineContentRequest,
    generator: OutlineGenerator = Depends(get_outline_generator)
):
    """PUT /api/v1/projects/{project_id}/detailed-outline"""
    try:
        result = await generator.save_detailed_outline(project_id, request_body.content)
        return {"success": True, "data": result}
    except Exception as e:
        logger.error(f"保存细纲失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── 字数预估与节奏 ──

@router.post("/estimate-words/{chapter_number}")
async def estimate_chapter_words(
    project_id: str,
    chapter_number: int,
    request: Request,
):
    """POST /api/v1/projects/{project_id}/estimate-words/{chapter_number}"""
    wcc = getattr(request.app.state, "word_count_controller", None)
    if not wcc:
        raise HTTPException(status_code=503, detail="字数控制器未初始化")
    estimate = await wcc.estimate_word_count(chapter_number=chapter_number)
    return {"success": True, "data": estimate}


@router.get("/rhythm-budget")
async def get_rhythm_budget(
    project_id: str,
    total_chapters: int = 100,
    min_words: int = 2500,
    max_words: int = 5000,
    request: Request = None,
):
    """GET /api/v1/projects/{project_id}/rhythm-budget"""
    wcc = getattr(request.app.state, "word_count_controller", None) if request else None
    if not wcc:
        raise HTTPException(status_code=503, detail="字数控制器未初始化")
    budgets = wcc.predict_rhythm(total_chapters, min_words, max_words)
    return {
        "success": True,
        "data": {
            "total_chapters": total_chapters,
            "budgets": [
                {
                    "chapter": b.chapter_number,
                    "range": b.chapter_range,
                    "min": b.target_min,
                    "max": b.target_max,
                    "suggested": b.suggested,
                    "density": b.density,
                    "stage": b.arc_stage,
                }
                for b in budgets
            ],
        },
    }
