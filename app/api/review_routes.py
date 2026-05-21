"""
章节审查路由
挂载于 /api/v1/projects/{project_id}
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from typing import Dict, Any
from loguru import logger

from app.services.chapter_review_service import ChapterReviewService

router = APIRouter(tags=["review"])


def get_review_service(request: Request) -> ChapterReviewService:
    service = getattr(request.app.state, "chapter_review_service", None)
    if not service:
        raise HTTPException(status_code=503, detail="章节审查服务未初始化")
    return service


@router.post("/chapters/{chapter_number:int}/review")
async def review_chapter(
    project_id: str,
    chapter_number: int,
    request_body: Dict[str, Any],
    review_service: ChapterReviewService = Depends(get_review_service)
):
    """POST /api/v1/projects/{project_id}/chapters/{chapter_number}/review"""
    try:
        chapter_content = request_body.get("content", "")
        if not chapter_content:
            raise HTTPException(status_code=400, detail="章节内容不能为空")

        result = await review_service.review_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_content=chapter_content,
            context=request_body.get("context")
        )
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
    review_service: ChapterReviewService = Depends(get_review_service)
):
    """GET /api/v1/projects/{project_id}/chapters/{chapter_number}/review"""
    try:
        result = await review_service.get_review(project_id, chapter_number)
        if not result:
            raise HTTPException(status_code=404, detail="审查结果不存在")
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取审查结果失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
