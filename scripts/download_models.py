"""
模型下载脚本

用于预先下载所需的 AI 模型，避免首次启动时网络问题
"""

import os
from pathlib import Path
from sentence_transformers import SentenceTransformer
from loguru import logger

# 模型列表
MODELS = [
    "paraphrase-multilingual-MiniLM-L12-v2",  # 主要 Embedding 模型
    "all-MiniLM-L6-v2",  # 备用 Embedding 模型
]

RERANK_MODELS = [
    "cross-encoder/ms-marco-MiniLM-L-6-v2",  # Rerank 模型
]


def download_models():
    """下载所有模型"""

    # 创建模型缓存目录
    models_dir = Path("./models")
    models_dir.mkdir(exist_ok=True)

    logger.info("=" * 60)
    logger.info("🚀 开始下载 AI 模型...")
    logger.info("=" * 60)

    # 下载 Embedding 模型
    for model_name in MODELS:
        try:
            logger.info(f"正在下载: {model_name}")
            model = SentenceTransformer(
                model_name,
                cache_folder=str(models_dir),
                device="cpu"
            )
            logger.info(f"✅ {model_name} 下载成功")
        except Exception as e:
            logger.error(f"❌ {model_name} 下载失败: {e}")

    # 下载 Rerank 模型
    for model_name in RERANK_MODELS:
        try:
            logger.info(f"正在下载: {model_name}")
            from sentence_transformers import CrossEncoder
            model = CrossEncoder(
                model_name,
                device="cpu"
            )
            logger.info(f"✅ {model_name} 下载成功")
        except Exception as e:
            logger.error(f"❌ {model_name} 下载失败: {e}")

    logger.info("=" * 60)
    logger.info("🎉 模型下载完成！")
    logger.info("=" * 60)
    logger.info(f"模型已保存到: {models_dir.absolute()}")


if __name__ == "__main__":
    download_models()
