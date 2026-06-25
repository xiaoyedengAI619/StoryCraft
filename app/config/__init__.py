"""
配置层 — 应用配置、数据模型/模式
"""

from .settings import ai_config
from .schemas import GenerateRequest, GenerateResponse, RAGContext, ShortMemory

__all__ = [
    "ai_config",
    "GenerateRequest",
    "GenerateResponse",
    "RAGContext",
    "ShortMemory",
]
