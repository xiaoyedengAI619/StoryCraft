"""
Agent 包 — 向后兼容重导出
所有 Agent 已迁移到 app.agents/，此处保留兼容。
"""

from app.agents.quality import QualityAgent
from app.agents.genre import GenreAgent
from app.agents.relationship import RelationshipAgent

__all__ = ["QualityAgent", "GenreAgent", "RelationshipAgent"]
