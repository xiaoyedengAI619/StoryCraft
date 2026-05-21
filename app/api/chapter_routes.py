"""
章节相关路由 - Phase 3 DAG 编排版
挂载于 /api/v1/projects/{project_id}/chapters
"""
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from loguru import logger

from app.services.chapter_generator import ChapterGenerator

router = APIRouter(tags=["chapters"])


def get_chapter_generator(request: Request) -> ChapterGenerator:
    generator = getattr(request.app.state, "chapter_generator", None)
    if not generator:
        raise HTTPException(status_code=503, detail="章节生成器未初始化")
    return generator


class GenerateChapterRequest(BaseModel):
    chapter_number: int
    outline_id: Optional[str] = None


class CreateChapterRequest(BaseModel):
    chapter_number: int
    title: str = ""
    content: str = ""


class UpdateChapterRequest(BaseModel):
    content: str
    title: Optional[str] = None


class ReorderRequest(BaseModel):
    chapter_order: List[int]


# ── 生成 ──

@router.post("/generate")
async def generate_chapter(
    project_id: str,
    request_body: GenerateChapterRequest,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """POST /api/v1/projects/{project_id}/chapters/generate"""
    try:
        result = await generator.generate_chapter(
            project_id=project_id,
            chapter_number=request_body.chapter_number,
            outline_id=request_body.outline_id
        )
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"生成章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"生成章节失败: {str(e)}")


# ── CRUD ──

@router.post("")
async def create_chapter(
    project_id: str,
    request_body: CreateChapterRequest,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """POST /api/v1/projects/{project_id}/chapters"""
    try:
        result = await generator.create_chapter(
            project_id=project_id,
            chapter_number=request_body.chapter_number,
            title=request_body.title,
            content=request_body.content
        )
        return {"success": True, "data": result}
    except Exception as e:
        logger.error(f"创建章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"创建章节失败: {str(e)}")


@router.put("/reorder")
async def reorder_chapters(
    project_id: str,
    request_body: ReorderRequest,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """PUT /api/v1/projects/{project_id}/chapters/reorder"""
    try:
        await generator.reorder_chapters(project_id, request_body.chapter_order)
        return {"success": True, "data": None}
    except Exception as e:
        logger.error(f"重排章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"重排章节失败: {str(e)}")


@router.get("/{chapter_number:int}")
async def get_chapter_by_number(
    project_id: str,
    chapter_number: int,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/chapters/{chapter_number}"""
    try:
        chapter = await generator.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            raise HTTPException(status_code=404, detail="章节不存在")
        return {"success": True, "data": chapter}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取章节失败: {str(e)}")


@router.put("/{chapter_number:int}")
async def update_chapter_by_number(
    project_id: str,
    chapter_number: int,
    request_body: UpdateChapterRequest,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """PUT /api/v1/projects/{project_id}/chapters/{chapter_number}"""
    try:
        chapter = await generator.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            raise HTTPException(status_code=404, detail="章节不存在")
        result = await generator.update_chapter(
            chapter_id=chapter["chapter_id"],
            content=request_body.content,
            title=request_body.title
        )
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"更新章节失败: {str(e)}")


@router.delete("/{chapter_number:int}")
async def delete_chapter_by_number(
    project_id: str,
    chapter_number: int,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """DELETE /api/v1/projects/{project_id}/chapters/{chapter_number}"""
    try:
        chapter = await generator.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            raise HTTPException(status_code=404, detail="章节不存在")
        await generator.delete_chapter(chapter["chapter_id"])
        return {"success": True, "data": None}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"删除章节失败: {str(e)}")


@router.get("/{chapter_number:int}/rag-context")
async def get_chapter_rag_context(
    project_id: str,
    chapter_number: int,
    request: Request,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/chapters/{chapter_number}/rag-context"""
    try:
        chapter = await generator.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            raise HTTPException(status_code=404, detail="章节不存在")

        rag = getattr(request.app.state, "rag_engine", None)
        if not rag:
            return {"success": True, "data": {"contexts": [], "source": "unavailable"}}

        query = chapter.get("summary") or chapter.get("title") or f"第{chapter_number}章"
        ctx = await rag.retrieve_knowledge(query=query, novel_id=project_id, top_k=5)
        contexts = [
            {"content": c["content"][:500], "type": "lore", "metadata": c.get("metadata", {})}
            for c in ctx.lore_chunks
        ] + [
            {"content": c["content"][:500], "type": "history", "metadata": c.get("metadata", {})}
            for c in ctx.history_chunks
        ]
        return {"success": True, "data": {"contexts": contexts}}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取 RAG 上下文失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取 RAG 上下文失败: {str(e)}")


# ── 通过 chapter_id 访问（向后兼容，内部使用） ──

@router.get("/id/{chapter_id}")
async def get_chapter(
    chapter_id: str,
    include_content: bool = True,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/chapters/id/{chapter_id}"""
    try:
        chapter = await generator.get_chapter(chapter_id)
        if not chapter:
            raise HTTPException(status_code=404, detail="章节不存在")
        if not include_content:
            chapter.pop("content", None)
        return {"success": True, "data": chapter}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取章节失败: {str(e)}")


@router.put("/id/{chapter_id}")
async def update_chapter(
    chapter_id: str,
    request_body: UpdateChapterRequest,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """PUT /api/v1/projects/{project_id}/chapters/id/{chapter_id}"""
    try:
        result = await generator.update_chapter(
            chapter_id=chapter_id,
            content=request_body.content,
            title=request_body.title
        )
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"更新章节失败: {str(e)}")
