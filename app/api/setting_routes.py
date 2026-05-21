"""
世界观设定 API 路由
挂载于 /api/v1/projects/{project_id}
"""
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from loguru import logger

from app.services.setting_manager import SettingManager


router = APIRouter(tags=["settings"])


def get_setting_manager(request: Request) -> SettingManager:
    manager = getattr(request.app.state, "setting_manager", None)
    if not manager:
        raise HTTPException(status_code=503, detail="设定集管理器未初始化")
    return manager


class WorldSettingUpdateRequest(BaseModel):
    world_name: Optional[str] = None
    world_description: Optional[str] = None
    power_system: Optional[List[Dict[str, Any]]] = None
    factions: Optional[List[Dict[str, Any]]] = None
    locations: Optional[List[Dict[str, Any]]] = None
    hard_rules: Optional[List[str]] = None


class HardRulesUpdateRequest(BaseModel):
    rules: List[str]


@router.get("/world-setting")
async def get_world_setting(
    project_id: str,
    manager: SettingManager = Depends(get_setting_manager),
):
    """GET /api/v1/projects/{project_id}/world-setting"""
    setting = await manager.get_world_setting(project_id)
    if not setting:
        return {"success": True, "data": None}
    return {"success": True, "data": setting}


@router.put("/world-setting")
async def update_world_setting(
    project_id: str,
    request_body: WorldSettingUpdateRequest,
    manager: SettingManager = Depends(get_setting_manager),
):
    """PUT /api/v1/projects/{project_id}/world-setting"""
    try:
        setting = await manager.create_or_update_world_setting(
            project_id=project_id,
            data=request_body.model_dump(exclude_none=True),
        )
        return {"success": True, "data": setting}
    except Exception as e:
        logger.error(f"保存世界观设定失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/hard-rules")
async def get_hard_rules(
    project_id: str,
    manager: SettingManager = Depends(get_setting_manager),
):
    """GET /api/v1/projects/{project_id}/hard-rules"""
    rules = await manager.get_hard_rules(project_id)
    return {"success": True, "data": rules}


@router.put("/hard-rules")
async def update_hard_rules(
    project_id: str,
    request_body: HardRulesUpdateRequest,
    manager: SettingManager = Depends(get_setting_manager),
):
    """PUT /api/v1/projects/{project_id}/hard-rules"""
    try:
        rules = await manager.update_hard_rules(
            project_id=project_id,
            hard_rules=request_body.rules,
        )
        return {"success": True, "data": rules}
    except Exception as e:
        logger.error(f"更新硬规则失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
