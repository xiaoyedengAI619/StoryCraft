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
    DEEPSEEK_MODEL: str = "deepseek-chat"

    # Embedding 配置（本地 sentence-transformers 模型）
    EMBEDDING_MODEL: str = "paraphrase-multilingual-MiniLM-L12-v2"

    # ChromaDB 配置
    CHROMA_PATH: str = "./data/chroma"

    # 生成参数
    DEFAULT_MAX_TOKENS: int = 2000
    DEFAULT_TEMPERATURE: float = 0.7
    MAX_RETRIES: int = 3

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
