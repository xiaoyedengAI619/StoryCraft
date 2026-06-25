"""
参考资料检索器 (Collection C)

两阶段检索：
1. 标签过滤（project_id / scope / domain / era）
2. 语义搜索（query → embedding → top_k）
"""

from typing import List, Dict, Any, Optional
from loguru import logger

COLLECTION_NAME = "user_references"


class ReferenceRetriever:
    """参考资料语义检索引擎"""

    def __init__(self, rag_engine=None, indexer=None):
        """
        Args:
            rag_engine: RAGEngine 实例（复用 Embedding 模型）
            indexer: ReferenceIndexer 实例（复用 ChromaDB 客户端）
        """
        self.rag_engine = rag_engine
        self._indexer = indexer
        if rag_engine:
            self.model = rag_engine.model
            self.chroma_client = rag_engine.chroma_client
        elif indexer:
            self.model = indexer.model
            self.chroma_client = indexer.chroma_client
        else:
            self.model = None
            self.chroma_client = None
        logger.info("[ReferenceRetriever] 初始化完成")

    @property
    def collection(self):
        if self.chroma_client:
            return self.chroma_client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )
        return None

    async def search(
        self,
        query: str,
        project_id: str = "",
        domain: str = "",
        era: str = "",
        top_k: int = 5,
        scope: str = "",
    ) -> List[Dict[str, Any]]:
        """两阶段检索参考资料。

        Args:
            query: 搜索查询，如 "明朝火器发展"
            project_id: 项目ID（搜索本项目资料 + 公共资料）
            domain: 限定领域（历史/科技/文化/军事/医学/其他），留空不限
            era: 限定时代（先秦/汉/唐/宋/明/清/近现代/当代/架空），留空不限
            top_k: 返回数量
            scope: 作用域限定（project/global），留空则两者都搜

        Returns:
            [{content, source_file, file_id, domain, era, scope, score}]
        """
        if not self.collection or not self.model:
            logger.warning("[ReferenceRetriever] 未初始化，返回空结果")
            return []

        try:
            # Stage 1: 构建 ChromaDB 过滤条件
            where = self._build_filter(project_id, domain, era, scope)

            # 获取候选集（用空查询获取所有匹配 metadata 的文档）
            if where:
                candidates = self.collection.get(where=where)
            else:
                candidates = self.collection.get()

            if not candidates or not candidates.get("ids"):
                logger.debug(f"[ReferenceRetriever] 无匹配候选: domain={domain}, era={era}")
                return []

            # Stage 2: 语义搜索
            query_embedding = self.model.encode(query, convert_to_numpy=True).tolist()

            results = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=min(top_k, len(candidates["ids"])),
                where=where,
                include=["documents", "metadatas", "distances"],
            )

            return self._format_results(results)

        except Exception as e:
            logger.error(f"[ReferenceRetriever] 检索失败: {e}")
            return []

    def _build_filter(
        self,
        project_id: str = "",
        domain: str = "",
        era: str = "",
        scope: str = "",
    ) -> Optional[Dict[str, Any]]:
        """构建 ChromaDB metadata 过滤条件。

        隔离规则：
        - scope="project" 时必须有 project_id 匹配
        - scope="global" 时无需 project_id
        - 默认：同时搜索 project_id 匹配项 + global 项
        """
        conditions = []

        if domain:
            conditions.append({"domain": domain})
        if era:
            conditions.append({"era": era})

        if scope == "project" and project_id:
            conditions.append({"project_id": project_id})
        elif scope == "global":
            conditions.append({"scope": "global"})
        elif project_id:
            # 默认：本项目 + 公共库
            # ChromaDB 不支持 OR 条件，用两轮查询合并
            return None  # 返回 None 表示需要手动双轮查询
        elif scope:
            conditions.append({"scope": scope})

        if not conditions:
            return None

        # 合并多个条件为 AND
        if len(conditions) == 1:
            return conditions[0]
        result = conditions[0]
        for c in conditions[1:]:
            result.update(c)
        return result

    async def search_with_isolation(
        self,
        query: str,
        project_id: str,
        domain: str = "",
        era: str = "",
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        """带项目隔离的搜索——同时搜本项目资料 + 公共资料。

        这是主要对外接口，替代 search() 使用。
        """
        if not self.collection or not self.model:
            return []

        all_results = []

        try:
            query_embedding = self.model.encode(query, convert_to_numpy=True).tolist()

            # 构建过滤条件
            project_filter = {}
            if domain:
                project_filter["domain"] = domain
            if era:
                project_filter["era"] = era

            # 1. 搜索 project scope（需要 project_id 匹配）
            proj_filter = {**project_filter, "scope": "project", "project_id": project_id}
            try:
                proj_results = self.collection.query(
                    query_embeddings=[query_embedding],
                    n_results=top_k,
                    where=proj_filter,
                    include=["documents", "metadatas", "distances"],
                )
                all_results.extend(self._format_results(proj_results))
            except Exception:
                pass  # 可能没有匹配的项目资料

            # 2. 搜索 global scope
            global_filter = {**project_filter, "scope": "global"}
            try:
                global_results = self.collection.query(
                    query_embeddings=[query_embedding],
                    n_results=top_k,
                    where=global_filter,
                    include=["documents", "metadatas", "distances"],
                )
                all_results.extend(self._format_results(global_results))
            except Exception:
                pass

            # 按距离排序并截断
            all_results.sort(key=lambda r: r.get("score", 999))
            return all_results[:top_k]

        except Exception as e:
            logger.error(f"[ReferenceRetriever] 隔离检索失败: {e}")
            return []

    def _format_results(self, results: Dict) -> List[Dict[str, Any]]:
        """格式化 ChromaDB 查询结果为标准结构。"""
        formatted = []
        ids = results.get("ids", [[]])[0]
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        dists = results.get("distances", [[]])[0]

        for i, chunk_id in enumerate(ids):
            meta = metas[i] if i < len(metas) else {}
            formatted.append({
                "chunk_id": chunk_id,
                "content": docs[i] if i < len(docs) else "",
                "source_file": meta.get("source_file", ""),
                "file_id": meta.get("file_id", ""),
                "domain": meta.get("domain", ""),
                "era": meta.get("era", ""),
                "scope": meta.get("scope", "project"),
                "project_id": meta.get("project_id", ""),
                "tags": meta.get("tags", "").split(",") if meta.get("tags") else [],
                "score": round(dists[i], 4) if i < len(dists) else 0,
            })
        return formatted


def get_reference_retriever(rag_engine=None, indexer=None):
    """工厂函数：获取 ReferenceRetriever 实例。"""
    return ReferenceRetriever(rag_engine=rag_engine, indexer=indexer)
