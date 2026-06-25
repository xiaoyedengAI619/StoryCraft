"""
RAG 检索引擎模块

负责文本切片(Chunking)、Embedding 调用与向量检索
支持混合检索：BM25 + 向量检索 + Rerank
"""

import os
from typing import List, Dict, Any, Optional
import chromadb
from chromadb.config import Settings
from sentence_transformers import SentenceTransformer
from loguru import logger

from app.config.schemas import RAGContext
from app.rag.hybrid_retriever import HybridRetriever, AdaptiveRetriever, RetrievalResult

# 离线模式：HuggingFace 被墙时避免超时
os.environ.setdefault("HF_HUB_OFFLINE", "1")


class RAGEngine:
    """
    RAG 检索引擎

    负责将小说设定和历史剧情存储到向量数据库，并根据查询检索相关内容
    """

    def __init__(
        self,
        chroma_path: str = "./data/chroma",
        embedding_model: str = "paraphrase-multilingual-MiniLM-L12-v2",
        openai_api_key: Optional[str] = None,
        openai_base_url: Optional[str] = None,
        enable_hybrid_search: bool = True,
        rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    ):
        """
        初始化 RAG 引擎

        Args:
            chroma_path: ChromaDB 数据存储路径
            embedding_model: Embedding 模型名称（本地 sentence-transformers 模型）
            openai_api_key: 已废弃，保留用于兼容性
            openai_base_url: 已废弃，保留用于兼容性
            enable_hybrid_search: 是否启用混合检索（BM25 + 向量 + Rerank）
            rerank_model: Rerank 模型名称
        """
        self.embedding_model = embedding_model
        self.enable_hybrid_search = enable_hybrid_search

        # 初始化 ChromaDB 客户端
        self.chroma_client = chromadb.PersistentClient(
            path=chroma_path,
            settings=Settings(anonymized_telemetry=False)
        )

        # 初始化本地 Embedding 模型
        logger.info(f"正在加载 Embedding 模型: {embedding_model}")

        try:
            # 先尝试离线加载（模型已缓存则无需联网）
            import os as _os
            _prev_offline = _os.environ.get('HF_HUB_OFFLINE')
            _os.environ['HF_HUB_OFFLINE'] = '1'
            try:
                self.model = SentenceTransformer(
                    embedding_model,
                    device="cpu",
                    local_files_only=True,
                )
            finally:
                if _prev_offline is None:
                    del _os.environ['HF_HUB_OFFLINE']
                else:
                    _os.environ['HF_HUB_OFFLINE'] = _prev_offline
            logger.info("✅ Embedding 模型加载成功")
        except Exception as e:
            logger.error(f"模型加载失败（请确保已下载模型）: {e}")
            raise RuntimeError(
                f"无法加载 Embedding 模型 {embedding_model}。"
                f"请在联网环境下先运行: python -c \"from sentence_transformers import SentenceTransformer; "
                f"SentenceTransformer('{embedding_model}')\""
            )

        # 初始化混合检索器
        if enable_hybrid_search:
            try:
                logger.info("正在初始化混合检索系统...")
                self.hybrid_retriever = HybridRetriever(
                    embedding_model=self.model,
                    rerank_model_name=rerank_model,
                    bm25_weight=0.3,
                    vector_weight=0.7,
                    use_rerank=True
                )
                self.adaptive_retriever = AdaptiveRetriever(self.hybrid_retriever)
                logger.info("✅ 混合检索系统初始化成功")
            except Exception as e:
                logger.warning(f"混合检索初始化失败，将使用纯向量检索: {e}")
                self.enable_hybrid_search = False
                self.hybrid_retriever = None
                self.adaptive_retriever = None
        else:
            self.hybrid_retriever = None
            self.adaptive_retriever = None

        logger.info(
            f"RAG 引擎初始化完成 (chroma_path={chroma_path}, "
            f"model={embedding_model}, hybrid_search={enable_hybrid_search})"
        )

    def _get_collection(self, collection_name: str):
        """获取或创建 ChromaDB 集合

        ChromaDB 限制集合名只能包含 [a-zA-Z0-9._-]，中文等字符会被替换。
        """
        import hashlib
        import re as _re
        safe_name = _re.sub(r'[^a-zA-Z0-9._-]', '_', collection_name)
        if safe_name != collection_name:
            short_hash = hashlib.md5(collection_name.encode()).hexdigest()[:8]
            safe_name = f"{safe_name[:55]}_{short_hash}"
        try:
            return self.chroma_client.get_or_create_collection(
                name=safe_name,
                metadata={"hnsw:space": "cosine"}
            )
        except Exception as e:
            logger.error(f"获取集合失败: {e}")
            raise

    async def _get_embedding(self, text: str) -> List[float]:
        """
        调用 Embedding 模型获取文本向量

        Args:
            text: 输入文本

        Returns:
            向量列表
        """
        try:
            # 使用本地模型生成 embedding
            embedding = self.model.encode(text, convert_to_numpy=True)
            return embedding.tolist()

        except Exception as e:
            logger.error(f"获取 Embedding 失败: {e}")
            raise

    async def add_lore(
        self,
        novel_id: str,
        lore_id: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        添加世界观/角色设定到向量数据库

        Args:
            novel_id: 小说 ID
            lore_id: 设定 ID
            content: 设定内容
            metadata: 额外的元数据
        """
        try:
            collection = self._get_collection(f"lore_{novel_id}")
            embedding = await self._get_embedding(content)

            collection.add(
                ids=[lore_id],
                embeddings=[embedding],
                documents=[content],
                metadatas=[metadata or {}]
            )

            logger.info(f"添加 Lore 成功 (novel_id={novel_id}, lore_id={lore_id})")

        except Exception as e:
            logger.error(f"添加 Lore 失败: {e}")
            raise

    async def add_history(
        self,
        novel_id: str,
        chapter_id: str,
        paragraph_id: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        添加历史剧情片段到向量数据库

        Args:
            novel_id: 小说 ID
            chapter_id: 章节 ID
            paragraph_id: 段落 ID
            content: 剧情内容
            metadata: 额外的元数据
        """
        try:
            collection = self._get_collection(f"history_{novel_id}")
            embedding = await self._get_embedding(content)

            doc_id = f"{chapter_id}_{paragraph_id}"
            meta = metadata or {}
            meta.update({"chapter_id": chapter_id})

            collection.add(
                ids=[doc_id],
                embeddings=[embedding],
                documents=[content],
                metadatas=[meta]
            )

            logger.info(
                f"添加历史剧情成功 (novel_id={novel_id}, "
                f"chapter_id={chapter_id}, paragraph_id={paragraph_id})"
            )

        except Exception as e:
            logger.error(f"添加历史剧情失败: {e}")
            raise

    async def add_document(
        self,
        collection_name: str,
        document_id: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        通用文档写入接口（兼容 DataAgent 调用）。
        """
        try:
            collection = self._get_collection(collection_name)
            embedding = await self._get_embedding(content)
            payload_metadata = metadata or {}
            write_kwargs = {
                "ids": [document_id],
                "embeddings": [embedding],
                "documents": [content],
            }
            # ChromaDB does not accept empty metadata dicts.
            if payload_metadata:
                write_kwargs["metadatas"] = [payload_metadata]

            # Use upsert when available to keep this operation idempotent.
            if hasattr(collection, "upsert"):
                collection.upsert(**write_kwargs)
            else:
                collection.add(**write_kwargs)

            logger.info(
                f"添加文档成功 (collection={collection_name}, document_id={document_id})"
            )

        except Exception as e:
            logger.error(f"添加文档失败: {e}")
            raise

    def delete_documents(self, collection_name: str, document_ids: List[str]) -> int:
        """批量删除文档（同步，ChromaDB 原生不支持异步）"""
        try:
            collection = self._get_collection(collection_name)
            existing = collection.get(ids=document_ids)
            existing_ids = existing.get("ids", []) if existing else []
            if existing_ids:
                collection.delete(ids=existing_ids)
                logger.info(f"删除文档成功 (collection={collection_name}, count={len(existing_ids)})")
                return len(existing_ids)
            return 0
        except Exception as e:
            logger.warning(f"删除文档失败 (collection={collection_name}): {e}")
            return 0

    def delete_by_chapter(self, project_id: str, chapter_number: int) -> int:
        """删除某章节的所有 RAG 切片"""
        total = 0
        collection_name = f"project_{project_id}"
        try:
            collection = self._get_collection(collection_name)
            # 获取所有文档
            all_docs = collection.get()
            if not all_docs or not all_docs.get("ids"):
                return 0
            # 筛选属于该章节的文档 ID
            ids_to_delete = []
            for i, doc_id in enumerate(all_docs["ids"]):
                if str(chapter_number) in doc_id:
                    ids_to_delete.append(doc_id)
                elif all_docs.get("metadatas") and i < len(all_docs["metadatas"]):
                    meta = all_docs["metadatas"][i] or {}
                    if meta.get("chapter") == chapter_number:
                        ids_to_delete.append(doc_id)
            if ids_to_delete:
                collection.delete(ids=ids_to_delete)
                total += len(ids_to_delete)
            logger.info(f"已清理第 {chapter_number} 章的 {total} 个 RAG 切片")
        except Exception as e:
            logger.warning(f"按章节删除 RAG 失败: {e}")
        return total

    async def retrieve_knowledge(
        self,
        query: str,
        novel_id: str,
        top_k: int = 3
    ) -> RAGContext:
        """
        检索相关的世界观设定和历史剧情

        Args:
            query: 查询文本（通常是用户指令 + 当前上下文）
            novel_id: 小说 ID
            top_k: 返回的最相关结果数量

        Returns:
            RAGContext 对象，包含检索到的 Lore 和历史剧情
        """
        try:
            # 获取查询向量
            query_embedding = await self._get_embedding(query)

            # 检索 Lore
            lore_chunks = []
            try:
                lore_collection = self._get_collection(f"lore_{novel_id}")
                lore_results = lore_collection.query(
                    query_embeddings=[query_embedding],
                    n_results=top_k
                )

                if lore_results["documents"] and lore_results["documents"][0]:
                    for i, doc in enumerate(lore_results["documents"][0]):
                        lore_chunks.append({
                            "content": doc,
                            "metadata": lore_results["metadatas"][0][i] if lore_results["metadatas"] else {},
                            "distance": lore_results["distances"][0][i] if lore_results.get("distances") else None
                        })

            except Exception as e:
                logger.warning(f"检索 Lore 失败: {e}")

            # 检索历史剧情
            history_chunks = []
            try:
                history_collection = self._get_collection(f"history_{novel_id}")
                history_results = history_collection.query(
                    query_embeddings=[query_embedding],
                    n_results=top_k
                )

                if history_results["documents"] and history_results["documents"][0]:
                    for i, doc in enumerate(history_results["documents"][0]):
                        history_chunks.append({
                            "content": doc,
                            "metadata": history_results["metadatas"][0][i] if history_results["metadatas"] else {},
                            "distance": history_results["distances"][0][i] if history_results.get("distances") else None
                        })

            except Exception as e:
                logger.warning(f"检索历史剧情失败: {e}")

            logger.info(
                f"RAG 检索完成 (novel_id={novel_id}, "
                f"lore_count={len(lore_chunks)}, history_count={len(history_chunks)})"
            )

            return RAGContext(
                lore_chunks=lore_chunks,
                history_chunks=history_chunks
            )

        except Exception as e:
            logger.error(f"RAG 检索失败: {e}")
            # 返回空上下文，不阻断流程
            return RAGContext(lore_chunks=[], history_chunks=[])

    async def retrieve_characters(
        self,
        project_id: str,
        query: str,
        top_k: int = 3
    ) -> List[Dict[str, Any]]:
        """
        检索相关人物

        Args:
            project_id: 项目 ID
            query: 查询文本
            top_k: 返回结果数量

        Returns:
            人物列表
        """
        try:
            collection_name = f"project_{project_id}_characters"
            collection = self._get_collection(collection_name)

            query_embedding = await self._get_embedding(query)

            results = collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k
            )

            characters = []
            if results["documents"] and results["documents"][0]:
                for i, doc in enumerate(results["documents"][0]):
                    characters.append({
                        "content": doc,
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "distance": results["distances"][0][i] if results.get("distances") else None
                    })

            logger.info(f"检索到 {len(characters)} 个相关人物")
            return characters

        except Exception as e:
            logger.error(f"检索人物失败: {e}")
            return []

    async def retrieve_project_context(
        self,
        project_id: str,
        query: str,
        include_characters: bool = True,
        include_outline: bool = True,
        include_chapters: bool = True,
        top_k: int = 5
    ) -> Dict[str, Any]:
        """
        检索项目相关上下文（综合检索）

        Args:
            project_id: 项目 ID
            query: 查询文本
            include_characters: 是否包含人物
            include_outline: 是否包含大纲
            include_chapters: 是否包含章节
            top_k: 每类返回结果数量

        Returns:
            综合上下文
        """
        context = {
            "characters": [],
            "outline": [],
            "chapters": [],
            "settings": []
        }

        try:
            query_embedding = await self._get_embedding(query)

            # 检索人物
            if include_characters:
                try:
                    char_collection = self._get_collection(
                        f"project_{project_id}_characters"
                    )
                    char_results = char_collection.query(
                        query_embeddings=[query_embedding],
                        n_results=top_k
                    )
                    if char_results["documents"] and char_results["documents"][0]:
                        for i, doc in enumerate(char_results["documents"][0]):
                            context["characters"].append({
                                "content": doc,
                                "metadata": char_results["metadatas"][0][i]
                            })
                except Exception as e:
                    logger.warning(f"检索人物失败: {e}")

            # 检索大纲
            if include_outline:
                try:
                    outline_collection = self._get_collection(
                        f"project_{project_id}_outline"
                    )
                    outline_results = outline_collection.query(
                        query_embeddings=[query_embedding],
                        n_results=top_k
                    )
                    if outline_results["documents"] and outline_results["documents"][0]:
                        for i, doc in enumerate(outline_results["documents"][0]):
                            context["outline"].append({
                                "content": doc,
                                "metadata": outline_results["metadatas"][0][i]
                            })
                except Exception as e:
                    logger.warning(f"检索大纲失败: {e}")

            # 检索章节
            if include_chapters:
                try:
                    chapter_collection = self._get_collection(
                        f"project_{project_id}_chapters"
                    )
                    chapter_results = chapter_collection.query(
                        query_embeddings=[query_embedding],
                        n_results=top_k
                    )
                    if chapter_results["documents"] and chapter_results["documents"][0]:
                        for i, doc in enumerate(chapter_results["documents"][0]):
                            context["chapters"].append({
                                "content": doc,
                                "metadata": chapter_results["metadatas"][0][i]
                            })
                except Exception as e:
                    logger.warning(f"检索章节失败: {e}")

            # 检索项目设定
            try:
                settings_collection = self._get_collection(
                    f"project_{project_id}_settings"
                )
                settings_results = settings_collection.query(
                    query_embeddings=[query_embedding],
                    n_results=1
                )
                if settings_results["documents"] and settings_results["documents"][0]:
                    context["settings"].append({
                        "content": settings_results["documents"][0][0],
                        "metadata": settings_results["metadatas"][0][0]
                    })
            except Exception as e:
                logger.warning(f"检索项目设定失败: {e}")

            logger.info(
                f"综合检索完成 (characters={len(context['characters'])}, "
                f"outline={len(context['outline'])}, chapters={len(context['chapters'])})"
            )

            return context

        except Exception as e:
            logger.error(f"综合检索失败: {e}")
            return context

    async def hybrid_retrieve_project_context(
        self,
        project_id: str,
        query: str,
        top_k: int = 5
    ) -> Dict[str, List[RetrievalResult]]:
        """
        混合检索项目上下文（BM25 + 向量 + Rerank）

        Args:
            project_id: 项目 ID
            query: 查询文本
            top_k: 返回结果数量

        Returns:
            混合检索结果
        """
        if not self.enable_hybrid_search or not self.adaptive_retriever:
            logger.warning("混合检索未启用，降级到纯向量检索")
            return await self._fallback_vector_search(project_id, query, top_k)

        try:
            # 获取 collection
            char_collection = self._get_collection(f"project_{project_id}_characters")

            # 构建 BM25 索引（从 ChromaDB 获取所有文档）
            all_docs = char_collection.get()
            if all_docs and all_docs["documents"]:
                self.hybrid_retriever.build_bm25_index(
                    documents=all_docs["documents"],
                    metadata=all_docs["metadatas"] or [{}] * len(all_docs["documents"])
                )

            # 执行自适应混合检索
            results = self.adaptive_retriever.search(
                query=query,
                collection=char_collection,
                top_k=top_k
            )

            return {"characters": results}

        except Exception as e:
            logger.error(f"混合检索失败: {e}")
            return await self._fallback_vector_search(project_id, query, top_k)

    async def _fallback_vector_search(
        self,
        project_id: str,
        query: str,
        top_k: int
    ) -> Dict[str, List[RetrievalResult]]:
        """纯向量检索（降级方案）"""
        try:
            collection = self._get_collection(f"project_{project_id}_characters")
            query_embedding = await self._get_embedding(query)

            results = collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k
            )

            retrieval_results = []
            if results and results["documents"]:
                for i, doc in enumerate(results["documents"][0]):
                    retrieval_results.append(RetrievalResult(
                        doc_id=results["ids"][0][i],
                        content=doc,
                        score=1.0 - results["distances"][0][i],
                        metadata=results["metadatas"][0][i] if results["metadatas"] else {},
                        source="vector_fallback"
                    ))

            return {"characters": retrieval_results}

        except Exception as e:
            logger.error(f"降级检索也失败: {e}")
            return {"characters": []}

    def delete_novel_data(self, novel_id: str) -> None:
        """
        删除指定小说的所有向量数据

        Args:
            novel_id: 小说 ID
        """
        try:
            self.chroma_client.delete_collection(f"lore_{novel_id}")
            self.chroma_client.delete_collection(f"history_{novel_id}")
            logger.info(f"删除小说数据成功 (novel_id={novel_id})")

        except Exception as e:
            logger.error(f"删除小说数据失败: {e}")
