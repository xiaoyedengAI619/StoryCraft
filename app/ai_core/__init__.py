"""
AI Core Module - StoryCraft 核心 AI 服务层

这个模块负责整个 AI 小说生成的核心逻辑，包括：
- LLM 客户端
- RAG 检索引擎
- Prompt 管理
"""

# 新架构导出
from .llm_client import LLMClient
from .rag_engine import RAGEngine

# 旧架构导出（保留兼容）
try:
    from .orchestrator import AIOrchestrator
    from .schemas import GenerateRequest, GenerateResponse
    __all__ = ["LLMClient", "RAGEngine", "AIOrchestrator", "GenerateRequest", "GenerateResponse"]
except ImportError:
    __all__ = ["LLMClient", "RAGEngine"]
