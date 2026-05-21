"""
项目管理服务（重构版）
使用 SQLite 存储结构化数据，ChromaDB 仅用于向量检索
"""

import uuid
from typing import Optional, List, Dict, Any
from datetime import datetime
from loguru import logger

from app.models.project import (
    NovelProject,
    ProjectStatus,
    ProjectConfig,
    ProjectCreateRequest,
    ProjectResponse
)
from app.models.outline import Outline, DetailedOutline, ChapterOutline
from app.db import DatabaseManager, Project as DBProject, ProjectState, Outline as DBOutline
from app.ai_core.rag_engine import RAGEngine


class ProjectManager:
    """项目管理器（重构版）"""

    def __init__(
        self,
        db_manager: DatabaseManager,
        rag_engine: RAGEngine,
        redis_client=None
    ):
        self.db = db_manager
        self.rag_engine = rag_engine
        self.redis_client = redis_client
        logger.info("项目管理器初始化完成（使用 SQLite）")

    async def create_project(
        self,
        user_id: str,
        request: ProjectCreateRequest
    ) -> NovelProject:
        """创建项目"""
        try:
            project_id = f"proj_{uuid.uuid4().hex[:8]}"

            # 1. 存储到 SQLite
            with self.db.get_session() as session:
                db_project = DBProject(
                    project_id=project_id,
                    user_id=user_id,
                    title=request.title,
                    description=request.description,
                    status=ProjectStatus.CREATED.value,
                    config=request.config.model_dump()
                )
                session.add(db_project)

                # 初始化项目状态
                project_state = ProjectState(
                    project_id=project_id,
                    current_chapter=0,
                    characters_state={},
                    world_state={},
                    foreshadowing=[],
                    strand_stats={"quest": 0, "fire": 0, "constellation": 0}
                )
                session.add(project_state)

            # 2. 向量化项目设定，存储到 ChromaDB（用于 RAG 检索）
            await self._index_project_config(project_id, request)

            # 3. 缓存到 Redis
            project = NovelProject(
                project_id=project_id,
                user_id=user_id,
                title=request.title,
                description=request.description,
                status=ProjectStatus.CREATED,
                config=request.config
            )
            if self.redis_client:
                await self._cache_project(project)

            logger.info(f"项目创建成功: {project_id}")
            return project

        except Exception as e:
            logger.error(f"创建项目失败: {e}")
            raise

    async def _index_project_config(self, project_id: str, request: ProjectCreateRequest):
        """将项目配置向量化并存储到 ChromaDB（用于 RAG 检索）"""
        try:
            collection_name = f"project_{project_id}_config"
            collection = self.rag_engine.chroma_client.get_or_create_collection(
                name=collection_name
            )

            # 构建配置文本（用于向量化）
            config_text = f"""
项目标题：{request.title}
题材：{request.config.genre.value}
情节标签：{', '.join(request.config.plot_tags)}
情绪标签：{', '.join(request.config.emotion_tags)}
时空背景：{request.config.time_setting.value}
世界观设定：{request.config.world_setting or '未设定'}
自定义规则：{request.config.custom_rules or '无'}
            """

            # 向量化并存储
            embedding = self.rag_engine.model.encode(config_text).tolist()
            collection.add(
                ids=[f"{project_id}_config"],
                documents=[config_text],
                embeddings=[embedding],
                metadatas=[{"type": "config", "project_id": project_id}]
            )

            logger.info(f"项目配置已向量化: {project_id}")

        except Exception as e:
            logger.warning(f"向量化项目配置失败: {e}")

    async def _cache_project(self, project: NovelProject):
        """缓存项目到 Redis"""
        try:
            key = f"project:{project.project_id}:config"
            value = project.model_dump_json()
            await self.redis_client.setex(key, 3600, value)
        except Exception as e:
            logger.warning(f"缓存项目失败: {e}")

    async def get_project(
        self,
        project_id: str
    ) -> Optional[NovelProject]:
        """获取项目"""
        try:
            # 1. 先从 Redis 获取
            if self.redis_client:
                key = f"project:{project_id}:config"
                cached = await self.redis_client.get(key)
                if cached:
                    return NovelProject.model_validate_json(cached)

            # 2. 从 SQLite 获取
            with self.db.get_session() as session:
                db_project = session.query(DBProject).filter_by(project_id=project_id).first()
                if not db_project:
                    return None

                # 转换为 Pydantic 模型
                project = NovelProject(
                    project_id=db_project.project_id,
                    user_id=db_project.user_id,
                    title=db_project.title,
                    description=db_project.description,
                    status=ProjectStatus(db_project.status),
                    config=ProjectConfig(**db_project.config),
                    created_at=db_project.created_at,
                    updated_at=db_project.updated_at
                )

                # 缓存到 Redis
                if self.redis_client:
                    await self._cache_project(project)

                return project

        except Exception as e:
            logger.error(f"获取项目失败: {e}")
            return None

    async def list_user_projects(
        self,
        user_id: str
    ) -> List[ProjectResponse]:
        """获取用户的所有项目列表"""
        try:
            projects = []

            # 从 SQLite 查询
            with self.db.get_session() as session:
                db_projects = session.query(DBProject).filter_by(user_id=user_id).order_by(
                    DBProject.created_at.desc()
                ).all()

                for db_project in db_projects:
                    # 转换为 Pydantic 模型
                    project = NovelProject(
                        project_id=db_project.project_id,
                        user_id=db_project.user_id,
                        title=db_project.title,
                        description=db_project.description,
                        status=ProjectStatus(db_project.status),
                        config=ProjectConfig(**db_project.config),
                        created_at=db_project.created_at,
                        updated_at=db_project.updated_at
                    )

                    # 统计人物数量（从 entities 表）
                    from app.db.models import Entity
                    character_count = session.query(Entity).filter_by(
                        project_id=db_project.project_id,
                        entity_type="character"
                    ).count()

                    # 统计章节数量
                    from app.db.models import Chapter
                    chapter_count = session.query(Chapter).filter_by(
                        project_id=db_project.project_id
                    ).count()

                    # 计算进度
                    progress = self._calculate_progress(project)

                    project_response = ProjectResponse(
                        project=project,
                        character_count=character_count,
                        chapter_count=chapter_count,
                        progress=progress
                    )
                    projects.append(project_response)

            logger.info(f"获取用户 {user_id} 的项目列表，共 {len(projects)} 个项目")
            return projects

        except Exception as e:
            logger.error(f"获取项目列表失败: {e}")
            return []

    async def update_project_status(
        self,
        project_id: str,
        status: ProjectStatus
    ) -> bool:
        """更新项目状态"""
        try:
            with self.db.get_session() as session:
                db_project = session.query(DBProject).filter_by(project_id=project_id).first()
                if not db_project:
                    return False

                db_project.status = status.value
                db_project.updated_at = datetime.now()

            # 清除 Redis 缓存
            if self.redis_client:
                key = f"project:{project_id}:config"
                await self.redis_client.delete(key)

            logger.info(f"项目状态更新: {project_id} -> {status.value}")
            return True

        except Exception as e:
            logger.error(f"更新项目状态失败: {e}")
            return False

    async def update_project(
        self,
        project_id: str,
        updates: Dict[str, Any]
    ) -> bool:
        """更新项目字段

        顶层字段直接更新 DB 列（title, description, status）。
        config 内的字段（genre, target_word_count 等）合并到 JSON 列。
        """
        try:
            with self.db.get_session() as session:
                db_project = session.query(DBProject).filter_by(project_id=project_id).first()
                if not db_project:
                    return False

                top_level_fields = {"title", "description", "status"}

                config_keys = {
                    "genre", "time_setting", "plot_tags", "emotion_tags",
                    "max_tokens", "temperature", "world_setting", "custom_rules",
                    "template_id", "target_word_count",
                }

                config_updated = False
                config_data = dict(db_project.config) if db_project.config else {}

                for key, value in updates.items():
                    if value is None:
                        continue
                    if key in top_level_fields:
                        setattr(db_project, key, value)
                    elif key == "config" and isinstance(value, dict):
                        config_data.update(value)
                        config_updated = True
                    elif key in config_keys:
                        config_data[key] = value
                        config_updated = True

                if config_updated:
                    db_project.config = config_data

                db_project.updated_at = datetime.now()

            if self.redis_client:
                cache_key = f"project:{project_id}:config"
                await self.redis_client.delete(cache_key)

            logger.info(f"项目更新成功: {project_id}")
            return True
        except Exception as e:
            logger.error(f"更新项目失败: {e}")
            return False

    async def delete_project(self, project_id: str) -> bool:
        """删除项目"""
        try:
            with self.db.get_session() as session:
                db_project = session.query(DBProject).filter_by(project_id=project_id).first()
                if not db_project:
                    return False
                session.delete(db_project)
                session.commit()
            logger.info(f"项目已删除: {project_id}")
            return True
        except Exception as e:
            logger.error(f"删除项目失败: {e}")
            return False

    async def get_project_response(
        self,
        project_id: str
    ) -> Optional[ProjectResponse]:
        """获取项目响应（包含统计信息）"""
        try:
            project = await self.get_project(project_id)
            if not project:
                return None

            with self.db.get_session() as session:
                # 统计人物数量
                from app.db.models import Entity
                character_count = session.query(Entity).filter_by(
                    project_id=project_id,
                    entity_type="character"
                ).count()

                # 统计章节数量
                from app.db.models import Chapter
                chapter_count = session.query(Chapter).filter_by(
                    project_id=project_id
                ).count()

                # 当前写作章节
                state = session.query(ProjectState).filter_by(project_id=project_id).first()
                current_chapter = state.current_chapter if state else 0

            # 计算进度
            progress = self._calculate_progress(project)

            return ProjectResponse(
                project=project,
                character_count=character_count,
                chapter_count=chapter_count,
                current_chapter=current_chapter,
                progress=progress
            )

        except Exception as e:
            logger.error(f"获取项目响应失败: {e}")
            return None

    def _calculate_progress(self, project: NovelProject) -> float:
        """计算项目进度"""
        status_progress = {
            ProjectStatus.CREATED: 0.0,
            ProjectStatus.OUTLINE_GENERATING: 10.0,
            ProjectStatus.OUTLINE_COMPLETED: 25.0,
            ProjectStatus.DETAILED_GENERATING: 35.0,
            ProjectStatus.DETAILED_COMPLETED: 50.0,
            ProjectStatus.CHAPTER_OUTLINE_GENERATING: 60.0,
            ProjectStatus.CHAPTER_OUTLINE_COMPLETED: 75.0,
            ProjectStatus.WRITING: 85.0,
            ProjectStatus.COMPLETED: 100.0,
            ProjectStatus.ARCHIVED: 100.0,
        }
        return status_progress.get(project.status, 0.0)

    async def store_outline(
        self,
        project_id: str,
        outline: Outline
    ) -> bool:
        """存储大纲"""
        try:
            # 1. 存储到 SQLite
            with self.db.get_session() as session:
                db_outline = DBOutline(
                    outline_id=outline.outline_id,
                    project_id=project_id,
                    title=outline.title,
                    theme=outline.theme,
                    core_conflict=outline.core_conflict,
                    sections=[section.model_dump() for section in outline.sections]
                )
                session.add(db_outline)

                # 更新项目状态
                db_project = session.query(DBProject).filter_by(project_id=project_id).first()
                if db_project:
                    db_project.status = ProjectStatus.OUTLINE_COMPLETED.value
                    db_project.updated_at = datetime.now()

            # 2. 向量化大纲内容，存储到 ChromaDB
            await self._index_outline(project_id, outline)

            logger.info(f"大纲已存储: {outline.outline_id}")
            return True

        except Exception as e:
            logger.error(f"存储大纲失败: {e}")
            return False

    async def _index_outline(self, project_id: str, outline: Outline):
        """将大纲向量化并存储到 ChromaDB"""
        try:
            collection_name = f"project_{project_id}_content"
            collection = self.rag_engine.chroma_client.get_or_create_collection(
                name=collection_name
            )

            # 构建大纲文本
            outline_text = f"""
大纲标题：{outline.title}
主题：{outline.theme}
核心冲突：{outline.core_conflict}

章节概要：
"""
            for section in outline.sections:
                outline_text += f"\n{section.title}: {section.summary}"

            # 向量化并存储
            embedding = self.rag_engine.model.encode(outline_text).tolist()
            collection.add(
                ids=[outline.outline_id],
                documents=[outline_text],
                embeddings=[embedding],
                metadatas=[{"type": "outline", "project_id": project_id}]
            )

            logger.info(f"大纲已向量化: {outline.outline_id}")

        except Exception as e:
            logger.warning(f"向量化大纲失败: {e}")

    async def get_outline(
        self,
        project_id: str,
        outline_id: str
    ) -> Optional[Outline]:
        """获取大纲"""
        try:
            with self.db.get_session() as session:
                db_outline = session.query(DBOutline).filter_by(
                    outline_id=outline_id,
                    project_id=project_id
                ).first()

                if not db_outline:
                    return None

                # 转换为 Pydantic 模型
                from app.models.outline import OutlineSection
                outline = Outline(
                    outline_id=db_outline.outline_id,
                    title=db_outline.title,
                    theme=db_outline.theme,
                    core_conflict=db_outline.core_conflict,
                    sections=[OutlineSection(**section) for section in db_outline.sections]
                )

                return outline

        except Exception as e:
            logger.error(f"获取大纲失败: {e}")
            return None
