"""add conversation tables

Revision ID: 2a6529fb08fd
Revises: 006594e6ae02
Create Date: 2026-05-28 21:40:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '2a6529fb08fd'
down_revision: Union[str, None] = '006594e6ae02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(name: str) -> bool:
    """表是否已存在。

    必须幂等：本项目的 DatabaseManager.__init__ 先做 Base.metadata.create_all
    （会把 conversation_sessions / conversation_messages 一并建出来），再跑 alembic。
    因此在一个"已经 create_all 过、但 alembic_version 还停在 006594e6ae02"的库上，
    直接 create_table 会抛 "table conversation_sessions already exists"，
    整个 upgrade 中止 —— 并且被 _run_alembic_migrations 的 except 吞成一句 warning，
    后果是**所有后续迁移永远跑不到**。
    """
    bind = op.get_bind()
    return name in sa.inspect(bind).get_table_names()


def _has_index(table: str, index: str) -> bool:
    bind = op.get_bind()
    return index in {i['name'] for i in sa.inspect(bind).get_indexes(table)}


def upgrade() -> None:
    if not _table_exists('conversation_sessions'):
        op.create_table('conversation_sessions',
            sa.Column('session_id', sa.String(50), nullable=False),
            sa.Column('project_id', sa.String(50), sa.ForeignKey('projects.project_id'), nullable=False),
            sa.Column('title', sa.String(200), server_default='新对话'),
            sa.Column('novel_context', sa.JSON(), server_default='{}'),
            sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now()),
            sa.Column('is_active', sa.Boolean(), server_default=sa.text('1')),
            sa.PrimaryKeyConstraint('session_id')
        )
    if _table_exists('conversation_sessions') and not _has_index(
        'conversation_sessions', 'ix_conversation_sessions_project_id'
    ):
        op.create_index('ix_conversation_sessions_project_id', 'conversation_sessions', ['project_id'])

    if not _table_exists('conversation_messages'):
        op.create_table('conversation_messages',
            sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
            sa.Column('session_id', sa.String(50), sa.ForeignKey('conversation_sessions.session_id'), nullable=False),
            sa.Column('role', sa.String(20), nullable=False),
            sa.Column('content', sa.Text(), nullable=False),
            sa.Column('timestamp', sa.DateTime(), server_default=sa.func.now()),
            sa.Column('metadata', sa.JSON(), server_default='{}'),
            sa.PrimaryKeyConstraint('id')
        )
    if _table_exists('conversation_messages') and not _has_index(
        'conversation_messages', 'ix_conversation_messages_session_id'
    ):
        op.create_index('ix_conversation_messages_session_id', 'conversation_messages', ['session_id'])


def downgrade() -> None:
    if _table_exists('conversation_messages'):
        op.drop_table('conversation_messages')
    if _table_exists('conversation_sessions'):
        op.drop_table('conversation_sessions')
