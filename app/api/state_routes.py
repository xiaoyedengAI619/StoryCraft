"""
状态相关路由
挂载于 /api/v1/projects/{project_id}
"""
from fastapi import APIRouter, HTTPException, Request, Depends
from typing import Optional
from loguru import logger

from app.services.state_manager import StateManager

router = APIRouter(tags=["states"])


def get_state_manager(request: Request) -> StateManager:
    manager = getattr(request.app.state, "state_manager", None)
    if not manager:
        raise HTTPException(status_code=503, detail="状态管理器未初始化")
    return manager


@router.get("/state")
async def get_project_state(
    project_id: str,
    manager: StateManager = Depends(get_state_manager)
):
    """GET /api/v1/projects/{project_id}/state"""
    try:
        state = await manager.get_project_state(project_id)
        return {"success": True, "data": state}
    except Exception as e:
        logger.error(f"获取项目状态失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取项目状态失败: {str(e)}")


@router.get("/foreshadowing")
async def list_foreshadowing(
    project_id: str,
    status: Optional[str] = None,
    manager: StateManager = Depends(get_state_manager)
):
    """GET /api/v1/projects/{project_id}/foreshadowing"""
    try:
        foreshadowing = await manager.list_unresolved_foreshadowing(project_id)
        return {"success": True, "data": foreshadowing}
    except Exception as e:
        logger.error(f"获取伏笔列表失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取伏笔列表失败: {str(e)}")


@router.get("/strands")
async def get_strand_stats(
    project_id: str,
    manager: StateManager = Depends(get_state_manager)
):
    """GET /api/v1/projects/{project_id}/strands"""
    try:
        stats = await manager.get_strand_stats(project_id)
        balance = await manager.check_strand_balance(project_id)
        return {"success": True, "data": {"stats": stats, "balance": balance}}
    except Exception as e:
        logger.error(f"获取支线统计失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取支线统计失败: {str(e)}")


@router.get("/trends")
async def get_reading_power_trends(
    project_id: str,
    window: int = 20,
    manager: StateManager = Depends(get_state_manager),
):
    """GET /api/v1/projects/{project_id}/trends"""
    try:
        trends = await manager.get_reading_power_trends(
            project_id=project_id, window=window,
        )
        return {"success": True, "data": trends}
    except Exception as e:
        logger.error(f"获取追读力趋势失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取追读力趋势失败: {str(e)}")
