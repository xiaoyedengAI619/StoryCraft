"""
模型下载脚本

用途：在首次启动前把运行所需的 AI 模型下载到**项目内的缓存目录**，
避免首次启动时的网络等待与超时。

注意（历史 bug）：原实现里 CrossEncoder 没有传 cache_folder，
模型会被下到默认的 ~/.cache/huggingface，而加载端读的是 ./models，
导致"下载成功但依然找不到模型"。现在两条路径共用
app/rag/embeddings.py 的 get_model_cache_dir()，不再出现这种错位。

用法：
    python scripts/download_models.py
可用环境变量 MODEL_CACHE_DIR 指定其它缓存目录。
"""
import os
import sys
from pathlib import Path

# 本脚本的用途就是联网下载，必须**在导入 app 之前**解除离线策略：
# app 包会在导入时（app/__init__.py）按环境变量决定是否置 HF_HUB_OFFLINE=1，
# 一旦置上，huggingface_hub 的常量就被固化，本进程再也无法下载。
os.environ["ALLOW_MODEL_DOWNLOAD"] = "1"
if os.getenv("HF_HUB_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on"):
    print("注意：检测到环境变量 HF_HUB_OFFLINE=1，下载脚本已临时覆盖为联网模式。")
os.environ.pop("HF_HUB_OFFLINE", None)
os.environ.pop("TRANSFORMERS_OFFLINE", None)

# 允许直接以脚本方式运行（把项目根加入 sys.path）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loguru import logger
from app.rag.embeddings import get_model_cache_dir, DEFAULT_EMBEDDING_MODEL

# 与代码实际使用保持一致：
#   - 正文/记忆的 Embedding：DEFAULT_EMBEDDING_MODEL（由 RAGEngine 使用）
#   - 混合检索的 Reranker：cross-encoder（由 HybridRetriever 使用）
# 原先列表里的 all-MiniLM-L6-v2 是"备用"，但全项目零引用，已在仓库清理时移除。
EMBEDDING_MODELS = [DEFAULT_EMBEDDING_MODEL]
RERANK_MODELS = ["cross-encoder/ms-marco-MiniLM-L-6-v2"]


def download_models() -> int:
    """下载所有必需模型，返回失败数量。"""
    cache_dir = Path(get_model_cache_dir())
    cache_dir.mkdir(parents=True, exist_ok=True)

    logger.info("=" * 60)
    logger.info("开始下载运行所需的 AI 模型")
    logger.info(f"缓存目录: {cache_dir.absolute()}")
    logger.info("（首次下载约 600MB+，请保持网络畅通）")
    logger.info("=" * 60)

    failed = 0

    from sentence_transformers import SentenceTransformer, CrossEncoder

    for model_name in EMBEDDING_MODELS:
        try:
            logger.info(f"正在下载 Embedding 模型: {model_name}")
            SentenceTransformer(model_name, cache_folder=str(cache_dir), device="cpu")
            logger.info(f"✅ {model_name}")
        except Exception as e:
            logger.error(f"❌ {model_name} 下载失败: {e}")
            failed += 1

    for model_name in RERANK_MODELS:
        try:
            logger.info(f"正在下载 Rerank 模型: {model_name}")
            # cache_folder 必须传，否则会落到默认 HF 缓存目录，加载端读不到
            CrossEncoder(model_name, device="cpu", cache_folder=str(cache_dir))
            logger.info(f"✅ {model_name}")
        except Exception as e:
            logger.error(f"❌ {model_name} 下载失败: {e}")
            failed += 1

    logger.info("=" * 60)
    if failed:
        logger.warning(f"完成，但有 {failed} 个模型下载失败。")
    else:
        logger.info("全部模型就绪。")
    logger.info("=" * 60)
    return failed


if __name__ == "__main__":
    raise SystemExit(1 if download_models() else 0)
