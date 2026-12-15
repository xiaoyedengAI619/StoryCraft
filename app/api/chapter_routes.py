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
from app.services.chapter_store import ConcurrentWriteConflict, StaleRevisionError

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
    # None = 本次不动正文；"" = 明确要求清空正文（旧写法用默认空串表示"不动"，
    # 于是清空正文会假成功：接口 200，重新加载旧正文还在）
    content: Optional[str] = None
    title: Optional[str] = None
    chapter_outline: Optional[str] = None  # 章纲 Markdown 文本
    # 读取接口返回的 `revision`，保存时原样回传（读-改-写基准）。
    # 以前这个模型没有这个字段：客户端即使传了也会被 pydantic 忽略（未声明的字段默认丢弃），
    # 于是"编辑器拿旧稿覆盖 AI 新稿"照样发生——存储层的事务内 CAS 挡不住整个编辑过程的过期。
    expected_revision: Optional[str] = None
    # 章纲的**独立**基准（读取接口返回的 `outline_revision`）。
    # 正文指纹只看正文文件：AI 改了章纲而正文没动时它不变，于是"编辑器拿旧章纲保存"
    # 会静默覆盖（2026-09 评审遗留项）。只在请求体确实带了 chapter_outline 时校验。
    expected_outline_revision: Optional[str] = None
    # **稳定章节 ID**：章号会被重排改变，而"章号 + 版本指纹（内容哈希）"都可能指向
    # 另一章（两章内容相同时哈希也相同）。客户端把读取时拿到的 chapter_id 带回来，
    # 路由校验"这个章号现在还是那一章吗"，不是就 409 ——
    # 排队 3 秒后才执行的自动保存必须能在后端被拦下，光靠前端记账不算安全。
    chapter_id: Optional[str] = None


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
        synced = await generator.reorder_chapters(project_id, request_body.chapter_order)
        if synced is False:
            return {"success": True, "data": {"index_pending": True},
                    "message": "顺序已保存，检索索引待同步，请勿重复重排"}
        return {"success": True, "data": None}
    except ConcurrentWriteConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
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
    """PUT /api/v1/projects/{project_id}/chapters/{chapter_number}

    请求体可带：
    - `chapter_id`（读取接口返回的稳定 ID）：章号被重排改动后，同一个章号可能已经不是那一章；
    - `expected_revision`（读取接口返回的 `revision`）：它过期说明这一章在用户编辑期间被
      AI/别的会话改过。
    两者任一不匹配都返回 **409**，并且**一个字节都不写**——用户未保存的内容留在客户端，
    由用户决定怎么合并。只有章号是"排队后可能过期"的弱目标，所以稳定 ID 必须由后端校验。
    """
    try:
        chapter = await generator.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            raise HTTPException(status_code=404, detail="章节不存在")
        if request_body.chapter_id and request_body.chapter_id != chapter["chapter_id"]:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"章节顺序已变化：第 {chapter_number} 章现在是另一章"
                    f"（你保存的是 {request_body.chapter_id}，当前是 {chapter['chapter_id']}）。"
                    f"本次保存未写入任何内容，请重新加载后再保存。"
                ),
            )
        result = await generator.update_chapter(
            chapter_id=chapter["chapter_id"],
            content=request_body.content if request_body.content is not None else "",
            title=request_body.title,
            chapter_outline=request_body.chapter_outline,
            expected_revision=request_body.expected_revision,
            clear_content=request_body.content == "",
            expected_outline_revision=request_body.expected_outline_revision,
        )
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except (StaleRevisionError, ConcurrentWriteConflict) as e:
        # 乐观锁失败：基准过期（编辑期间被改）或事务内被抢先。统一 409，
        # 前端可据此提示"已被修改，请重新读取"，而不是当成普通 500。
        logger.warning(f"章节写入冲突: {e}")
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"更新章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"更新章节失败: {str(e)}")


@router.get("/deleted")
async def list_deleted_chapters(
    project_id: str,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/chapters/deleted —— 回收站

    删除章节只删记录，正文文件与版本历史都保留，所以删掉的章节可以在这里列出来并恢复。
    """
    try:
        items = await generator.list_deleted_chapters(project_id)
        return {"success": True, "data": {"chapters": items}}
    except Exception as e:
        logger.error(f"获取已删章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取已删章节失败: {str(e)}")


class RestoreChapterRequest(BaseModel):
    chapter_id: str
    # 不指定就放到现有最大章号之后；被占用会报错让用户自己选
    chapter_number: Optional[int] = None
    title: Optional[str] = None


@router.post("/restore")
async def restore_chapter(
    project_id: str,
    request_body: RestoreChapterRequest,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """POST /api/v1/projects/{project_id}/chapters/restore

    把删掉的章节恢复回来：内容取自它最新的一条版本记录，复用原 chapter_id（版本链不断），
    并走统一写入层落地成新版本。
    """
    try:
        result = await generator.restore_chapter(
            project_id=project_id,
            chapter_id=request_body.chapter_id,
            chapter_number=request_body.chapter_number,
            title=request_body.title,
        )
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"恢复章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"恢复章节失败: {str(e)}")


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
    project_id: str,
    chapter_id: str,
    include_content: bool = True,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/chapters/id/{chapter_id}

    `project_id` 必须参与校验：URL 里是 A 项目、ID 却是 B 项目的章节时，
    旧实现照样把 B 的正文读出来（处理函数连路径里的 project_id 都没接）。
    """
    try:
        chapter = await generator.get_chapter(chapter_id)
        if not chapter or chapter.get("project_id") != project_id:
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
    project_id: str,
    chapter_id: str,
    request_body: UpdateChapterRequest,
    generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """PUT /api/v1/projects/{project_id}/chapters/id/{chapter_id}

    这个入口以前只透传 ID / 正文 / 标题，于是：
    - `expected_revision` 被丢弃 → 旧稿仍能覆盖新稿；
    - `chapter_outline` 被丢弃 → 只改章纲会返回成功但什么都没存；
    - 请求体里的 `chapter_id` 不核对、路径里的 `project_id` 不核对 → 能改到别的项目。
    现在与按章号的入口同一套协议。
    """
    try:
        chapter = await generator.get_chapter(chapter_id)
        if not chapter or chapter.get("project_id") != project_id:
            raise HTTPException(status_code=404, detail="章节不存在")
        if request_body.chapter_id and request_body.chapter_id != chapter_id:
            raise HTTPException(
                status_code=409,
                detail=f"保存目标不一致：请求体是 {request_body.chapter_id}，路径是 {chapter_id}。本次未写入。",
            )
        result = await generator.update_chapter(
            chapter_id=chapter_id,
            content=request_body.content if request_body.content is not None else "",
            title=request_body.title,
            chapter_outline=request_body.chapter_outline,
            expected_revision=request_body.expected_revision,
            clear_content=request_body.content == "",
            expected_outline_revision=request_body.expected_outline_revision,
        )
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except (StaleRevisionError, ConcurrentWriteConflict) as e:
        logger.warning(f"章节写入冲突: {e}")
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"更新章节失败: {e}")
        raise HTTPException(status_code=500, detail=f"更新章节失败: {str(e)}")


# ── 章纲 SSE 生成 ──

class GenerateChapterOutlineRequest(BaseModel):
    user_input: str = ""
    chapter_id: Optional[str] = None
    expected_outline_revision: Optional[str] = None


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
    chapter_gen = get_chapter_generator(request)

    async def _generate():
        try:
            base = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
            if not base:
                raise ValueError("章节不存在，请先创建章节")
            if request_body.chapter_id is not None and request_body.chapter_id != base["chapter_id"]:
                raise ValueError("章节身份已变化，请重新读取后再生成")
            if (request_body.expected_outline_revision is not None
                    and request_body.expected_outline_revision != base["outline_revision"]):
                raise ValueError("章纲版本已过期，请重新读取后再生成")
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
            saved = await chapter_gen.update_chapter(
                base["chapter_id"], "", chapter_outline=outline_data,
                expected_outline_revision=base["outline_revision"],
            )
            if not saved:
                raise RuntimeError("章纲保存失败，请确认章节存在后重试")

            result = {"outline": outline_data, "chapter_id": saved["chapter_id"],
                      "outline_revision": saved["outline_revision"]}
            yield f"data: {json.dumps({'type': 'complete', 'data': result})}\n\n"

        except Exception as e:
            logger.error(f"章纲生成失败: {e}")
            yield f"data: {json.dumps({'type': 'error', 'data': {'message': str(e)}})}\n\n"

    return StreamingResponse(_generate(), media_type="text/event-stream")
