"""
卷级规划 API 路由
挂载于 /api/v1/projects/{project_id}/volumes
"""
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from loguru import logger

from app.services.volume_manager import VolumeManager


router = APIRouter(tags=["volumes"])


def get_volume_manager(request: Request) -> VolumeManager:
    manager = getattr(request.app.state, "volume_manager", None)
    if not manager:
        raise HTTPException(status_code=503, detail="卷管理器未初始化")
    return manager


class CreateVolumeRequest(BaseModel):
    volume_number: int
    title: str
    chapter_start: int
    chapter_end: int


class UpdateVolumeRequest(BaseModel):
    title: Optional[str] = None
    chapter_start: Optional[int] = None
    chapter_end: Optional[int] = None


class SaveBeatSheetRequest(BaseModel):
    core_conflict: Optional[str] = ""
    climax: Optional[str] = ""
    promise: Optional[Dict[str, Any]] = {}
    catalyst: Optional[Dict[str, Any]] = {}
    crisis_chain: Optional[List[Dict[str, Any]]] = []
    mid_reversal: Optional[Dict[str, Any]] = {}
    lowest_point: Optional[Dict[str, Any]] = {}
    payoff: Optional[Dict[str, Any]] = {}


class SaveTimelineRequest(BaseModel):
    timeline: List[Dict[str, Any]]


# ── CRUD ──

@router.post("")
async def create_volume(
    project_id: str,
    request_body: CreateVolumeRequest,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """POST /api/v1/projects/{project_id}/volumes"""
    try:
        volume = await manager.create_volume(
            project_id=project_id,
            volume_number=request_body.volume_number,
            title=request_body.title,
            chapter_start=request_body.chapter_start,
            chapter_end=request_body.chapter_end,
        )
        return {"success": True, "data": volume}
    except Exception as e:
        logger.error(f"创建卷失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("")
async def list_volumes(
    project_id: str,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """GET /api/v1/projects/{project_id}/volumes"""
    try:
        volumes = await manager.list_volumes(project_id)
        return {"success": True, "data": volumes}
    except Exception as e:
        logger.error(f"获取卷列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{volume_id}")
async def get_volume(
    project_id: str,
    volume_id: str,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """GET /api/v1/projects/{project_id}/volumes/{volume_id}"""
    volume = await manager.get_volume(volume_id)
    if not volume:
        raise HTTPException(status_code=404, detail="卷不存在")
    return {"success": True, "data": volume}


@router.put("/{volume_id}")
async def update_volume(
    project_id: str,
    volume_id: str,
    request_body: UpdateVolumeRequest,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """PUT /api/v1/projects/{project_id}/volumes/{volume_id}"""
    volume = await manager.update_volume(
        volume_id=volume_id,
        title=request_body.title,
        chapter_start=request_body.chapter_start,
        chapter_end=request_body.chapter_end,
    )
    if not volume:
        raise HTTPException(status_code=404, detail="卷不存在")
    return {"success": True, "data": volume}


@router.delete("/{volume_id}")
async def delete_volume(
    project_id: str,
    volume_id: str,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """DELETE /api/v1/projects/{project_id}/volumes/{volume_id}"""
    success = await manager.delete_volume(volume_id)
    if not success:
        raise HTTPException(status_code=404, detail="卷不存在")
    return {"success": True, "data": None}


# ── 节拍表 ──

@router.get("/{volume_id}/beats")
async def get_beat_sheet(
    project_id: str,
    volume_id: str,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """GET /api/v1/projects/{project_id}/volumes/{volume_id}/beats"""
    beat_sheet = await manager.get_beat_sheet(volume_id)
    if not beat_sheet:
        raise HTTPException(status_code=404, detail="卷不存在")
    return {"success": True, "data": beat_sheet}


@router.put("/{volume_id}/beats")
async def save_beat_sheet(
    project_id: str,
    volume_id: str,
    request_body: SaveBeatSheetRequest,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """PUT /api/v1/projects/{project_id}/volumes/{volume_id}/beats"""
    result = await manager.save_beat_sheet(
        volume_id=volume_id,
        data=request_body.model_dump(exclude_none=True),
    )
    if not result:
        raise HTTPException(status_code=404, detail="卷不存在")
    return {"success": True, "data": result}


# ── 时间线 ──

@router.get("/{volume_id}/timeline")
async def get_timeline(
    project_id: str,
    volume_id: str,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """GET /api/v1/projects/{project_id}/volumes/{volume_id}/timeline"""
    timeline = await manager.get_timeline(volume_id)
    if timeline is None:
        raise HTTPException(status_code=404, detail="卷不存在")
    return {"success": True, "data": timeline}


@router.put("/{volume_id}/timeline")
async def save_timeline(
    project_id: str,
    volume_id: str,
    request_body: SaveTimelineRequest,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """PUT /api/v1/projects/{project_id}/volumes/{volume_id}/timeline"""
    result = await manager.save_timeline(
        volume_id=volume_id,
        timeline=request_body.timeline,
    )
    if not result:
        raise HTTPException(status_code=404, detail="卷不存在")
    return {"success": True, "data": result}


# ── 章节分配 ──

@router.post("/{volume_id}/chapters/{chapter_number:int}")
async def assign_chapter(
    project_id: str,
    volume_id: str,
    chapter_number: int,
    manager: VolumeManager = Depends(get_volume_manager),
):
    """POST /api/v1/projects/{project_id}/volumes/{volume_id}/chapters/{chapter_number}"""
    # 按章节号查找 chapter_id
    from app.db import Chapter as DBChapter
    with manager.db.get_session() as session:
        ch = session.query(DBChapter).filter_by(
            project_id=project_id, chapter_number=chapter_number
        ).first()
        if not ch:
            raise HTTPException(status_code=404, detail="章节不存在")
        chapter_id = ch.chapter_id

    success = await manager.assign_chapter_to_volume(
        chapter_id=chapter_id,
        volume_id=volume_id,
    )
    if not success:
        raise HTTPException(status_code=404, detail="章节或卷不存在")
    return {"success": True, "data": None}
