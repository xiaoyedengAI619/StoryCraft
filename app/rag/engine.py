"""
RAG 检索引擎模块

负责文本切片(Chunking)、Embedding 调用与向量检索
支持混合检索：BM25 + 向量检索 + Rerank
"""

import os
import json
from typing import List, Dict, Any, Optional
import chromadb
from chromadb.config import Settings
from loguru import logger

from app.config.schemas import RAGContext
from app.rag.hybrid_retriever import HybridRetriever, AdaptiveRetriever, RetrievalResult
from app.rag.embeddings import embed_texts, get_embedding_model, DEFAULT_EMBEDDING_MODEL

# 注意：这里**不要**再用 os.environ.setdefault("HF_HUB_OFFLINE", "1")。
# 那会让整个进程永久处于离线态，导致全新 clone 的用户无法下载模型而直接启动失败。
# 现在由 app/rag/embeddings.py 在每个阶段内部临时切换离线标志：
# 先试本地缓存，缺失且允许下载时再联网。需要强制离线的用户可显式设 HF_HUB_OFFLINE=1。


class RAGEngine:
    """
    RAG 检索引擎

    负责将小说设定和历史剧情存储到向量数据库，并根据查询检索相关内容
    """

    def __init__(
        self,
        chroma_path: str = "./data/chroma",
        embedding_model: str = DEFAULT_EMBEDDING_MODEL,
        openai_api_key: Optional[str] = None,
        openai_base_url: Optional[str] = None,
        enable_hybrid_search: bool = True,
        rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        db_manager=None,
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
            db_manager: 总纲真源数据库；应用启动时注入，兼容独立向量检索用法
        """
        self.embedding_model = embedding_model
        self.db = db_manager
        self.enable_hybrid_search = enable_hybrid_search

        # 初始化 ChromaDB 客户端
        self.chroma_client = chromadb.PersistentClient(
            path=chroma_path,
            settings=Settings(anonymized_telemetry=False)
        )

        # 初始化本地 Embedding 模型
        # 通过 app/rag/embeddings.py 的进程内单例获取：其他模块（MemoryManager 等）
        # 也用同一个实例，避免各加载一份约 470MB 的模型。
        logger.info(f"正在加载 Embedding 模型: {embedding_model}")

        try:
            self.model = get_embedding_model(embedding_model)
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
        获取文本向量（归一化）。

        复用 app/rag/embeddings.py 的进程内共享模型，避免每个组件各加载一份
        （模型约 470MB）。归一化由共享 provider 统一保证——SentenceTransformer
        默认不归一化，未归一化向量模长可达 2.7~4.1，会让所有假设
        `1 - distance` 即相似度的代码失准。
        """
        try:
            return embed_texts([text])[0]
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

    def remap_chapters(self, project_id: str, moves: dict[int, tuple[str, int]]) -> None:
        """先读取全部受影响切片，再按稳定 ID 更新，互换时不重复搬移。"""
        if not moves:
            return
        collection = self._get_collection(f"project_{project_id}_content")
        rows = collection.get(where={"chapter": {"$in": list(moves)}},
                              include=["documents", "metadatas", "embeddings"])
        ids, docs, metas, vectors = [], [], [], []
        destinations = dict(moves.values())
        for i, doc_id in enumerate(rows["ids"]):
            meta = rows["metadatas"][i]
            old = meta["chapter"]
            chapter_id, new = moves[old]
            if meta.get("type") not in ("summary", "content_chunk"):
                continue
            # 上次更新成功但回执丢失时，该切片可能已经到达目标号。
            if destinations.get(meta.get("chapter_id")) == old:
                continue
            if meta.get("chapter_id", chapter_id) != chapter_id:
                raise ValueError(f"第{old}章索引身份不一致，请重建索引")
            doc = rows["documents"][i]
            if meta["type"] == "summary" and doc.startswith(f"第{old}章核心："):
                doc = f"第{new}章核心：" + doc.removeprefix(f"第{old}章核心：")
            ids.append(doc_id)
            docs.append(doc)
            vectors.append(rows["embeddings"][i].tolist())
            metas.append({**meta, "chapter": new, "chapter_id": chapter_id})
        if ids:
            collection.update(ids=ids, documents=docs, metadatas=metas, embeddings=vectors)

    def delete_by_chapter(self, project_id: str, chapter_number: int) -> int:
        """按章节元数据精确清理正文集合，不用编号子串匹配相邻章节。"""
        collection_name = f"project_{project_id}_content"
        try:
            collection = self._get_collection(collection_name)
            documents = collection.get(where={"chapter": chapter_number}, include=[])
            ids_to_delete = documents.get("ids", [])
            if ids_to_delete:
                collection.delete(ids=ids_to_delete)
            logger.info(f"已清理第 {chapter_number} 章的 {len(ids_to_delete)} 个 RAG 切片")
            return len(ids_to_delete)
        except Exception as e:
            logger.error(f"按章节删除 RAG 失败: {e}")
            raise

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

            # 只查**已存在**的集合：`_get_collection` 用的是 get_or_create，
            # 读一次就会凭空建一个空集合——这也是 chroma 里堆了 150 个空集合的原因。
            existing = self._existing_collection_names()
            lore_candidates = [f"lore_{novel_id}", f"project_{novel_id}_config",
                               f"project_{novel_id}_settings"]
            history_candidates = [f"project_{novel_id}_content", f"history_{novel_id}"]

            def collect(candidates: list[str]) -> list[dict]:
                chunks: list[dict] = []
                for name in candidates:
                    if existing is not None and name not in existing:
                        continue  # 不存在就跳过，不创建空集合
                    try:
                        collection = self._get_collection(name)
                        results = collection.query(query_embeddings=[query_embedding], n_results=top_k)
                        docs = (results.get("documents") or [[]])[0]
                        if not docs:
                            continue  # 空集合不能当成"查到了空结果"
                        metadatas = (results.get("metadatas") or [[]])[0]
                        distances = (results.get("distances") or [[]])[0]
                        for i, doc in enumerate(docs):
                            chunks.append({
                                "content": doc,
                                "metadata": metadatas[i] if i < len(metadatas) else {},
                                "distance": distances[i] if i < len(distances) else None,
                                "collection": name,
                            })
                    except Exception as e:
                        logger.warning(f"检索集合 {name} 失败: {e}")
                return chunks

            lore_chunks = collect(lore_candidates)
            history_chunks = collect(history_candidates)

            # 跨集合去重：同一段正文可能既在正文集合又在兼容集合里
            seen: set[str] = set()
            for chunks in (lore_chunks, history_chunks):
                deduped = []
                for chunk in chunks:
                    key = str(chunk.get("content", ""))[:200]
                    if key and key not in seen:
                        seen.add(key)
                        deduped.append(chunk)
                chunks[:] = deduped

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

    def _existing_collection_names(self) -> set[str] | None:
        """当前 Chroma 里真实存在的集合名；拿不到时返回 None（调用方退化为直接查）。"""
        try:
            collections = self.chroma_client.list_collections()
            names = set()
            for item in collections:
                name = getattr(item, "name", None)
                if name is None and isinstance(item, dict):
                    name = item.get("name")
                if name:
                    names.add(str(name))
            return names
        except Exception as e:
            logger.warning(f"列出 Chroma 集合失败（退化为直接查询）: {e}")
            return None

    async def sync_outline_index(self, project_id: str) -> bool:
        """从 SQLite 重建当前总纲索引，可重复调用，用于保存同步和历史回填。"""
        if getattr(self, "db", None) is None:
            raise RuntimeError("总纲索引同步需要注入数据库")
        from app.db.models import Outline
        with self.db.get_session() as session:
            row = session.query(Outline).filter_by(project_id=project_id).order_by(
                Outline.created_at.desc()
            ).first()
            if row is None:
                return False
            outline_id = row.outline_id
            document = json.dumps({
                "title": row.title, "theme": row.theme,
                "core_conflict": row.core_conflict,
                "content": row.content, "sections": row.sections,
            }, ensure_ascii=False)
        embedding = await self._get_embedding(document)
        self._get_collection(f"project_{project_id}_content").upsert(
            ids=[outline_id], documents=[document], embeddings=[embedding],
            metadatas=[{"type": "outline", "project_id": project_id}],
        )
        return True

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
        if top_k <= 0:
            return []
        if getattr(self, "db", None) is not None:
            from app.db.models import Entity
            from sqlalchemy.orm import selectinload

            with self.db.get_session() as session:
                rows = session.query(Entity).options(selectinload(Entity.aliases)).filter_by(
                    project_id=project_id, entity_type="character"
                ).order_by(Entity.entity_id).all()
                characters = [{
                    "content": json.dumps({
                        "name": row.name, "description": row.description,
                        "attributes": row.attributes, "status": row.status,
                        "aliases": [alias.alias for alias in row.aliases],
                    }, ensure_ascii=False),
                    "metadata": {"entity_id": row.entity_id, "name": row.name,
                                 "project_id": project_id, "type": "character", "source": "sqlite"},
                    "distance": None,
                } for row in rows]
                names = [[row.name, *[alias.alias for alias in row.aliases]] for row in rows]
            if not characters:
                return []
            query_text = query.strip().casefold()
            # 明确点名优先，避免语义相似角色挤掉用户指定的人。
            mentioned = [
                bool(query_text) and any(
                    name and (name.casefold() in query_text or query_text in name.casefold())
                    for name in variants
                ) for variants in names
            ]
            scores = [0.0] * len(characters)
            if query_text:
                try:
                    from sklearn.metrics.pairwise import cosine_similarity
                    vectors = embed_texts([query, *[item["content"] for item in characters]])
                    scores = cosine_similarity([vectors[0]], vectors[1:])[0].tolist()
                    for item, score in zip(characters, scores):
                        item["distance"] = 1.0 - score
                except Exception as e:
                    logger.warning(f"角色语义排序失败，保留 SQLite 角色与姓名匹配结果: {e}")
            order = sorted(range(len(characters)), key=lambda i: (mentioned[i], scores[i]), reverse=True)
            return [characters[i] for i in order[:top_k]]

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

        # 总纲是确定性约束，优先读取 SQLite 真源，不依赖历史索引是否存在或过期。
        authoritative_outline = include_outline and getattr(self, "db", None) is not None
        if authoritative_outline:
            from app.db.models import Outline
            with self.db.get_session() as session:
                row = session.query(Outline).filter_by(project_id=project_id).order_by(
                    Outline.created_at.desc()
                ).first()
                if row:
                    document = json.dumps({
                        "title": row.title, "theme": row.theme,
                        "core_conflict": row.core_conflict,
                        "content": row.content, "sections": row.sections,
                    }, ensure_ascii=False)
                    context["outline"].append({
                        "content": document,
                        "metadata": {"type": "outline", "project_id": project_id,
                                     "outline_id": row.outline_id, "source": "sqlite"},
                    })

        authoritative_characters = include_characters and getattr(self, "db", None) is not None
        if authoritative_characters:
            context["characters"] = await self.retrieve_characters(project_id, query, top_k)

        try:
            query_embedding = await self._get_embedding(query)

            # 独立向量模式兼容旧调用；应用模式已从实体表读取最新角色。
            if include_characters and not authoritative_characters:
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

            # 大纲和章节都写入 project_{id}_content，以 metadata.type 区分。
            # 旧集合可能存在但没有数据；SQLite 已提供总纲时无需查询大纲向量。
            content_collection = None
            if (include_outline and not authoritative_outline) or include_chapters:
                content_collection = self._get_collection(f"project_{project_id}_content")

            # 检索大纲
            if include_outline and not authoritative_outline and content_collection is not None:
                try:
                    outline_results = content_collection.query(
                        query_embeddings=[query_embedding],
                        n_results=top_k,
                        where={"type": "outline"},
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
            if include_chapters and content_collection is not None:
                try:
                    chapter_results = content_collection.query(
                        query_embeddings=[query_embedding],
                        n_results=top_k,
                        where={"type": {"$in": ["summary", "content_chunk"]}},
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
                settings_collection = self._get_collection(f"project_{project_id}_config")
                settings_results = settings_collection.query(
                    query_embeddings=[query_embedding],
                    n_results=1,
                    where={"type": "config"},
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
