"""
章节相关路由 - Phase 3 DAG 编排版
挂载于 /api/v1/projects/{project_id}/chapters
"""
import json
from fastapi import APIRouter, HTTPException, Request, Depends
from fastapi.responses import StreamingResponse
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
    content: str = ""
    title: Optional[str] = None
    chapter_outline: Optional[str] = None  # 章纲 Markdown 文本


class ReorderRequest(BaseModel):
    chapter_order: List[int]


# ── 生成 ──

# @router.post("/generate")  # 已废弃，替换为 /generate/stream
# async def generate_chapter(
#     ...
# )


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
            title=request_body.title,
            chapter_outline=request_body.chapter_outline,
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


@router.get("/{chapter_number:int}/versions")
async def list_chapter_versions(
    project_id: str,
    chapter_number: int,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/chapters/{chapter_number}/versions

    某章的历史版本（每次覆盖保存前的自动快照）。用于"找回被误改的正文"和选择对比基线。
    """
    try:
        versions = await generator.list_versions(project_id, chapter_number)
        return {"success": True, "data": {"chapter_number": chapter_number, "versions": versions}}
    except Exception as e:
        logger.error(f"获取章节版本失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取章节版本失败: {str(e)}")


@router.get("/{chapter_number:int}/versions/diff")
async def diff_chapter_versions(
    project_id: str,
    chapter_number: int,
    from_version: int = 0,
    to_version: int = 0,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET .../chapters/{n}/versions/diff?from_version=2&to_version=4

    两个版本之间的前后对比（`to_version=0` 表示与**当前正文**对比）。
    用户要能像审代码一样审阅 AI 改了什么，而不是只看到"字数变了"。
    """
    from app.core.text_diff import diff_report, diff_summary

    if from_version <= 0:
        raise HTTPException(status_code=400, detail="请提供 from_version（要对比的历史版本号）")
    try:
        before = await generator.get_version_content(project_id, chapter_number, from_version)
        if to_version > 0:
            after = await generator.get_version_content(project_id, chapter_number, to_version)
            after_label = f"v{to_version}"
        else:
            chapter = await generator.get_chapter_by_number(project_id, chapter_number)
            if not chapter:
                raise HTTPException(status_code=404, detail="章节不存在")
            after = chapter.get("content", "") or ""
            after_label = "当前正文"
        report = diff_report(before, after)
        return {
            "success": True,
            "data": {
                "chapter_number": chapter_number,
                "before": f"v{from_version}",
                "after": after_label,
                "summary": diff_summary(report),
                "diff": report,
            },
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"版本对比失败: {e}")
        raise HTTPException(status_code=500, detail=f"版本对比失败: {str(e)}")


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


# ── 章纲 SSE 生成 ──

class GenerateChapterOutlineRequest(BaseModel):
    user_input: str = ""


@router.post("/{chapter_number}/outline/generate")
async def generate_chapter_outline_sse(
    project_id: str,
    chapter_number: int,
    request_body: GenerateChapterOutlineRequest,
    request: Request,
):
    """POST /api/v1/projects/{project_id}/chapters/{chapter_number}/outline/generate
    SSE 流式生成单章章纲"""
    chapter_outline_gen = getattr(request.app.state, "chapter_outline_generator", None)
    if not chapter_outline_gen:
        raise HTTPException(status_code=503, detail="章纲生成器未初始化")

    async def _generate():
        try:
            yield f"data: {json.dumps({'type': 'progress', 'data': {'message': '正在分析章节上下文...'}})}\n\n"

            # 读取分卷结构传给章纲生成器
            volume_structure = None
            try:
                vol_gen = getattr(request.app.state, "volume_structure_generator", None)
                if vol_gen and vol_gen.db:
                    from app.db.models import Volume, BeatSheet as BS
                    with vol_gen.db.get_session() as s:
                        vols = s.query(Volume).filter_by(project_id=project_id).order_by(Volume.volume_number).all()
                        if vols:
                            # 从 BeatSheet 读取 core_task
                            volume_tasks = {}
                            for bs in s.query(BS).filter(BS.volume_id.in_([v.volume_id for v in vols])).all():
                                if bs.core_task:
                                    volume_tasks[bs.volume_id] = bs.core_task

                            volume_structure = {"volumes": [
                                {"volume_number": v.volume_number, "title": v.title,
                                 "chapter_start": v.chapter_start, "chapter_end": v.chapter_end,
                                 "core_task": volume_tasks.get(v.volume_id, ""),
                                 "core_conflict": v.core_conflict,
                                 "timeline": getattr(v, 'timeline', [])}
                                for v in vols
                            ]}
                        s.expunge_all()
            except Exception:
                pass

            outline_data = await chapter_outline_gen.generate(
                project_id=project_id,
                chapter_number=chapter_number,
                volume_structure=volume_structure,
                user_input=request_body.user_input,
            )

            # 持久化章纲到 DB
            saved = await chapter_outline_gen.save_chapter_outline(project_id, chapter_number, outline_data)
            if not saved:
                raise RuntimeError("章纲保存失败，请确认章节存在后重试")

            yield f"data: {json.dumps({'type': 'complete', 'data': {'outline': outline_data}})}\n\n"

        except Exception as e:
            logger.error(f"章纲生成失败: {e}")
            yield f"data: {json.dumps({'type': 'error', 'data': {'message': str(e)}})}\n\n"

    return StreamingResponse(_generate(), media_type="text/event-stream")
