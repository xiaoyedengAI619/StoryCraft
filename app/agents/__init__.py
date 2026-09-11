"""
Agent 层 — StoryCraft 中央调度器和领域 Agent

注意：ContextAgent 与 DataAgent 的**活跃实现**位于 app/services/
（app/services/context_agent.py、app/services/data_agent.py），
由 main.py 实例化并注入 app.state。
本目录下曾存在同名的 app/agents/context.py 与 app/agents/data.py，
但它们是迁移半途留下的旧版本（经比对：不包含任何活跃实现所缺少的定义，
且缺少 _build_hot_entities / _build_volume_context / _load_genre_guidance /
_build_long_term_memory 等后续新增能力），且零引用，已删除。
"""

from .base import BaseAgent
from .quality import QualityAgent
from .genre import GenreAgent
from .relationship import RelationshipAgent
from .conversation import ConversationAgent
from .diagnostics import StoryDiagnosticsAgent

__all__ = [
    "BaseAgent",
    "QualityAgent",
    "GenreAgent",
    "RelationshipAgent",
    "ConversationAgent",
    "StoryDiagnosticsAgent",
]
