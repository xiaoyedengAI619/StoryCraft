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


def upgrade() -> None:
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
    op.create_index('ix_conversation_sessions_project_id', 'conversation_sessions', ['project_id'])

    op.create_table('conversation_messages',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('session_id', sa.String(50), sa.ForeignKey('conversation_sessions.session_id'), nullable=False),
        sa.Column('role', sa.String(20), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('timestamp', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('metadata', sa.JSON(), server_default='{}'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_conversation_messages_session_id', 'conversation_messages', ['session_id'])


def downgrade() -> None:
    op.drop_table('conversation_messages')
    op.drop_table('conversation_sessions')
