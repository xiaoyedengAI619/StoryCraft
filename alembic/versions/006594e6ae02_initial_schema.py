"""initial_schema

基准迁移 — 当前 DB 完整 schema 快照。
所有已由 create_all() + 历史手动迁移创建的列/索引/约束在此声明，
使用 IF NOT EXISTS / try-except 确保幂等。

Revision ID: 006594e6ae02
Revises:
Create Date: 2026-05-28 16:01:23.943150
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from loguru import logger

revision: str = '006594e6ae02'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _add_column_safe(table: str, column: str, col_type: str) -> None:
    """SQLite 安全加列 — 已存在则跳过"""
    try:
        op.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
        logger.info(f"[Alembic] +{table}.{column}")
    except Exception:
        pass  # 列已存在


def upgrade() -> None:
    # chapters 表 — 历史迁移列
    _add_column_safe("chapters", "content_hash", "VARCHAR(64) DEFAULT ''")
    _add_column_safe("chapters", "volume_id", "VARCHAR(50)")
    _add_column_safe("chapters", "chapter_outline", "TEXT")

    # chapters 索引 + 外键
    try:
        op.create_index(op.f('ix_chapters_volume_id'), 'chapters', ['volume_id'], unique=False)
    except Exception:
        pass
    try:
        op.create_foreign_key(None, 'chapters', 'volumes', ['volume_id'], ['volume_id'])
    except Exception:
        pass

    # relationships 表 — Phase 2 迁移列
    _add_column_safe("relationships", "mutual_emotion", "TEXT")
    _add_column_safe("relationships", "interaction_summary", "TEXT")
    _add_column_safe("relationships", "evolution_stage", "VARCHAR(50)")
    _add_column_safe("relationships", "last_interaction_chapter", "INTEGER")


def downgrade() -> None:
    # 基准迁移不回退
    pass
