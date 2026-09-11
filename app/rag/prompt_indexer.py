"""
Prompt 索引器
将 prompt/ 目录下所有 .md 文件向量化索引到 ChromaDB，用于语义检索
"""

import os
import re
from pathlib import Path
from typing import Dict, List, Optional
from loguru import logger
import chromadb
from chromadb.utils import embedding_functions
from app.rag.embeddings import get_model_cache_dir, get_embedding_model, DEFAULT_EMBEDDING_MODEL

# 不要在此处 setdefault("HF_HUB_OFFLINE", "1")：那会永久禁止联网，
# 使用户在缺少本地模型时无法自动下载。离线策略由 app/rag/embeddings.py 管理。


class PromptIndexer:
    """将 prompt/ 目录的 .md 文件索引到 ChromaDB"""

    COLLECTION_NAME = "writing_patterns"
    PROMPT_ROOT = Path(__file__).parent.parent.parent / "prompt"

    # 使用项目已有的多语言 embedding 模型。
    # 单一来源：app/rag/embeddings.py 的 DEFAULT_EMBEDDING_MODEL（含组织名的完整
    # repo id），否则 huggingface_hub 找不到本地缓存会去联网；见 app/hf_offline.py。
    EMBEDDING_MODEL = DEFAULT_EMBEDDING_MODEL

    def __init__(self, chroma_path: str = "./data/chroma", chroma_client=None):
        """
        Args:
            chroma_path: ChromaDB 数据路径
            chroma_client: 可选的共享 ChromaDB 客户端（避免重复创建 PersistentClient）
        """
        if chroma_client:
            self.chroma_client = chroma_client
        else:
            self.chroma_client = chromadb.PersistentClient(
                path=chroma_path,
                settings=chromadb.config.Settings(anonymized_telemetry=False),
            )
        self._embedding_fn = None
        self._collection = None
        logger.info(f"PromptIndexer 初始化: chroma_path={chroma_path}")

    def _get_embedding_fn(self):
        """返回与全项目一致的 embedding 函数。

        为什么不用 chunk 自带的那两个：
          - `SentenceTransformerEmbeddingFunction` 不接受 cache_folder，
            会改用 `~/.cache/huggingface`，与本项目的 `./models` 缓存目录不一致，
            导致"模型明明下载过却仍要再下一次"；
          - 它失败时原实现会静默降级到 `DefaultEmbeddingFunction()`（英文 ONNX），
            于是 prompt 索引用英文模型、而正文索引用多语言模型，两者互不相干。

        这里改为复用 app/rag/embeddings.py 的共享 provider：同一个模型、
        同一个缓存目录、同样的归一化。
        """
        if self._embedding_fn is None:
            from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

            class SharedEmbeddingFunction(EmbeddingFunction[Documents]):
                def __init__(self, model_name: str):
                    self.model_name = model_name

                def __call__(self, input: Documents) -> Embeddings:  # noqa: A002
                    return embed_texts(list(input), model_name=self.model_name)

                @staticmethod
                def name() -> str:
                    return "shared_multilingual"

            self._embedding_fn = SharedEmbeddingFunction(self.EMBEDDING_MODEL)
            logger.info(f"Prompt embedding 使用共享模型: {self.EMBEDDING_MODEL}")
        return self._embedding_fn

    @property
    def collection(self):
        if self._collection is None:
            # chromadb 会把创建时的 embedding function 持久化到集合配置里。
            # 之后再传入**不同**的函数会被拒绝：
            #   "An embedding function already exists in the collection configuration,
            #    and a new one is provided ... new vs persisted"
            # 老库里的 prompt_index 集合记录的是 sentence_transformer 类型，
            # 因此这里按记录重建同类型的函数以保持兼容；只有全新集合才用共享 provider
            # （共享 provider 统一走 MODEL_CACHE_DIR，且保证归一化）。
            try:
                existing = self.chroma_client.get_collection(name=self.COLLECTION_NAME)
                persisted = None
                try:
                    cfg = existing.configuration_json or {}
                    ef_cfg = (cfg.get("embedding_function") or {})
                    persisted = ef_cfg.get("name")
                except Exception:
                    persisted = None

                if persisted and "sentence_transformer" in str(persisted):
                    self._embedding_fn = (
                        embedding_functions.SentenceTransformerEmbeddingFunction(
                            model_name=self.EMBEDDING_MODEL
                        )
                    )
                    self._collection = self.chroma_client.get_collection(
                        name=self.COLLECTION_NAME,
                        embedding_function=self._embedding_fn,
                    )
                    logger.info(
                        f"Prompt 集合已存在，沿用其 sentence_transformer 配置: {self.COLLECTION_NAME}"
                    )
                    return self._collection
            except Exception as e:
                logger.debug(f"复用既有 Prompt 集合失败，将新建: {e}")

            ef = self._get_embedding_fn()
            self._collection = self.chroma_client.get_or_create_collection(
                name=self.COLLECTION_NAME,
                embedding_function=ef,
                metadata={"hnsw:space": "cosine"}
            )
        return self._collection

    def is_indexed(self) -> bool:
        """检查是否已索引过"""
        try:
            col = self.collection
            return col.count() > 0
        except Exception:
            return False

    def build_index(self, force: bool = False) -> int:
        """
        遍历 prompt/ 目录，索引所有 .md 文件

        Args:
            force: 是否强制重建索引

        Returns:
            索引的文档数
        """
        if self.is_indexed() and not force:
            count = self.collection.count()
            logger.info(f"Prompt 索引已存在 ({count} 个文档)，跳过构建")
            return count

        if force and self.is_indexed():
            logger.info("强制重建索引，删除旧数据...")
            self.chroma_client.delete_collection(self.COLLECTION_NAME)
            self._collection = None

        documents = []
        metadatas = []
        ids = []

        for md_file in self.PROMPT_ROOT.rglob("*.md"):
            try:
                chunks = self._chunk_file(md_file)
                for i, (chunk_id, chunk_text, meta) in enumerate(chunks):
                    ids.append(chunk_id)
                    documents.append(chunk_text)
                    metadatas.append(meta)
            except Exception as e:
                logger.warning(f"处理文件失败 {md_file}: {e}")

        if not documents:
            logger.warning("未找到可索引的 prompt 文件")
            return 0

        # 分批写入（ChromaDB 单次 add 建议不超过 1000 条）
        batch_size = 500
        for i in range(0, len(documents), batch_size):
            end = min(i + batch_size, len(documents))
            self.collection.add(
                ids=ids[i:end],
                documents=documents[i:end],
                metadatas=metadatas[i:end],
            )
            logger.info(f"已索引 {end}/{len(documents)} 个文档片段")

        logger.info(f"Prompt 索引完成: {len(documents)} 个文档片段")
        return len(documents)

    def _chunk_file(self, file_path: Path) -> List[tuple]:
        """
        将 .md 文件按 ## 标题切分为多个片段

        Returns:
            [(chunk_id, chunk_text, metadata), ...]
        """
        rel_path = str(file_path.relative_to(self.PROMPT_ROOT)).replace("\\", "/")
        file_type = self._classify_file(rel_path)

        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # 剥离 YAML frontmatter
        if content.startswith("---"):
            second = content.find("---", 3)
            if second != -1:
                content = content[second + 3:].lstrip("\n")

        # 按 ## 标题切分
        sections = re.split(r'\n(?=## )', content)
        chunks = []

        # 用文件名前缀 + 序号保证唯一性
        safe_prefix = re.sub(r'[^a-zA-Z0-9_一-鿿]+', '_', rel_path.replace(".md", ""))[:80]

        for idx, section in enumerate(sections):
            section = section.strip()
            if len(section) < 50:
                continue

            title_match = re.match(r'^##?\s+(.+)', section)
            section_title = title_match.group(1).strip() if title_match else "概述"

            # 用序号保证唯一性，避免中文标题碰撞
            chunk_id = f"{safe_prefix}_{idx}"

            meta = {
                "source_file": rel_path,
                "file_type": file_type,
                "section_title": section_title,
            }

            if file_type == "agent":
                meta["agent_name"] = rel_path.rsplit("/", 1)[-1].replace(".md", "")
            elif file_type in ("genre_template", "genre_ref"):
                meta["genre"] = file_path.stem

            chunks.append((chunk_id, section, meta))

        return chunks

    @staticmethod
    def _classify_file(rel_path: str) -> str:
        """根据路径分类文件类型"""
        if rel_path.startswith("agents/"):
            return "agent"
        elif rel_path.startswith("references/"):
            return "reference"
        elif rel_path.startswith("genres/"):
            return "genre_ref"
        elif rel_path.startswith("templates/genres/"):
            return "genre_template"
        elif rel_path.startswith("templates/"):
            return "template"
        return "other"

    def query(self, query_text: str, top_k: int = 5, file_type: Optional[str] = None) -> List[Dict]:
        """
        语义检索最相关的 prompt 片段

        Args:
            query_text: 查询文本（如章节内容）
            top_k: 返回结果数
            file_type: 过滤文件类型（agent/reference/genre_ref 等）

        Returns:
            [{id, document, metadata, distance}, ...]
        """
        where_filter = None
        if file_type:
            where_filter = {"file_type": file_type}

        results = self.collection.query(
            query_texts=[query_text],
            n_results=top_k,
            where=where_filter,
        )

        output = []
        if results["ids"] and results["ids"][0]:
            for i in range(len(results["ids"][0])):
                output.append({
                    "id": results["ids"][0][i],
                    "document": results["documents"][0][i] if results["documents"] else "",
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else 0,
                })
        return output
