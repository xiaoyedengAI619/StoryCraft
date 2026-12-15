"""
Project related API routes.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Body
from fastapi.responses import StreamingResponse
from typing import List, Optional, Dict, Any
from loguru import logger
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
import json

from app.pydantic_models.project import (
    ProjectCreateRequest,
    ProjectUpdateRequest,
    ProjectResponse,
    NovelProject,
    ProjectStatus,
    CharacterCreateRequest
)
from app.pydantic_models.character import Character, CharacterRole
from app.db import Outline as DBOutline, DetailedOutline as DBDetailedOutline
from app.services.project_manager import ProjectManager
from app.services.entity_manager import EntityManager
from app.services.volume_manager import VolumeManager
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_store import ConcurrentWriteConflict, StaleRevisionError
from app.api.chapter_routes import get_chapter_generator

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


class GenerateOutlineRequest(BaseModel):
    """生成大纲请求"""
    num_chapters: int = Field(default=10, ge=1, le=2000)


class GenerateDetailedOutlineRequest(BaseModel):
    """生成细纲请求"""
    # 先保持可选，兼容现有前端与 SSE 错误返回行为
    outline_id: Optional[str] = Field(default=None, max_length=100)

    @field_validator("outline_id", mode="before")
    @classmethod
    def normalize_outline_id(cls, value):
        """将空白字符串标准化为 None，保持原有错误返回契约。"""
        if value is None:
            return None
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


def _get_state_manager(request: Request, attr: str):
    state = getattr(request.app, "state", None)
    return getattr(state, attr, None) if state else None


def _sse_message(
    event_type: str,
    message: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
) -> str:
    """统一构建 SSE 消息，避免重复拼接与字段遗漏。"""
    payload: Dict[str, Any] = {"type": event_type}
    if message is not None:
        payload["message"] = message
    if data is not None:
        payload["data"] = data
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


# 依赖注入函数
def get_project_manager(request: Request) -> ProjectManager:
    """获取项目管理器实例"""
    manager = _get_state_manager(request, "project_manager")
    if manager is None:
        raise HTTPException(status_code=503, detail="项目管理器未初始化")
    return manager


def get_entity_manager(request: Request) -> EntityManager:
    """获取实体管理器实例"""
    manager = _get_state_manager(request, "entity_manager")
    if manager is None:
        raise HTTPException(status_code=503, detail="实体管理器未初始化")
    return manager


def get_volume_structure_generator(request: Request):
    """获取分卷结构生成器实例"""
    gen = _get_state_manager(request, "volume_structure_generator")
    if gen is None:
        raise HTTPException(status_code=503, detail="分卷生成器未初始化")
    return gen


def get_overall_outline_generator(request: Request):
    """获取总纲生成器实例"""
    gen = _get_state_manager(request, "overall_outline_generator")
    if gen is None:
        raise HTTPException(status_code=503, detail="总纲生成器未初始化")
    return gen


def get_volume_manager(request: Request) -> VolumeManager:
    """获取卷管理器实例"""
    manager = _get_state_manager(request, "volume_manager")
    if manager is None:
        raise HTTPException(status_code=503, detail="卷管理器未初始化")
    return manager


@router.get("")
async def list_projects(
    user_id: str = "default_user",
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """获取用户的所有项目列表"""
    try:
        logger.info(f"获取项目列表: user_id={user_id}")
        projects = await project_manager.list_user_projects(user_id)
        logger.info(f"项目列表获取成功: 共 {len(projects)} 个项目")
        return {
            "success": True,
            "data": projects
        }
    except Exception as e:
        logger.error(f"获取项目列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("")
async def create_project(
    request: ProjectCreateRequest,
    user_id: str = "default_user",  # TODO: 从认证中获取
    project_manager: ProjectManager = Depends(get_project_manager),
    volume_manager: VolumeManager = Depends(get_volume_manager),
):
    """
    创建新项目

    面试考点：
    - RESTful API 设计
    - 依赖注入
    - 异常处理
    """
    try:
        logger.info(f"创建项目: user_id={user_id}, title={request.title}")
        project = await project_manager.create_project(user_id, request)
        # P0: 自动创建默认第一卷
        await volume_manager.ensure_default_volume(project.project_id)
        response = await project_manager.get_project_response(project.project_id)
        logger.info(f"项目创建成功: project_id={project.project_id}")
        return {
            "success": True,
            "data": response
        }
    except Exception as e:
        logger.error(f"创建项目失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{project_id}")
async def get_project(
    project_id: str,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """获取项目详情"""
    try:
        logger.info(f"获取项目详情: project_id={project_id}")
        response = await project_manager.get_project_response(project_id)
        if not response:
            logger.warning(f"项目不存在: project_id={project_id}")
            raise HTTPException(status_code=404, detail="项目不存在")
        logger.info(f"项目详情获取成功: project_id={project_id}")
        return {
            "success": True,
            "data": response
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取项目详情失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{project_id}")
async def update_project(
    project_id: str,
    request: ProjectUpdateRequest,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """更新项目"""
    try:
        project = await project_manager.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")
        updates = request.model_dump(exclude_none=True)
        success = await project_manager.update_project(project_id, updates)
        if not success:
            raise HTTPException(status_code=404, detail="更新失败")
        response = await project_manager.get_project_response(project_id)
        return {"success": True, "data": response}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新项目失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{project_id}")
async def delete_project(
    project_id: str,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """删除项目"""
    try:
        success = await project_manager.delete_project(project_id)
        if not success:
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"success": True, "data": None}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除项目失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{project_id}/status")
async def update_project_status(
    project_id: str,
    request: Dict[str, Any] = Body(...),
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """更新项目状态"""
    try:
        status_str = request.get("status")
        if not status_str:
            raise HTTPException(status_code=422, detail="缺少 status 字段")
        status = ProjectStatus(status_str)
        logger.info(f"更新项目状态: project_id={project_id}, status={status.value}")
        success = await project_manager.update_project_status(project_id, status)
        if not success:
            logger.warning(f"项目不存在: project_id={project_id}")
            raise HTTPException(status_code=404, detail="项目不存在")
        logger.info(f"项目状态更新成功: project_id={project_id}")
        return {"success": True, "data": {"status": status.value}}
    except ValueError:
        raise HTTPException(status_code=422, detail=f"无效的状态值: {status_str}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新项目状态失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{project_id}/character")
async def create_character(
    project_id: str,
    character: CharacterCreateRequest,
    entity_manager: EntityManager = Depends(get_entity_manager)
):
    """创建人物"""
    try:
        logger.info(f"创建人物请求: project_id={project_id}, character={character}")
        entity_id = await entity_manager.create_entity(
            project_id=project_id,
            entity_type="character",
            name=character.name,
            description=character.description or "",
            attributes=character.attributes or {}
        )
        logger.info(f"人物创建成功: entity_id={entity_id}")
        return {"success": True, "data": {"entity_id": entity_id}}
    except Exception as e:
        logger.error(f"创建人物失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{project_id}/characters")
async def list_characters(
    project_id: str,
    role: Optional[str] = None,
    entity_manager: EntityManager = Depends(get_entity_manager)
):
    """列出项目的所有人物"""
    try:
        logger.info(f"获取人物列表: project_id={project_id}, role={role}")
        entities = await entity_manager.list_entities(project_id, entity_type="character")
        logger.info(f"人物列表获取成功: 共 {len(entities)} 个人物")
        return {"success": True, "data": {"characters": entities}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{project_id}/character/{character_id}")
async def get_character(
    project_id: str,
    character_id: str,
    entity_manager: EntityManager = Depends(get_entity_manager)
):
    """获取人物详情"""
    character = await entity_manager.get_entity(character_id)
    if not character:
        raise HTTPException(status_code=404, detail="人物不存在")
    return {"success": True, "data": character}


@router.put("/{project_id}/character/{character_id}")
async def update_character(
    project_id: str,
    character_id: str,
    updates: dict,
    entity_manager: EntityManager = Depends(get_entity_manager)
):
    """更新人物"""
    try:
        updated = await entity_manager.update_entity(character_id, updates)
        if not updated:
            raise HTTPException(status_code=404, detail="人物不存在")
        return {"success": True, "data": updated}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{project_id}/character/{character_id}")
async def delete_character(
    project_id: str,
    character_id: str,
    entity_manager: EntityManager = Depends(get_entity_manager)
):
    """删除人物"""
    success = await entity_manager.delete_entity(character_id)
    if not success:
        raise HTTPException(status_code=404, detail="人物不存在")
    return {"success": True, "data": None}


@router.get("/{project_id}/characters/search")
async def search_characters(
    project_id: str,
    query: str,
    top_k: int = 5,
    request: Request = None,
    entity_manager: EntityManager = Depends(get_entity_manager)
):
    """语义搜索人物"""
    try:
        results = []
        # 尝试使用 RAG 引擎做语义搜索
        rag = _get_state_manager(request, "rag_engine") if request else None
        if rag:
            ctx = await rag.retrieve_characters(project_id=project_id, query=query, top_k=top_k)
            if ctx:
                results = [{"content": c["content"], "metadata": c.get("metadata", {})} for c in ctx]
                return {"success": True, "data": {"characters": results, "source": "rag"}}

        # 回退：按名称模糊匹配
        entities = await entity_manager.list_entities(project_id, entity_type="character")
        query_lower = query.lower()
        matched = [e for e in entities if query_lower in (e.get("name", "") or "").lower()]
        return {"success": True, "data": {"characters": matched or entities[:top_k], "source": "fuzzy"}}
    except Exception as e:
        logger.error(f"语义搜索失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ==================== 大纲相关路由 ====================

@router.post("/{project_id}/outline/generate")
async def generate_outline(
    project_id: str,
    request: GenerateOutlineRequest,
    project_manager: ProjectManager = Depends(get_project_manager),
    overall_gen = Depends(get_overall_outline_generator),
    volume_structure_gen = Depends(get_volume_structure_generator),
):
    """生成大纲（流式）"""
    logger.info(f"生成大纲: project_id={project_id}")

    async def generate():
        try:
            yield _sse_message("start", message="开始生成大纲...")

            project = await project_manager.get_project(project_id)
            if not project:
                yield _sse_message("error", message="项目不存在")
                return

            yield _sse_message("progress", message="分析项目配置...")

            # 从项目设置计算目标章数（忽略前端传的默认值）
            target_words = getattr(project.config, 'target_word_count', 0) or 0
            max_tokens_val = getattr(project.config, 'max_tokens', 0) or 0
            logger.info(f"[Outline] target_words={target_words}, max_tokens={max_tokens_val}")
            if target_words > 0 and max_tokens_val > 0:
                num_chapters = max(10, min(target_words // int(max_tokens_val * 1.5), 2000))
            else:
                num_chapters = max(request.num_chapters, 50)
            logger.info(f"[Outline] 最终 num_chapters={num_chapters}")
            yield _sse_message("progress", message=f"正在生成 {num_chapters} 章大纲...")

            outline_data = await overall_gen.generate(
                project_id=project_id,
                config=project.config,
                num_chapters=num_chapters,
                project_title=project.title,
                project_desc=project.description or "",
            )

            yield _sse_message("progress", message="保存大纲到数据库...")

            # 持久化总纲到 Outline 表
            try:
                from app.db.models import Outline
                with project_manager.db.get_session() as session:
                    existing = (
                        session.query(Outline)
                        .filter_by(project_id=project_id)
                        .first()
                    )
                    # 将 LLM 输出的 flat dict 转换为结构化 sections list
                    story_arc = outline_data.get("story_arc", {})
                    characters = outline_data.get("main_characters", [])
                    world = outline_data.get("world_setting", {})

                    # 安全地格式化对象列表为字符串
                    def _f_safe(val):
                        if isinstance(val, str): return val
                        if isinstance(val, dict): return val.get("name", val.get("title", str(val)[:30]))
                        return str(val) if val else ""

                    locs = world.get("locations", []) if isinstance(world, dict) else []
                    factions = world.get("factions", []) if isinstance(world, dict) else []
                    rules = world.get("hard_rules", []) if isinstance(world, dict) else []

                    sections = [
                        {
                            "section_id": "arc",
                            "title": "故事弧线",
                            "summary": f"主题: {outline_data.get('theme', '')}。{outline_data.get('core_conflict', '')}",
                            "key_events": [
                                story_arc.get("opening", ""),
                                story_arc.get("twist", ""),
                                story_arc.get("climax", ""),
                            ],
                            "involved_characters": [],
                            "order": 1, "chapters": [],
                        },
                        {
                            "section_id": "characters",
                            "title": "主要角色",
                            "summary": ", ".join(_f_safe(c) for c in (characters or [])[:8] if isinstance(c, dict)),
                            "key_events": [],
                            "involved_characters": characters if isinstance(characters, list) else [],
                            "order": 2, "chapters": [],
                        },
                        {
                            "section_id": "world",
                            "title": "世界观设定",
                            "summary": (
                                f"力量体系: {_f_safe(world.get('power_system', ''))}\n"
                                f"势力: {', '.join(_f_safe(f) for f in (factions or []))}\n"
                                f"地点: {', '.join(_f_safe(l) for l in (locs or []))}\n"
                                f"规则: {'; '.join(_f_safe(r) for r in (rules or []))}"
                            ) if isinstance(world, dict) else "",
                            "key_events": [],
                            "involved_characters": [],
                            "order": 3, "chapters": [],
                        },
                    ]

                    if existing:
                        existing.title = outline_data.get("title", existing.title)
                        existing.theme = outline_data.get("theme", existing.theme)
                        existing.core_conflict = outline_data.get("core_conflict", existing.core_conflict)
                        existing.sections = sections
                    else:
                        import uuid
                        session.add(Outline(
                            outline_id=f"ol_{uuid.uuid4().hex[:12]}",
                            project_id=project_id,
                            title=outline_data.get("title", "未命名"),
                            theme=outline_data.get("theme", ""),
                            core_conflict=outline_data.get("core_conflict", ""),
                            sections=sections,
                        ))
                    session.commit()
                logger.info(f"[project_routes] 总纲已保存到 DB: {project_id}")
            except Exception as e:
                logger.error(f"[project_routes] 保存总纲失败: {e}")

            # 同步生成分卷结构（基于 volume_plan 细化节拍表）
            yield _sse_message("progress", message="生成分卷结构...")
            try:
                volume_data = await volume_structure_gen.generate(
                    project_id=project_id,
                    overall_outline=outline_data,
                    volume_plan=outline_data.get("volume_plan", []),
                    target_chapters=num_chapters,
                )
                yield _sse_message("progress", message=f"分卷生成成功：{len(volume_data.get('volumes', []))} 卷")
            except Exception as e:
                logger.error(f"[project_routes] 分卷生成失败: {e}")
                yield _sse_message("progress", message=f"分卷生成失败（可稍后手动生成）: {e}")

            yield _sse_message("complete", data={"outline": outline_data})
            logger.info(f"大纲生成成功: project_id={project_id}")

        except Exception as e:
            logger.error(f"生成大纲失败: {e}", exc_info=True)
            yield _sse_message("error", message=str(e))

    return StreamingResponse(generate(), media_type="text/event-stream")


@router.post("/{project_id}/detailed-outline/generate")
async def generate_detailed_outline(
    project_id: str,
    request: GenerateDetailedOutlineRequest,
    project_manager: ProjectManager = Depends(get_project_manager),
    request_obj: Request = None,
):
    """生成细纲（流式）— 使用 Layer 3 ChapterOutlineGenerator 逐章生成"""
    logger.info(f"生成细纲: project_id={project_id}")

    async def generate():
        try:
            yield _sse_message("start", message="开始生成细纲...")

            project = await project_manager.get_project(project_id)
            if not project:
                yield _sse_message("error", message="项目不存在")
                return

            outline_id = request.outline_id
            if not outline_id:
                yield _sse_message("error", message="outline_id is required")
                return

            with project_manager.db.get_session() as session:
                stmt = (
                    select(DBOutline.outline_id)
                    .where(
                        DBOutline.project_id == project_id,
                        DBOutline.outline_id == outline_id
                    )
                    .limit(1)
                )
                outline_exists = session.execute(stmt).scalar_one_or_none()
            if outline_exists is None:
                yield _sse_message("error", message="outline_id does not belong to project")
                return

            # 使用 Layer 3 ChapterOutlineGenerator
            chapter_outline_gen = getattr(request_obj.app.state, "chapter_outline_generator", None) if request_obj else None
            if not chapter_outline_gen:
                yield _sse_message("error", message="章纲生成器未初始化")
                return

            # 读取大纲的章节列表
            # 注意：必须在 session 上下文**内部**取出 sections。
            # get_session() 退出时会 commit 并关闭会话，使 ORM 实例过期；
            # 之后再访问 .sections 会触发懒加载并抛
            # "Instance <Outline> is not bound to a Session; attribute refresh
            #  operation cannot proceed"，整个细纲生成会以 SSE error 结束。
            with project_manager.db.get_session() as session:
                db_outline = session.query(DBOutline).filter_by(outline_id=outline_id).first()
                sections = db_outline.sections if db_outline and db_outline.sections else []
            chapter_numbers = []
            for s in (sections if isinstance(sections, list) else [sections]):
                if isinstance(s, dict) and s.get("chapters"):
                    for ch in s["chapters"]:
                        cn = ch.get("chapter_number") if isinstance(ch, dict) else ch
                        if cn:
                            chapter_numbers.append(cn)
                elif isinstance(s, (int, float)):
                    chapter_numbers.append(int(s))

            if not chapter_numbers:
                yield _sse_message("error", message="大纲中未找到章节信息")
                return

            yield _sse_message("progress", message=f"正在为 {len(chapter_numbers)} 个章节生成详细章纲...")

            # 逐章生成章纲
            chapter_outlines = []
            persistence_failures: list[dict] = []
            for cn in chapter_numbers:
                yield _sse_message("progress", message=f"生成第 {cn} 章章纲...")
                try:
                    base = chapter_outline_gen.capture_base(project_id, int(cn))
                    ch_outline = await chapter_outline_gen.generate(
                        project_id=project_id,
                        chapter_number=int(cn),
                    )
                    chapter_outlines.append({
                        "chapter_number": int(cn),
                        "outline": ch_outline,
                    })
                    # 持久化到 Chapter 表。**返回值必须看**：save_chapter_outline 在
                    # "找不到这一章"或写库异常时返回 False，旧实现直接忽略，
                    # 于是用户看到"生成完成"、章纲其实没落库（Codex 2026-09 P2 #15）。
                    saved = await chapter_outline_gen.save_chapter_outline(
                        project_id, int(cn), ch_outline, base=base
                    )
                    if not saved:
                        persistence_failures.append({
                            "chapter_number": int(cn),
                            "message": "章纲已生成，但没能写进该章节（章节可能不存在）",
                        })
                except Exception as e:
                    logger.warning(f"第 {cn} 章章纲生成失败: {e}")
                    chapter_outlines.append({
                        "chapter_number": int(cn),
                        "error": str(e),
                    })
                    persistence_failures.append({
                        "chapter_number": int(cn),
                        "message": f"生成失败: {e}",
                    })

            # 持久化到 DetailedOutline 表
            detail_saved = True
            try:
                import uuid
                with project_manager.db.get_session() as session:
                    det = DBDetailedOutline(
                        detailed_outline_id=f"do_{uuid.uuid4().hex[:12]}",
                        project_id=project_id,
                        outline_id=outline_id,
                        sections=chapter_outlines,
                    )
                    session.add(det)
                    session.commit()
                logger.info(f"[project_routes] 细纲已保存到 DB: {len(chapter_outlines)} 章")
            except Exception as e:
                detail_saved = False
                logger.error(f"[project_routes] 保存细纲失败: {e}")

            if not detail_saved or persistence_failures:
                # 如实上报：不把"部分没落库"说成完成（旧实现只写日志，界面显示完成）
                reasons = []
                if not detail_saved:
                    reasons.append("细纲汇总未能写入数据库")
                if persistence_failures:
                    reasons.append(f"{len(persistence_failures)} 章的章纲没有落库")
                yield _sse_message("warning", data={
                    "detail_saved": detail_saved,
                    "failed": persistence_failures,
                    "message": "；".join(reasons),
                })

            yield _sse_message("complete", data={
                "detailed_outline": chapter_outlines,
                "persisted": detail_saved and not persistence_failures,
                "failed": persistence_failures,
            })
            logger.info(
                f"细纲生成结束: project_id={project_id}, {len(chapter_outlines)} 章, "
                f"落库失败 {len(persistence_failures)} 章, 汇总写入={detail_saved}"
            )

        except Exception as e:
            logger.error(f"生成细纲失败: {e}", exc_info=True)
            yield _sse_message("error", message=str(e))

    return StreamingResponse(generate(), media_type="text/event-stream")


@router.get("/{project_id}/outline")
async def get_outline(
    project_id: str,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """获取项目大纲"""
    try:
        project = await project_manager.get_project(project_id)
        if not project:
            return {"success": True, "data": None}

        # 从 outlines 表读取该项目最新大纲（不依赖 projects.outline_id 字段）
        # 注意：在 session 上下文内完成序列化，避免 commit 后实例过期导致 detached 错误。
        with project_manager.db.get_session() as session:
            db_outline = (
                session.query(DBOutline)
                .filter_by(project_id=project_id)
                .order_by(DBOutline.created_at.desc())
                .first()
            )

            if not db_outline:
                return {"success": True, "data": None}

            outline = {
                "outline_id": db_outline.outline_id,
                "project_id": db_outline.project_id,
                "title": db_outline.title,
                "theme": db_outline.theme,
                "core_conflict": db_outline.core_conflict,
                "sections": db_outline.sections,
                # content 优先取持久化的真源列；仅为兼容旧数据/旧行才回退到
                # json.dumps(sections)。前端大纲编辑器编辑的就是这个字符串。
                "content": db_outline.content
                if getattr(db_outline, "content", None)
                else (json.dumps(db_outline.sections, ensure_ascii=False, indent=2) if db_outline.sections else ""),
                "created_at": db_outline.created_at.isoformat() if db_outline.created_at else None
            }
        return {"success": True, "data": outline}
    except Exception as e:
        logger.error(f"获取大纲失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ==================== 章节相关路由 ====================

@router.get("/{project_id}/chapters")
async def list_chapters(
    project_id: str,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """获取章节列表"""
    try:
        chapters = project_manager.db.list_chapters(project_id)
        return {"success": True, "data": chapters or []}
    except Exception as e:
        logger.error(f"获取章节列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{project_id}/chapter/{chapter_id}/content")
async def get_chapter_content(
    project_id: str,
    chapter_id: str,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """获取章节内容"""
    try:
        with project_manager.db.get_session() as session:
            from app.db import Chapter
            chapter = session.query(Chapter).filter_by(
                project_id=project_id, chapter_id=chapter_id
            ).first()
            if not chapter:
                raise HTTPException(status_code=404, detail="章节不存在")

            # 尝试读取文件内容
            content = ""
            if chapter.file_path:
                import os
                if os.path.exists(chapter.file_path):
                    with open(chapter.file_path, "r", encoding="utf-8") as f:
                        content = f.read()

            from app.core.read_budget import chapter_revision

            return {
                "success": True,
                "data": {
                    "chapter_id": chapter.chapter_id,
                    "chapter_number": chapter.chapter_number,
                    "title": chapter.title,
                    "word_count": chapter.word_count,
                    "status": chapter.status,
                    "summary": chapter.summary,
                    "content": content,
                    # 读-改-写的基准：保存时带回 expected_revision，过期就 409
                    "revision": chapter_revision(content),
                }
            }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取章节内容失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{project_id}/chapter/{chapter_id}/content")
async def update_chapter_content(
    project_id: str,
    chapter_id: str,
    request: Dict[str, Any] = Body(...),
    project_manager: ProjectManager = Depends(get_project_manager),
    generator: ChapterGenerator = Depends(get_chapter_generator),
):
    """更新章节内容。

    正文写入统一走 `ChapterGenerator.update_chapter`（内部是 ChapterStore）。
    原实现直接 `open(path, "w")` 截断写文件：写一半崩了就是半截正文、没有版本快照、
    提交失败还可能磁盘与数据库不一致。这里不再自己动文件。

    请求体可带 `expected_revision`（读取接口返回的 `revision`）：过期说明这一章
    在编辑期间被 AI/别的会话改过 → **409**，且一个字节都不写。
    """
    try:
        content = request.get("content", "")
        title = request.get("title")
        expected_revision = request.get("expected_revision")
        # 路径里已经是稳定 ID；请求体若也带了 ID，两者必须一致（防客户端拿错目标）
        body_chapter_id = request.get("chapter_id")
        if body_chapter_id and body_chapter_id != chapter_id:
            raise HTTPException(
                status_code=409,
                detail=f"保存目标不一致：请求体是 {body_chapter_id}，路径是 {chapter_id}。本次未写入。",
            )

        with project_manager.db.get_session() as session:
            from app.db import Chapter
            exists = session.query(Chapter).filter_by(
                project_id=project_id, chapter_id=chapter_id
            ).first()
            if not exists:
                raise HTTPException(status_code=404, detail="章节不存在")

        result: Dict[str, Any] = {"chapter_id": chapter_id}
        # 显式提交空串 = 要求清空正文；字段缺失才是"本次不动正文"
        clear_content = "content" in request and request.get("content") == ""
        if content or title or clear_content:
            updated = await generator.update_chapter(
                chapter_id=chapter_id,
                content=content,
                title=title,
                expected_revision=expected_revision,
                clear_content=clear_content,
            )
            # 回带新的基准：客户端接着用，不必每次重新读取
            result["revision"] = updated.get("revision")

        return {"success": True, "data": result}
    except HTTPException:
        raise
    except (StaleRevisionError, ConcurrentWriteConflict) as e:
        # 基准过期或事务内被抢先：统一 409 而不是 500
        logger.warning(f"章节写入冲突: {e}")
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"更新章节内容失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{project_id}/chapter/{chapter_id}/rag-context")
async def get_chapter_rag_context(
    project_id: str,
    chapter_id: str,
    request: Request,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """获取章节的 RAG 上下文"""
    try:
        rag = _get_state_manager(request, "rag_engine")
        if not rag:
            return {"success": True, "data": {"contexts": [], "source": "unavailable"}}

        # 获取章节信息作为查询
        with project_manager.db.get_session() as session:
            from app.db import Chapter
            chapter = session.query(Chapter).filter_by(
                project_id=project_id, chapter_id=chapter_id
            ).first()
            query = chapter.summary or chapter.title or f"第{chapter.chapter_number}章" if chapter else ""

        ctx = await rag.retrieve_knowledge(query=query, novel_id=project_id, top_k=5)
        contexts = [
            {"content": c["content"][:500], "type": "lore", "metadata": c.get("metadata", {})}
            for c in ctx.lore_chunks
        ] + [
            {"content": c["content"][:500], "type": "history", "metadata": c.get("metadata", {})}
            for c in ctx.history_chunks
        ]
        return {"success": True, "data": {"contexts": contexts}}
    except Exception as e:
        logger.error(f"获取 RAG 上下文失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{project_id}/diagnostics")
async def get_diagnostics(
    project_id: str,
    request: Request,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """获取最近的故事诊断结果（P1）"""
    try:
        diagnostics_agent = _get_state_manager(request, "diagnostics_agent")
        if not diagnostics_agent:
            raise HTTPException(status_code=503, detail="诊断 Agent 未初始化")
        issues = await diagnostics_agent.diagnose(project_id)
        return {
            "success": True,
            "data": {
                "total_issues": len(issues),
                "critical": sum(1 for i in issues if i.severity == "critical"),
                "warning": sum(1 for i in issues if i.severity == "warning"),
                "info": sum(1 for i in issues if i.severity == "info"),
                "issues": [
                    {
                        "severity": i.severity,
                        "category": i.category,
                        "title": i.title,
                        "description": i.description,
                        "suggestion": i.suggestion,
                        "affected_items": i.affected_items,
                    }
                    for i in issues
                ],
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取诊断失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{project_id}/diagnostics")
async def run_diagnostics(
    project_id: str,
    request: Request,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """运行故事诊断（P1: 孤立角色/伏笔回收/剧情线检测）"""
    try:
        diagnostics_agent = _get_state_manager(request, "diagnostics_agent")
        if not diagnostics_agent:
            raise HTTPException(status_code=503, detail="诊断 Agent 未初始化")
        issues = await diagnostics_agent.diagnose(project_id)
        return {
            "success": True,
            "data": {
                "total_issues": len(issues),
                "critical": sum(1 for i in issues if i.severity == "critical"),
                "warning": sum(1 for i in issues if i.severity == "warning"),
                "info": sum(1 for i in issues if i.severity == "info"),
                "issues": [
                    {
                        "severity": i.severity,
                        "category": i.category,
                        "title": i.title,
                        "description": i.description,
                        "suggestion": i.suggestion,
                        "affected_items": i.affected_items,
                    }
                    for i in issues
                ],
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"故事诊断失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ==================== Phase B: LangGraph 编排状态 ====================

@router.get("/{project_id}/pipeline/graph")
async def get_langgraph_state(
    project_id: str,
    request: Request = None,
):
    """GET /api/v1/projects/{project_id}/pipeline/graph

    Phase D 后 DAGOrchestrator 已替换为 LangGraph Plan-and-Execute。
    此端点返回 LangGraph 图的 checkpoint 状态。
    """
    graph = getattr(request.app.state, "conversation_graph", None) if request else None
    if not graph:
        raise HTTPException(status_code=503, detail="LangGraph 图未初始化")
    try:
        config = {"configurable": {"thread_id": project_id}}
        state = await graph.aget_state(config)
        return {
            "success": True,
            "data": {
                "engine": "LangGraph Plan-and-Execute",
                "has_checkpoint": state is not None and state.values is not None,
                "state": state.values if state and state.values else {},
            },
        }
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"状态查询失败: {e}")


@router.get("/{project_id}/pipelines")
async def list_pipelines(
    project_id: str,
):
    """GET /api/v1/projects/{project_id}/pipelines

    Phase D 后流水线由 LangGraph Plan-and-Execute 动态组合 25 个工具，
    不再使用固定 DAG。
    """
    from app.tools.registry import TOOL_REGISTRY, TOOL_DEPENDENCIES
    return {
        "success": True,
        "data": {
            "engine": "LangGraph Plan-and-Execute",
            "tools": [
                {"name": name, "level": info["level"]}
                for name, info in TOOL_REGISTRY.items()
            ],
            "dependencies": TOOL_DEPENDENCIES,
        },
    }


# ==================== P2: 项目定义文件 API ====================

@router.get("/{project_id}/definition")
async def get_project_definition(
    project_id: str,
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """P2: 获取项目定义 (storycraft.toml)"""
    try:
        from app.core.project_definition import ProjectDefinition

        project = await project_manager.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")

        proj_name = project.title or ""
        proj_config = project.config or {}
        definition = ProjectDefinition.load_or_create(project_id, proj_name, proj_config)
        return {"success": True, "data": definition.to_dict()}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取项目定义失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{project_id}/definition")
async def update_project_definition(
    project_id: str,
    data: Dict[str, Any] = Body(...),
    project_manager: ProjectManager = Depends(get_project_manager)
):
    """P2: 更新项目定义 (storycraft.toml)"""
    try:
        from app.core.project_definition import ProjectDefinition

        project = await project_manager.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")

        proj_name = project.title or ""
        proj_config = project.config or {}
        existing = ProjectDefinition.load_or_create(project_id, proj_name, proj_config)

        # 更新字段（简单合并）
        for key, value in data.items():
            if hasattr(existing, key) and value is not None:
                if key == "style" and isinstance(value, dict):
                    for sk, sv in value.items():
                        if hasattr(existing.style, sk):
                            setattr(existing.style, sk, sv)
                elif key == "world" and isinstance(value, dict):
                    for wk, wv in value.items():
                        if hasattr(existing.world, wk):
                            setattr(existing.world, wk, wv)
                elif key == "character_constraints" and isinstance(value, list):
                    from app.core.project_definition import CharacterConstraint
                    existing.character_constraints = [
                        CharacterConstraint(**c) if isinstance(c, dict) else c
                        for c in value
                    ]
                else:
                    setattr(existing, key, value)

        existing.save(project_id)
        return {"success": True, "data": existing.to_dict()}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新项目定义失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ==================== Phase 4: 对话端点（项目级） ====================

class CreateConversationBody(BaseModel):
    title: str = ""


@router.get("/{project_id}/conversations")
async def list_conversations(
    project_id: str,
):
    """GET /api/v1/projects/{project_id}/conversations"""
    try:
        from app.api.conversation_routes import _sessions
        project_sessions = sorted(
            [
                {
                    "session_id": s.session_id,
                    "title": s.title,
                    "message_count": len(s.messages),
                    "created_at": str(s.created_at),
                    "updated_at": str(s.updated_at),
                }
                for s in _sessions.values()
                if s.project_id == project_id
            ],
            key=lambda x: str(x["updated_at"]) or str(x["created_at"]),
            reverse=True,
        )
        return {"success": True, "data": project_sessions}
    except Exception as e:
        logger.error(f"获取对话列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{project_id}/conversations")
async def create_conversation(
    project_id: str,
    body: CreateConversationBody,
    request: Request,
):
    """POST /api/v1/projects/{project_id}/conversations"""
    agent = getattr(request.app.state, "conversation_agent", None)
    if not agent:
        raise HTTPException(status_code=503, detail="对话 Agent 未初始化")
    try:
        novel_context = await agent.assemble_context(project_id)
        from app.pydantic_models.conversation_models import ConversationSession
        session = ConversationSession(
            project_id=project_id,
            title=body.title or f"创作讨论 - {novel_context.get('title', '新对话')}",
            novel_context=novel_context,
        )
        # 持久化
        from app.api.conversation_routes import _sessions, _save_session
        _sessions[session.session_id] = session
        _save_session(session)
        return {
            "success": True,
            "data": {
                "session_id": session.session_id,
                "title": session.title,
                "project_id": session.project_id,
                "novel_context": {
                    "title": novel_context.get("title", ""),
                    "genre": novel_context.get("genre", ""),
                    "character_count": len(novel_context.get("characters", [])),
                    "chapter_count": len(novel_context.get("recent_chapters", [])),
                },
            },
        }
    except Exception as e:
        logger.error(f"创建对话失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
