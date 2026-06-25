"""
数据库管理器
负责数据库连接、会话管理和初始化（通过 Alembic 迁移）
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from contextlib import contextmanager
from pathlib import Path
from loguru import logger

from .models import Base


class DatabaseManager:
    """数据库管理器"""

    def __init__(self, db_path: str = "./data/storycraft.db"):
        self.db_path = db_path

        db_file = Path(db_path)
        db_file.parent.mkdir(parents=True, exist_ok=True)

        self.engine = create_engine(
            f"sqlite:///{db_path}",
            echo=False,
            connect_args={"check_same_thread": False}
        )

        # 创建所有表（新数据库）
        Base.metadata.create_all(self.engine)

        # 运行 Alembic 迁移（幂等，已应用的自动跳过）
        self._run_alembic_migrations()

        logger.info(f"数据库初始化完成: {db_path}")

        self.SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=self.engine
        )

    def _run_alembic_migrations(self):
        """运行 Alembic 迁移到最新版本"""
        try:
            from alembic.config import Config
            from alembic import command
            import os

            alembic_ini = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                "alembic.ini"
            )
            if not os.path.exists(alembic_ini):
                logger.warning("[Alembic] alembic.ini 未找到，跳过迁移")
                return

            alembic_cfg = Config(alembic_ini)
            # 覆盖 DB URL（支持自定义路径）
            alembic_cfg.set_main_option(
                "sqlalchemy.url",
                f"sqlite:///{os.path.abspath(self.db_path)}"
            )
            # 禁用 alembic 自己的日志输出
            alembic_cfg.set_section_option("logger_alembic", "level", "WARNING")
            alembic_cfg.set_section_option("logger_sqlalchemy", "level", "WARNING")

            with self.engine.connect() as conn:
                alembic_cfg.attributes['connection'] = conn
                command.upgrade(alembic_cfg, "head")
            logger.info("[Alembic] 数据库迁移完成")
        except Exception as e:
            logger.warning(f"[Alembic] 迁移跳过: {e}")

    @contextmanager
    def get_session(self) -> Session:
        """
        获取数据库会话（上下文管理器）

        使用方式:
            with db.get_session() as session:
                project = session.query(Project).get(project_id)
                session.add(project)
                # 自动提交或回滚
        """
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"数据库操作失败: {e}")
            raise
        finally:
            session.close()

    def get_session_direct(self) -> Session:
        """
        直接获取数据库会话（需要手动管理）

        使用方式:
            session = db.get_session_direct()
            try:
                project = session.query(Project).get(project_id)
                session.commit()
            finally:
                session.close()
        """
        return self.SessionLocal()

    def close(self):
        """关闭数据库连接"""
        self.engine.dispose()
        logger.info("数据库连接已关闭")

    def get_project(self, project_id: str):
        """
        获取项目（同步方法）

        Args:
            project_id: 项目ID

        Returns:
            Project 对象或 None
        """
        from .models import Project

        with self.get_session() as session:
            return session.query(Project).filter(Project.project_id == project_id).first()

    def update_project_state(self, project_id: str, state_json: str):
        """
        更新项目状态（同步方法）

        Args:
            project_id: 项目ID
            state_json: 状态 JSON 字符串
        """
        from .models import Project, ProjectState as DBProjectState
        import json

        with self.get_session() as session:
            # 查找或创建项目
            project = session.query(Project).filter(Project.project_id == project_id).first()
            if not project:
                # 创建新项目
                project = Project(
                    project_id=project_id,
                    user_id="default_user",
                    title=f"项目 {project_id}",
                    status="active",
                    config={}
                )
                session.add(project)
                session.flush()

            # 查找或创建项目状态
            state = session.query(DBProjectState).filter(DBProjectState.project_id == project_id).first()
            if not state:
                state = DBProjectState(project_id=project_id)
                session.add(state)

            # 更新状态（将 JSON 字符串解析后存储到各个字段）
            state_data = json.loads(state_json)
            state.characters_state = state_data.get("protagonist_state", {})
            state.foreshadowing = state_data.get("foreshadowing", [])
            state.strand_stats = state_data.get("strand_tracker", {})
            state.current_chapter = state_data.get("total_chapters", 0)

            # 将 chapter_meta 和 total_words 合并到 world_state 中存储
            world_state = state_data.get("progress", {})
            if state_data.get("chapter_meta"):
                world_state["_chapter_meta"] = state_data["chapter_meta"]
            if state_data.get("total_words"):
                world_state["_total_words"] = state_data["total_words"]
            state.world_state = world_state

            session.commit()
            logger.info(f"更新项目状态成功: {project_id}")

    def list_chapters(self, project_id: str):
        """
        获取项目的章节列表

        Args:
            project_id: 项目ID

        Returns:
            章节字典列表
        """
        from .models import Chapter

        with self.get_session() as session:
            chapters = session.query(Chapter).filter(
                Chapter.project_id == project_id
            ).order_by(Chapter.chapter_number).all()

            return [{
                "chapter_id": c.chapter_id,
                "chapter_number": c.chapter_number,
                "title": c.title,
                "status": c.status,
                "word_count": c.word_count,
                "file_path": c.file_path,
                "created_at": c.created_at.isoformat() if c.created_at else None
            } for c in chapters]

