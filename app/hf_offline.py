"""
HuggingFace 离线 / 联网策略的**唯一入口**。

为什么必须单独一个模块、且必须在最早时机执行
--------------------------------------------
`huggingface_hub` 在**导入时**读取 `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE`，把结果
固化进 `huggingface_hub.constants.HF_HUB_OFFLINE`；`is_offline_mode()` 读的是这个
**常量**，不是环境变量。所以"先导入、后设环境变量"完全无效——这正是本项目踩过的坑：

  `app.core.memory` → chromadb 会先于 `app.rag.embeddings` 导入 transformers /
  huggingface_hub。于是进程被判定为"在线"，接下来
  `SentenceTransformer(..., local_files_only=True)` 虽然能从本地缓存把权重加载出来
  （日志里能看到 BertModel LOAD REPORT），但 transformers 5.x 的
  `_patch_mistral_regex` 会先调 `is_offline_mode()`，得到 False 后走
  `model_info(repo_id)` 发起**真实 HTTP 请求**；无网络或代理不通时抛
  `WinError 10060/10061`，表现为"本地明明有模型却加载失败"。

因此策略在 `app/__init__.py` 里、任何子模块被导入之前就确定（`app.rag.embeddings`
只做二次确认，成本为零）。

策略（可用环境变量覆盖）
------------------------
  MODEL_CACHE_DIR        模型缓存目录（默认 ./models）
  ALLOW_MODEL_DOWNLOAD=1 允许联网下载（优先级最高，用于全新 clone 首次运行）
  HF_HUB_OFFLINE=1       强制离线
  HF_HUB_OFFLINE=0       强制联网（不尝试离线）
默认（以上都没设）：**本地缓存已齐备就完全离线**（避免代理不通导致长时间超时），
缓存缺失则允许联网下载。这样既能给老用户"零网络启动"，也能让新用户开箱即用。
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Optional

TRUE_VALUES = ("1", "true", "yes", "on")
FALSE_VALUES = ("0", "false", "no", "off")

# ⚠️ 必须使用**带组织名的完整 repo id**：缓存目录按 repo id 命名
# （models--sentence-transformers--<name>），huggingface_hub 的缓存查找不像
# SentenceTransformer 那样会自动补 "sentence-transformers/" 前缀。用短名时 hub
# 找不到本地缓存，即使文件齐全也会去联网（无网环境表现为超时后失败）。
EMBEDDING_MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
RERANK_MODEL_ID = "cross-encoder/ms-marco-MiniLM-L-6-v2"

DEFAULT_MODEL_CACHE_DIR = "./models"

_lock = threading.Lock()
_offline: Optional[bool] = None


def env_raw(name: str) -> str:
    return os.getenv(name, "").strip().lower()


def env_truthy(name: str) -> bool:
    return env_raw(name) in TRUE_VALUES


def env_falsy(name: str) -> bool:
    return env_raw(name) in FALSE_VALUES


def get_model_cache_dir() -> str:
    """模型缓存目录。默认 ./models，可用 MODEL_CACHE_DIR 覆盖。"""
    return os.getenv("MODEL_CACHE_DIR") or DEFAULT_MODEL_CACHE_DIR


def repo_cache_dir(model_id: str) -> Path:
    """某个 HF repo 在缓存目录里的落盘位置（hub 的命名规则）。"""
    return Path(get_model_cache_dir()) / ("models--" + model_id.replace("/", "--"))


def _cache_ready() -> bool:
    """运行所需模型是否都已在本地缓存里。"""
    return repo_cache_dir(EMBEDDING_MODEL_ID).is_dir() and repo_cache_dir(RERANK_MODEL_ID).is_dir()


def decide_offline() -> bool:
    """按环境变量与本地缓存情况决定是否完全离线。"""
    if env_truthy("HF_HUB_OFFLINE") or env_truthy("TRANSFORMERS_OFFLINE"):
        return True
    # 显式 0：用户明确要求保持联网能力
    if env_falsy("HF_HUB_OFFLINE") or env_falsy("TRANSFORMERS_OFFLINE"):
        return False
    if env_truthy("ALLOW_MODEL_DOWNLOAD"):
        return False
    return _cache_ready()


def download_allowed() -> bool:
    """是否允许联网下载模型（离线时恒为 False）。"""
    if env_truthy("HF_HUB_OFFLINE") or env_truthy("TRANSFORMERS_OFFLINE"):
        return False
    if env_falsy("ALLOW_MODEL_DOWNLOAD"):
        return False
    return True


def _sync_imported_constants(offline: bool) -> None:
    """若 huggingface_hub 已被更早导入，把固化常量同步过来。

    `is_offline_mode()` 读的是 `huggingface_hub.constants.HF_HUB_OFFLINE`，改这个属性
    对**所有**调用方立即生效（包括 transformers 内部 `from ... import is_offline_mode`）。
    """
    try:
        import huggingface_hub.constants as C

        C.HF_HUB_OFFLINE = bool(offline)
    except Exception:  # 尚未安装 / 尚未导入都不影响环境变量路径
        pass


def configure_hf_offline(force: Optional[bool] = None) -> bool:
    """确定并落地离线策略（幂等，进程内只决定一次）。

    Args:
        force: 传入 True/False 可显式指定；默认按 `decide_offline()` 判定。

    Returns:
        当前进程是否处于 HF 离线模式。
    """
    global _offline
    with _lock:
        if _offline is not None and force is None:
            return _offline
        offline = decide_offline() if force is None else bool(force)
        if offline:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        _sync_imported_constants(offline)
        _offline = offline
        return offline


def is_hf_offline() -> bool:
    """当前进程是否处于 HF 离线模式（未初始化则先初始化）。"""
    return configure_hf_offline()
