"""add content column to outlines and detailed_outlines

背景
----
`GET /outline` 与 `GET /detailed-outline` 返回的 `content` 字段原本是
`json.dumps(sections)` 临时生成的（ProjectManager/outline_routes），
而两张表都**没有** `content` 列。于是"保存"存在两难：

- 前端编辑器里展示的是 `outlineToMarkdown(sections)` 渲染出的 markdown；
- `PUT /outline` 只读 title/theme/core_conflict/sections，markdown 被直接丢弃；
- `PUT /detailed-outline` 对 content 做 json.loads()，markdown 解析失败后
  退化成 `{"raw_text": "..."}`，结构化 sections 被覆盖且不可逆。

本次迁移给两张表补上真正持久化的 `content` 列，使 markdown 成为可保存的真源。

Revision ID: b3f1c9d4a27e
Revises: 2a6529fb08fd
Create Date: 2026-09-11
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = 'b3f1c9d4a27e'
down_revision: Union[str, None] = '2a6529fb08fd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    """列是否已存在。

    迁移必须幂等：本项目的 DatabaseManager 在 __init__ 里先做
    Base.metadata.create_all（会把**新列**一并建出来），再跑 alembic。
    此时 alembic_version 可能还没前进，直接 add_column 会因列已存在而失败，
    并被 _run_alembic_migrations 的 except 吞成一句 warning，导致迁移静默跳过。
    """
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table not in inspector.get_table_names():
        return False
    return column in {c['name'] for c in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column('outlines', 'content'):
        op.add_column('outlines', sa.Column('content', sa.Text(), nullable=True))
    if not _has_column('detailed_outlines', 'content'):
        op.add_column('detailed_outlines', sa.Column('content', sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_column('detailed_outlines', 'content'):
        op.drop_column('detailed_outlines', 'content')
    if _has_column('outlines', 'content'):
        op.drop_column('outlines', 'content')
