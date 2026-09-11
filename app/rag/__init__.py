"""
RAG 层：检索引擎、混合检索、Prompt 索引/检索、参考资料库
"""

# 离线策略在 app/__init__.py 里就已确定（必须早于任何 HF 相关导入）；这里再确认一次，
# 保证单独 import app.rag 时同样生效。详见 app/hf_offline.py。
from app.hf_offline import configure_hf_offline as _configure_hf_offline

_configure_hf_offline()

from .engine import RAGEngine
from .hybrid_retriever import HybridRetriever, AdaptiveRetriever, RetrievalResult
from .prompt_indexer import PromptIndexer
from .prompt_retriever import PromptRetriever
from .reference_indexer import ReferenceIndexer
from .reference_retriever import ReferenceRetriever

__all__ = [
    "RAGEngine",
    "HybridRetriever",
    "AdaptiveRetriever",
    "RetrievalResult",
    "PromptIndexer",
    "PromptRetriever",
    "ReferenceIndexer",
    "ReferenceRetriever",
]
