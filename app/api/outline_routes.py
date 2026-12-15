"""
大纲相关路由
挂载于 /api/v1/projects/{project_id}
"""
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from loguru import logger

from app.services.project_manager import ProjectManager
from app.services.chapter_generator import ChapterGenerator

router = APIRouter(tags=["outlines"])


def get_volume_structure_generator(request: Request):
    gen = getattr(request.app.state, "volume_structure_generator", None)
    if not gen:
        raise HTTPException(status_code=503, detail="分卷结构生成器未初始化")
    return gen


class GenerateVolumeStructureRequest(BaseModel):
    target_chapters: int = 100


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


def get_overall_outline_generator(request: Request):
    gen = getattr(request.app.state, "overall_outline_generator", None)
    if not gen:
        raise HTTPException(status_code=503, detail="总纲生成器未初始化")
    return gen


class GenerateOutlineRequest(BaseModel):
    num_chapters: int = 10


class ChapterData(BaseModel):
    chapter_number: int
    title: str
    word_count: Optional[int] = 0


class SaveOutlineRequest(BaseModel):
    outline: Dict[str, Any]
    chapters: List[ChapterData]
    # 可选：大纲编辑器的 markdown 真源。前端 OutlineWorkspace 把编辑器内容放在
    # outline.content 里提交；提供它时应原样持久化，且不再用空 sections 覆盖已有结构。
    content: Optional[str] = None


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
            # markdown 真源：优先取顶层字段，其次取 outline.content
            # （前端 OutlineWorkspace 把编辑器内容放在 outline.content 中提交）
            incoming_content = request_body.content
            if incoming_content is None:
                incoming_content = outline_data.get("content")

            existing = session.query(DBOutline).filter_by(project_id=project_id).first()
            if existing:
                existing.title = outline_data.get("title", existing.title)
                existing.theme = outline_data.get("theme", existing.theme)
                existing.core_conflict = outline_data.get("core_conflict", existing.core_conflict)
                # 仅在调用方**确实带了** sections 时才覆盖，避免把已有结构化大纲清空
                if "sections" in outline_data and outline_data.get("sections"):
                    existing.sections = outline_data["sections"]
                if incoming_content is not None:
                    existing.content = incoming_content
            else:
                outline = DBOutline(
                    outline_id=f"out_{uuid.uuid4().hex[:8]}",
                    project_id=project_id,
                    title=outline_data.get("title", "未命名大纲"),
                    theme=outline_data.get("theme", ""),
                    core_conflict=outline_data.get("core_conflict", ""),
                    sections=outline_data.get("sections", []),
                    content=incoming_content or "",
                    created_at=datetime.now()
                )
                session.add(outline)

            # 更新已有章节或创建新章节（不再做全量删除）
            for chapter_data in request_body.chapters:
                existing_ch = session.query(DBChapter).filter_by(
                    project_id=project_id, chapter_number=chapter_data.chapter_number
                ).first()
                if existing_ch:
                    existing_ch.title = chapter_data.title
                    existing_ch.volume_id = volume_map.get(chapter_data.chapter_number)
                    if not existing_ch.word_count:
                        existing_ch.word_count = chapter_data.word_count or 0
                    if not existing_ch.status or existing_ch.status == "draft":
                        existing_ch.status = "draft"
                else:
                    chapter = DBChapter(
                        chapter_id=f"chap_{uuid.uuid4().hex[:8]}",
                        project_id=project_id,
                        chapter_number=chapter_data.chapter_number,
                        title=chapter_data.title,
                        status="draft",
                        word_count=chapter_data.word_count or 0,
                        volume_id=volume_map.get(chapter_data.chapter_number),
                        # 不预置文件路径：正文文件由 ChapterStore 在**第一次写入**时按
                        # chapter_id 生成（versions/<chapter_id>/vNNNNNN.md）。
                        # 以前这里预先写死 chapter_NNNN.md，章号一改就指向不存在的文件。
                        file_path="",
                        created_at=datetime.now()
                    )
                    session.add(chapter)
            session.commit()

        warning = None
        rag = getattr(getattr(chapter_generator, "context_agent", None), "rag_engine", None)
        if rag:
            try:
                await rag.sync_outline_index(project_id)
            except Exception as e:
                logger.warning(f"总纲已保存，但向量索引同步失败: {e}")
                warning = "总纲已保存到 SQLite，但向量索引同步失败"
        result = {"success": True, "message": f"保存成功，共 {len(request_body.chapters)} 个章节"}
        if warning:
            result["warning"] = warning
        return result
    except Exception as e:
        logger.error(f"保存大纲失败: {e}")
        raise HTTPException(status_code=500, detail=f"保存失败: {str(e)}")


@router.get("/outline/{outline_id}")
async def get_outline(
    project_id: str,
    outline_id: str,
    chapter_generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/outline/{outline_id}"""
    try:
        from app.db import Outline as DBOutline
        outline_data = None
        with chapter_generator.db.get_session() as session:
            outline = session.query(DBOutline).filter_by(outline_id=outline_id).first()
            if outline:
                outline_data = {
                    "outline_id": outline.outline_id,
                    "project_id": outline.project_id,
                    "title": outline.title,
                    "theme": outline.theme,
                    "core_conflict": outline.core_conflict,
                    "sections": outline.sections,
                    # 与 GET /outline 保持一致：优先返回持久化的 markdown 真源
                    "content": getattr(outline, "content", None) or "",
                    "created_at": outline.created_at.isoformat() if outline.created_at else None,
                }
                session.expunge_all()
        if not outline_data:
            raise HTTPException(status_code=404, detail="大纲不存在")
        return {"success": True, "data": outline_data}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取大纲失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取大纲失败: {str(e)}")


@router.get("/outline/{outline_id}/chapters/{chapter_number}")
async def get_chapter_outline(
    project_id: str,
    outline_id: str,
    chapter_number: int,
    chapter_generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/outline/{outline_id}/chapters/{chapter_number}"""
    try:
        from app.db import Outline as DBOutline
        chapter_data = None
        with chapter_generator.db.get_session() as session:
            outline = session.query(DBOutline).filter_by(outline_id=outline_id).first()
            if outline:
                sections = outline.sections or []
                for section in sections:
                    if isinstance(section, str):
                        import json as _j
                        try: section = _j.loads(section)
                        except: continue
                    if not isinstance(section, dict): continue
                    for chapter in section.get("chapters", []):
                        if chapter.get("chapter_number") == chapter_number:
                            chapter_data = chapter
                            break
                    if chapter_data: break
                session.expunge_all()
        if not outline:
            raise HTTPException(status_code=404, detail="大纲不存在")
        if not chapter_data:
            raise HTTPException(status_code=404, detail="章节大纲不存在")
        return {"success": True, "data": chapter_data}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取章节大纲失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取章节大纲失败: {str(e)}")


# ── 细纲 ──

@router.get("/detailed-outline")
async def get_detailed_outline(
    project_id: str,
    chapter_generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """GET /api/v1/projects/{project_id}/detailed-outline"""
    try:
        import json as _json
        from app.db import DetailedOutline as DBDetailedOutline
        with chapter_generator.db.get_session() as session:
            d = (
                session.query(DBDetailedOutline)
                .filter_by(project_id=project_id)
                .order_by(DBDetailedOutline.created_at.desc())
                .first()
            )
            if not d:
                return {"success": True, "data": None}
            # content 优先取持久化真源列；仅为兼容旧数据才回退到 json.dumps(sections)
            sections_text = (
                d.content
                if getattr(d, "content", None)
                else (_json.dumps(d.sections, ensure_ascii=False, indent=2) if d.sections else "")
            )
            return {"success": True, "data": {
                "detailed_id": d.detailed_outline_id,
                "project_id": d.project_id,
                "outline_id": d.outline_id,
                "sections": d.sections,
                "content": sections_text,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }}
    except Exception as e:
        logger.error(f"获取细纲失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/detailed-outline")
async def save_detailed_outline(
    project_id: str,
    request_body: UpdateOutlineContentRequest,
    chapter_generator: ChapterGenerator = Depends(get_chapter_generator)
):
    """PUT /api/v1/projects/{project_id}/detailed-outline"""
    try:
        import uuid as _uuid
        import json as _json
        from datetime import datetime
        from app.db import DetailedOutline as DBDetailedOutline
        from app.db import Outline as DBOutline

        # content 是 markdown 真源，原样持久化。
        # 旧逻辑无条件执行 json.loads(content)，markdown 解析失败后会被改写成
        # {"raw_text": "..."} 并覆盖 sections —— 一次保存就永久丢失结构化细纲。
        # 现在仅当 content 本身是合法 JSON（调用方确实在传结构化数据）时才据此
        # 派生 sections；否则保持 sections 不变，只更新 content。
        sections_data = None
        try:
            _parsed = _json.loads(request_body.content)
            if isinstance(_parsed, (list, dict)):
                sections_data = _parsed
        except (_json.JSONDecodeError, TypeError):
            sections_data = None

        with chapter_generator.db.get_session() as session:
            outline_row = (
                session.query(DBOutline)
                .filter_by(project_id=project_id)
                .order_by(DBOutline.created_at.desc())
                .first()
            )
            outline_id = outline_row.outline_id if outline_row else None

            existing = (
                session.query(DBDetailedOutline)
                .filter_by(project_id=project_id)
                .first()
            )
            if existing:
                if sections_data is not None:
                    existing.sections = sections_data
                existing.content = request_body.content
                existing.outline_id = outline_id or existing.outline_id
                session.commit()
                return {"success": True, "data": {"detailed_id": existing.detailed_outline_id, "project_id": project_id}}
            else:
                d = DBDetailedOutline(
                    detailed_outline_id=f"detail_{_uuid.uuid4().hex[:8]}",
                    project_id=project_id,
                    outline_id=outline_id or "",
                    sections=sections_data if sections_data is not None else [],
                    content=request_body.content,
                    created_at=datetime.now(),
                )
                session.add(d)
                session.commit()
                return {"success": True, "data": {"detailed_id": d.detailed_outline_id, "project_id": project_id}}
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


# ── 分卷结构（Layer 2: VolumeStructureGenerator）──

@router.get("/volume-structure")
async def get_volume_structure(
    project_id: str,
    request: Request,
):
    """GET /api/v1/projects/{project_id}/volume-structure — 获取分卷结构"""
    try:
        from app.db import Volume as DBVolume
        db = getattr(request.app.state, "db", None)
        if not db:
            raise HTTPException(status_code=503, detail="数据库未初始化")
        with db.get_session() as session:
            volumes = (
                session.query(DBVolume)
                .filter_by(project_id=project_id)
                .order_by(DBVolume.volume_number)
                .all()
            )
            return {
                "success": True,
                "data": {
                    "volumes": [
                        {
                            "volume_id": v.volume_id,
                            "volume_number": v.volume_number,
                            "title": v.title,
                            "chapter_start": v.chapter_start,
                            "chapter_end": v.chapter_end,
                            "core_conflict": getattr(v, "core_conflict", ""),
                            "climax": getattr(v, "climax", ""),
                        }
                        for v in volumes
                    ],
                    "total_volumes": len(volumes),
                },
            }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取分卷结构失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/volume-structure/generate")
async def generate_volume_structure(
    project_id: str,
    req_body: GenerateVolumeStructureRequest,
    request: Request,
    vol_gen=Depends(get_volume_structure_generator),
):
    """POST /api/v1/projects/{project_id}/volume-structure/generate — 生成分卷结构（SSE流式）"""
    from fastapi.responses import StreamingResponse
    import json as _json

    logger.info(f"生成分卷结构: project_id={project_id}")

    async def _generate():
        try:
            yield f"data: {_json.dumps({'type': 'start', 'message': '开始生成分卷结构...'}, ensure_ascii=False)}\n\n"

            from app.db import Outline as DBOutline
            db = getattr(request.app.state, "db", None)
            if not db:
                yield f"data: {_json.dumps({'type': 'error', 'message': '数据库未初始化'}, ensure_ascii=False)}\n\n"
                return
            with db.get_session() as session:
                outline = (
                    session.query(DBOutline)
                    .filter_by(project_id=project_id)
                    .order_by(DBOutline.created_at.desc())
                    .first()
                )
            if not outline:
                yield f"data: {_json.dumps({'type': 'error', 'message': '请先生成总纲'}, ensure_ascii=False)}\n\n"
                return

            overall_outline = {
                "title": outline.title,
                "theme": outline.theme,
                "core_conflict": outline.core_conflict,
                "story_arc": outline.sections,
            }

            yield f"data: {_json.dumps({'type': 'progress', 'message': f'基于总纲规划 {req_body.target_chapters} 章分卷结构...'}, ensure_ascii=False)}\n\n"

            result = await vol_gen.generate(
                project_id=project_id,
                overall_outline=overall_outline,
                target_chapters=req_body.target_chapters,
            )

            yield f"data: {_json.dumps({'type': 'complete', 'data': result}, ensure_ascii=False)}\n\n"
            logger.info(f"分卷结构生成完成: {project_id}")

        except Exception as e:
            logger.error(f"生成分卷结构失败: {e}")
            yield f"data: {_json.dumps({'type': 'error', 'message': str(e)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(_generate(), media_type="text/event-stream")
