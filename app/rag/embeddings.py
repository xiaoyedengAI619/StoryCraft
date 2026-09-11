"""
共享 Embedding 提供者。

为什么需要这个模块
------------------
此前系统里并存两套 embedding 模型：

  A) 本地 multilingual 模型（`paraphrase-multilingual-MiniLM-L12-v2`）
     —— 由 `RAGEngine` 加载，写入时通过 `_get_embedding()` 生成**显式向量**。
        `add_document` / `_update_rag` / `hybrid_retriever` / `reference_retriever`
        都走这条路径。

  B) chromadb 内置默认模型（ONNX MiniLM-L6-v2，**英文模型**）
     —— 凡是不显式传向量的地方都会落到这里：collection 未配置 embedding_function
        且写入时未给 embeddings（如 `character_manager._store_to_chromadb`、
        `MemoryManager.store_semantic`），或用 `query_texts` 查询时
        （`character_manager.search_characters`、`MemoryManager.search_semantic`）。

后果：同一个"语义检索"能力在系统里有两套互不相干的向量空间，其中一套还是
英文模型用于检索中文小说内容。实测对比（project_proj_e4650a35_content）：

    查询「主角与敌人的战斗场景」
      ONNX 默认模型    → 第4/5章正文块，距离 0.85~0.89
      multilingual 模型 → 第5/2/4章摘要，  距离 0.40~0.47
      两者结果重叠 0/3

首次运行与离线部署
------------------
模型目录约 1.4GB（单个 safetensors 达 448MB），**不可能随仓库分发**（超 GitHub
单文件 100MB 硬限）。加载策略统一由 `app/hf_offline.py` 决定（离线标志必须在导入
huggingface_hub **之前**设置，本模块被导入时已经太晚），本模块只负责按策略加载：

  1. 先按 `MODEL_CACHE_DIR`（默认 `./models`）做本地离线加载 —— 快且不联网；
  2. 策略允许联网且本地不存在时，下载到该目录 —— 全新 clone 的用户无需手动准备；
  3. 两者都失败时抛出带修复指引的异常。

环境变量见 `app/hf_offline.py` 的模块说明。
"""
from __future__ import annotations

import os
import threading
from typing import List, Optional

from loguru import logger

from app.hf_offline import (
    EMBEDDING_MODEL_ID,
    configure_hf_offline,
    download_allowed,
    get_model_cache_dir,
    is_hf_offline,
)

# 单一定义在 app/hf_offline.py（必须带组织名的完整 repo id），此处仅作兼容别名。
DEFAULT_EMBEDDING_MODEL = EMBEDDING_MODEL_ID

# 允许的"省略组织名"简称 → 完整 repo id。历史上 settings / .env 用的是短名，
# 而 hub 的缓存查找不会自动补前缀，于是本地有模型也会去联网、无网时直接失败。
_SHORT_MODEL_ALIASES = {
    "paraphrase-multilingual-MiniLM-L12-v2": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    "paraphrase-multilingual-mpnet-base-v2": "sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
    "all-MiniLM-L6-v2": "sentence-transformers/all-MiniLM-L6-v2",
    "all-mpnet-base-v2": "sentence-transformers/all-mpnet-base-v2",
    "distiluse-base-multilingual-cased-v2": "sentence-transformers/distiluse-base-multilingual-cased-v2",
}


def normalize_model_id(model_name: str) -> str:
    """把省略组织名的简称补全为完整 repo id（本地目录路径原样返回）。"""
    if not model_name or "/" in model_name or os.path.isdir(model_name):
        return model_name
    return _SHORT_MODEL_ALIASES.get(model_name, model_name)


# 二次确认：正常路径下 app/__init__.py 已决定好策略，这里只是保证单独加载本模块时同样生效。
configure_hf_offline()

_lock = threading.Lock()
_model = None
_model_name: Optional[str] = None


def _download_allowed() -> bool:
    """是否允许联网下载模型（离线时恒为 False）。"""
    return download_allowed()


def get_embedding_model(model_name: str = DEFAULT_EMBEDDING_MODEL):
    """加载并缓存 SentenceTransformer 模型（进程内单例，线程安全）。

    加载策略见模块文档：本地离线优先 → 允许时下载 → 失败给出可操作的报错。
    """
    model_name = normalize_model_id(model_name)
    global _model, _model_name
    if _model is not None and _model_name == model_name:
        return _model

    with _lock:
        if _model is not None and _model_name == model_name:
            return _model

        from sentence_transformers import SentenceTransformer

        cache_dir = get_model_cache_dir()
        os.makedirs(cache_dir, exist_ok=True)
        offline = is_hf_offline()

        # 第一层：本地缓存加载（离线模式，不联网）。
        # local_files_only=True 只在 hub 处于离线态时才真正阻止网络访问（transformers
        # 5.x 的 mistral tokenizer 补丁会绕过该参数直接调 model_info()），离线态由
        # app/hf_offline.py 在导入期决定，此处只读取不切换。
        try:
            model = SentenceTransformer(
                model_name,
                device="cpu",
                cache_folder=cache_dir,
                local_files_only=True,
            )
            logger.info(
                f"[Embeddings] 从本地缓存加载成功: {model_name} ({cache_dir}, offline={offline})"
            )
            _model, _model_name = model, model_name
            return _model
        except Exception as local_err:
            logger.info(f"[Embeddings] 本地缓存无 {model_name}，原因: {local_err}")

        # 第二层：按需下载（全新 clone 且允许联网的用户走这条）
        if _download_allowed() and not offline:
            try:
                logger.info(
                    f"[Embeddings] 正在下载模型 {model_name} 到 {cache_dir}"
                    "（首次运行需要联网，约数百 MB）..."
                )
                model = SentenceTransformer(
                    model_name,
                    device="cpu",
                    cache_folder=cache_dir,
                    local_files_only=False,
                )
                logger.info(f"[Embeddings] 下载并加载成功: {model_name}")
                _model, _model_name = model, model_name
                return _model
            except Exception as dl_err:
                raise RuntimeError(
                    f"无法加载 Embedding 模型 {model_name}：本地缓存（{cache_dir}）中不存在，"
                    f"联网下载也失败（{dl_err}）。\n"
                    f"可尝试：\n"
                    f"  1) 联网后重试，或执行  python scripts/download_models.py\n"
                    f"  2) 若已有模型，用环境变量指定目录：MODEL_CACHE_DIR=/path/to/models\n"
                    f"  3) 若需强制离线：设 HF_HUB_OFFLINE=1"
                ) from dl_err

        raise RuntimeError(
            f"Embedding 模型 {model_name} 在本地缓存（{cache_dir}）中不存在，"
            f"且当前进程处于离线模式（HF_HUB_OFFLINE 已生效）。\n"
            f"离线标志由模块导入期决定，无法在运行中解除——请选择其一：\n"
            f"  1) 先下载模型再启动：python scripts/download_models.py\n"
            f"     （该脚本在未设 HF_HUB_OFFLINE 的独立进程中运行，可以联网）\n"
            f"  2) 已下载到别处时，用环境变量指向它：MODEL_CACHE_DIR=/path/to/models\n"
            f"  3) 允许本进程联网下载：设 ALLOW_MODEL_DOWNLOAD=1（且不要设 HF_HUB_OFFLINE）"
        )

        # 第三层：离线且本地缺失 —— 给出可操作的报错，而不是让调用方猜
        raise RuntimeError(
            f"Embedding 模型 {model_name} 在本地缓存（{cache_dir}）中不存在，"
            f"且当前环境禁止联网下载。\n"
            f"请先执行：python scripts/download_models.py\n"
            f"或用 MODEL_CACHE_DIR 指向已下载的模型目录。"
        )


def embed_texts(
    texts: List[str],
    model_name: str = DEFAULT_EMBEDDING_MODEL,
) -> List[List[float]]:
    """把文本编码为**归一化**向量。

    归一化必须显式开启：SentenceTransformer 默认不归一化，实测未归一化向量模长
    可达 2.7~4.1，会导致：
      - 同一集合内不同来源的向量尺度不一致；
      - 任何假设 `1 - distance` 即相似度的代码（engine/memory 多处在用）失准。
    """
    model = get_embedding_model(model_name)
    vectors = model.encode(
        texts,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )
    return [v.tolist() for v in vectors]


# 切成模型窗口内的片段。留少量余量，避免特殊字符导致超出。
DEFAULT_CHUNK_TOKENS = 120
DEFAULT_CHUNK_OVERLAP = 24


def get_model_max_tokens(model_name: str = DEFAULT_EMBEDDING_MODEL) -> int:
    """模型的 token 窗口上限（超过部分在 encode 时会被静默截断）。"""
    model = get_embedding_model(model_name)
    return int(getattr(model, "max_seq_length", 128))


def chunk_by_tokens(
    text: str,
    chunk_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_CHUNK_OVERLAP,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
) -> List[str]:
    """按 **token** 窗口切分文本，而不是按字符数。

    为什么必须按 token：本项目的 embedding 模型
    `paraphrase-multilingual-MiniLM-L12-v2` 的 `max_seq_length` 是 128，
    而原先按 1000 **字符**切分 —— 中文里 1000 字符约合 650~750 token，
    意味着每个片段只有前约 1/6 进入向量，其余部分在检索时完全不可见。

    实测（同内容、不同切分粒度的 top-1 距离，越小越好）：
        chars_1000 -> 0.6965     （现状，5/6 被截断）
        tok_256    -> 0.3670
        tok_120    -> 0.3347     （默认，不截断）
        tok_64     -> 0.3122     （略好，但片段数翻倍）
        tok_32     -> 0.2928
    收益主要来自"不再截断"这一临界点，故默认取 120 并保留少量余量。

    overlap 用于避免语义被切口硬性割断。
    """
    model = get_embedding_model(model_name)
    tokenizer = model.tokenizer
    ids = tokenizer.encode(text, add_special_tokens=False)

    if not ids:
        return []

    step = max(1, chunk_tokens - max(0, overlap_tokens))
    chunks: List[str] = []
    for start in range(0, len(ids), step):
        piece = ids[start:start + chunk_tokens]
        if not piece:
            break
        chunks.append(tokenizer.decode(piece, skip_special_tokens=True))
        if start + chunk_tokens >= len(ids):
            break
    return chunks
