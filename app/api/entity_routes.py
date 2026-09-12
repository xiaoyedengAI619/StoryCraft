"""
实体相关路由
挂载于 /api/v1/projects/{project_id}
"""
from fastapi import APIRouter, HTTPException, Request, Depends, Body
from typing import Optional, List, Dict, Any
from pydantic import BaseModel
from loguru import logger

from app.services.entity_manager import EntityManager


class CreateEntityRequest(BaseModel):
    name: str
    type: str = "character"
    description: str = ""
    aliases: Optional[List[str]] = None
    attributes: Optional[List[Dict[str, Any]]] = None


class UpdateEntityRequest(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    description: Optional[str] = None
    aliases: Optional[List[str]] = None
    attributes: Optional[List[Dict[str, Any]]] = None


class CreateRelationshipRequest(BaseModel):
    source_entity_id: str
    target_entity_id: str
    relation_type: str
    strength: float = 0.5
    stage: Optional[str] = None
    emotion: Optional[Dict[str, Any]] = None
    summary: str = ""


class UpdateStatusRequest(BaseModel):
    status: str
    chapter_id: str = ""
    reason: str = ""
    force: bool = False


class LockStatusRequest(BaseModel):
    locked: bool


router = APIRouter(tags=["entities"])


def get_entity_manager(request: Request) -> EntityManager:
    manager = getattr(request.app.state, "entity_manager", None)
    if not manager:
        raise HTTPException(status_code=503, detail="实体管理器未初始化")
    return manager


def _get_detector(request: Request):
    detector = getattr(request.app.state, "community_detector", None)
    if not detector:
        raise HTTPException(status_code=503, detail="社区检测器未初始化")
    return detector


# ── 实体 CRUD ──

@router.get("/entities")
async def list_entities(
    project_id: str,
    entity_type: Optional[str] = None,
    role: Optional[str] = None,
    manager: EntityManager = Depends(get_entity_manager)
):
    """GET /api/v1/projects/{project_id}/entities"""
    try:
        entities = await manager.list_entities(project_id=project_id, entity_type=entity_type)
        return {"success": True, "data": entities}
    except Exception as e:
        logger.error(f"获取实体列表失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取实体列表失败: {str(e)}")


@router.get("/entities/search")
async def search_entities(
    project_id: str,
    query: str,
    top_k: int = 5,
    request: Request = None,
    manager: EntityManager = Depends(get_entity_manager)
):
    """GET /api/v1/projects/{project_id}/entities/search"""
    try:
        rag = getattr(request.app.state, "rag_engine", None) if request else None
        if rag:
            ctx = await rag.retrieve_characters(project_id=project_id, query=query, top_k=top_k)
            if ctx:
                results = [{"content": c["content"], "metadata": c.get("metadata", {})} for c in ctx]
                return {"success": True, "data": results, "source": "rag"}

        entities = await manager.list_entities(project_id, entity_type="character")
        query_lower = query.lower()
        matched = [e for e in entities if query_lower in (e.get("name", "") or "").lower()]
        return {"success": True, "data": matched or entities[:top_k], "source": "fuzzy"}
    except Exception as e:
        logger.error(f"实体搜索失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/entities")
async def create_entity(
    project_id: str,
    req: CreateEntityRequest,
    manager: EntityManager = Depends(get_entity_manager)
):
    """POST /api/v1/projects/{project_id}/entities"""
    try:
        entity_id = await manager.create_entity(
            project_id=project_id,
            entity_type=req.type,
            name=req.name,
            description=req.description,
            attributes={a["name"]: a["value"] for a in (req.attributes or [])},
        )
        entity = await manager.get_entity(entity_id)
        return {"success": True, "data": entity}
    except Exception as e:
        logger.error(f"创建实体失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# 注意：本条必须注册在 /entities/{entity_id} **之前**。
# Starlette 按注册顺序匹配，否则 "status-board" 会被当作 entity_id 吃掉，
# get_entity("status-board") 查不到实体 → 404，状态总览页因此拿不到数据。
@router.get("/entities/status-board")
async def get_status_summary(
    project_id: str,
    manager: EntityManager = Depends(get_entity_manager),
):
    """GET /api/v1/projects/{project_id}/entities/status-board"""
    characters = await manager.list_entities(project_id, "character")
    result = []
    for c in (characters or []):
        attrs = c.get("attributes", {}) or {}
        status_value = attrs.get("status", "healthy")
        locked = bool(attrs.get("status_locked"))
        # 返回结构需与前端 types/index.ts 的 EntityStatus 对齐
        # （status_id / entity_id / status_type / value / timestamp / locked），
        # 否则 CharacterStatusBoard 读取 status.status_id 会得到 undefined。
        entity_id = c.get("entity_id")
        status_entry = {
            "status_id": f"{entity_id}_status",
            "entity_id": entity_id,
            "status_type": "status",
            "value": status_value,
            "timestamp": c.get("updated_at") or "",
            "locked": locked,
        }
        result.append({
            "entity_id": entity_id,
            "name": c.get("name"),
            "type": c.get("type", "character"),
            "active_statuses": [status_entry],
            "locked_statuses": [status_entry] if locked else [],
        })
    return {"success": True, "data": result}


@router.get("/entities/{entity_id}")
async def get_entity(
    entity_id: str,
    manager: EntityManager = Depends(get_entity_manager)
):
    """GET /api/v1/projects/{project_id}/entities/{entity_id}"""
    try:
        entity = await manager.get_entity(entity_id)
        if not entity:
            raise HTTPException(status_code=404, detail="实体不存在")
        return {"success": True, "data": entity}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取实体失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取实体失败: {str(e)}")


@router.put("/entities/{entity_id}")
async def update_entity(
    entity_id: str,
    req: UpdateEntityRequest,
    manager: EntityManager = Depends(get_entity_manager)
):
    """PUT /api/v1/projects/{project_id}/entities/{entity_id}"""
    try:
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        if "attributes" in updates and isinstance(updates["attributes"], list):
            updates["attributes"] = {a["name"]: a["value"] for a in updates["attributes"] if isinstance(a, dict)}
        updated = await manager.update_entity(entity_id, updates)
        if not updated:
            raise HTTPException(status_code=404, detail="实体不存在")
        return {"success": True, "data": updated}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新实体失败: {e}")
        raise HTTPException(status_code=500, detail=f"更新实体失败: {str(e)}")


@router.delete("/entities/{entity_id}")
async def delete_entity(
    entity_id: str,
    manager: EntityManager = Depends(get_entity_manager)
):
    """DELETE /api/v1/projects/{project_id}/entities/{entity_id}"""
    success = await manager.delete_entity(entity_id)
    if not success:
        raise HTTPException(status_code=404, detail="实体不存在")
    return {"success": True, "data": None}


# ── 实体关系 ──

@router.get("/entities/{entity_id}/relationships")
async def get_entity_relationships(
    entity_id: str,
    manager: EntityManager = Depends(get_entity_manager)
):
    """GET /api/v1/projects/{project_id}/entities/{entity_id}/relationships"""
    try:
        relationships = await manager.get_entity_relationships(entity_id)
        return {"success": True, "data": relationships}
    except Exception as e:
        logger.error(f"获取实体关系失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取实体关系失败: {str(e)}")


@router.get("/entities/{entity_id}/status-history")
async def get_entity_status_history(
    entity_id: str,
    manager: EntityManager = Depends(get_entity_manager)
):
    """GET /api/v1/projects/{project_id}/entities/{entity_id}/status-history"""
    try:
        history = await manager.get_entity_state_history(entity_id)
        return {"success": True, "data": history}
    except Exception as e:
        logger.error(f"获取实体状态历史失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取实体状态历史失败: {str(e)}")


# ── 角色状态 ──

@router.put("/entities/{entity_id}/status")
async def update_character_status(
    entity_id: str,
    req: UpdateStatusRequest = Body(...),
    manager: EntityManager = Depends(get_entity_manager),
):
    """PUT /api/v1/projects/{project_id}/entities/{entity_id}/status"""
    from app.pydantic_models.character import CharacterStatus
    valid_statuses = {s.value for s in CharacterStatus}
    if req.status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"无效状态: {req.status}")
    success = await manager.update_character_status(
        entity_id=entity_id,
        new_status=req.status,
        chapter_id=req.chapter_id,
        reason=req.reason,
        force=req.force,
    )
    if not success:
        raise HTTPException(status_code=404, detail="实体不存在或状态未变更")
    return {"success": True, "message": f"状态已更新为 {req.status}"}


@router.post("/entities/{entity_id}/status/{status_id}/lock")
async def lock_character_status(
    entity_id: str,
    status_id: str = "",
    manager: EntityManager = Depends(get_entity_manager),
):
    """POST /api/v1/projects/{project_id}/entities/{entity_id}/status/{status_id}/lock"""
    entity = await manager.get_entity(entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail="实体不存在")
    attrs = entity.get("attributes", {}) or {}
    attrs["status_locked"] = True
    await manager.update_entity(entity_id, {"attributes": attrs})
    return {"success": True, "message": "状态已锁定"}


@router.post("/entities/{entity_id}/status/{status_id}/unlock")
async def unlock_character_status(
    entity_id: str,
    status_id: str = "",
    manager: EntityManager = Depends(get_entity_manager),
):
    """POST /api/v1/projects/{project_id}/entities/{entity_id}/status/{status_id}/unlock"""
    entity = await manager.get_entity(entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail="实体不存在")
    attrs = entity.get("attributes", {}) or {}
    attrs["status_locked"] = False
    await manager.update_entity(entity_id, {"attributes": attrs})
    return {"success": True, "message": "状态已解锁"}


# ── 关系图 ──

@router.get("/relationships")
async def list_project_relationships(
    project_id: str,
    manager: EntityManager = Depends(get_entity_manager),
):
    """GET /api/v1/projects/{project_id}/relationships"""
    try:
        relationships = await manager.get_project_relationships(project_id)
        return {"success": True, "data": relationships or []}
    except Exception as e:
        logger.error(f"获取关系列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/relationships")
async def create_relationship(
    project_id: str,
    req: CreateRelationshipRequest,
    manager: EntityManager = Depends(get_entity_manager),
):
    """POST /api/v1/projects/{project_id}/relationships"""
    try:
        rid = await manager.create_relationship(
            project_id=project_id,
            source_entity_id=req.source_entity_id,
            target_entity_id=req.target_entity_id,
            relation_type=req.relation_type,
            strength=req.strength,
            stage=req.stage,
            emotion=req.emotion,
            summary=req.summary,
        )
        return {"success": True, "data": {"relationship_id": rid}}
    except Exception as e:
        logger.error(f"创建关系失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/graph")
async def get_relationships_graph(
    project_id: str,
    depth: int = 2,
    focus_entity: Optional[str] = None,
    manager: EntityManager = Depends(get_entity_manager),
):
    """GET /api/v1/projects/{project_id}/graph"""
    try:
        graph = await manager.get_all_relationships_graph(project_id)
        return {"success": True, "data": graph}
    except Exception as e:
        logger.error(f"获取关系图失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取关系图失败: {str(e)}")


@router.get("/graph/subplots")
async def get_subplot_analysis(
    project_id: str,
    manager: EntityManager = Depends(get_entity_manager),
    detector=Depends(_get_detector),
):
    """GET /api/v1/projects/{project_id}/graph/subplots"""
    try:
        graph = await manager.get_all_relationships_graph(project_id)
        nodes_raw = graph.get("nodes", [])
        edges_raw = graph.get("edges", [])
        if len(nodes_raw) < 3:
            return {"success": True, "data": {"communities": [], "bridge_nodes": [], "modularity": 0.0, "message": "角色数量不足"}}
        id_to_name = {n["id"]: n["name"] for n in nodes_raw}
        node_names = [n["name"] for n in nodes_raw]
        edges = [
            {
                "entity_a": id_to_name.get(e["source"], e["source"]),
                "entity_b": id_to_name.get(e["target"], e["target"]),
                "weight": e.get("strength", 0.5),
                "_signals": e.get("emotion", {}).get("_signals", {}),
            }
            for e in edges_raw
            if id_to_name.get(e["source"]) and id_to_name.get(e["target"])
        ]
        result = detector.detect(node_names, edges)
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"子剧情分析失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
