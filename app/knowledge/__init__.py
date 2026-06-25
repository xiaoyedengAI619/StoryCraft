"""
知识层 — 题材模板、Prompt 管理、社区检测、关系信号
"""

from .genre_templates import GenreTemplates
from .prompt_loader import PromptLoader
from .prompt_manager import PromptManager
from .community_detection import LouvainCommunityDetector
from .relationship_signals import signal_model

__all__ = [
    "GenreTemplates",
    "PromptLoader",
    "PromptManager",
    "LouvainCommunityDetector",
    "signal_model",
]
