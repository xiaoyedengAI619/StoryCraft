"""
AI Core 配置模块

管理所有 AI 相关的配置参数
"""

from pydantic_settings import BaseSettings


class AIConfig(BaseSettings):
    """
    AI 核心配置

    从环境变量或 .env 文件中读取配置
    """

    # DeepSeek API 配置
    DEEPSEEK_API_KEY: str
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
    DEEPSEEK_MODEL: str = "deepseek-flash"

    # Embedding 配置（本地 sentence-transformers 模型）
    # ⚠️ 必须是**带组织名的完整 repo id**，否则 huggingface_hub 找不到本地缓存会去联网。
    # 见 app/hf_offline.py。短名/别名由 app/rag/embeddings.normalize_model_id() 兜底。
    EMBEDDING_MODEL: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    # ChromaDB 配置
    CHROMA_PATH: str = "./data/chroma"

    # 生成参数
    DEFAULT_MAX_TOKENS: int = 2000
    DEFAULT_TEMPERATURE: float = 0.7
    # 注意：模型上限/预算类配置统一放在 app/core/read_budget.py
    # （窗口、输出上限、读取预算、装配预算），这里不再放无人读取的重试次数。

    # RAG 配置
    RAG_TOP_K: int = 3

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": True,
        "extra": "ignore",  # 忽略 .env 中未声明的字段（如 Redis 配置）
    }


# 全局配置实例
ai_config = AIConfig()
