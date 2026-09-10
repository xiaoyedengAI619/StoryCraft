"""
混合检索引擎：BM25 + 向量检索 + Rerank
"""

from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
import numpy as np
from loguru import logger
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer, CrossEncoder
import jieba

from app.rag.embeddings import get_model_cache_dir, get_embedding_model


@dataclass
class RetrievalResult:
    """检索结果"""
    doc_id: str
    content: str
    score: float
    metadata: Dict[str, Any]
    source: str  # "bm25", "vector", "hybrid"


class HybridRetriever:
    """
    混合检索器

    检索流程：
    1. BM25 关键词检索 → Top-K1 候选
    2. 向量语义检索 → Top-K2 候选
    3. 合并去重 → 候选集
    4. Rerank 重排 → Top-N 最终结果
    """

    def __init__(
        self,
        embedding_model: SentenceTransformer,
        rerank_model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        bm25_weight: float = 0.3,
        vector_weight: float = 0.7,
        use_rerank: bool = True
    ):
        """
        初始化混合检索器

        Args:
            embedding_model: 向量化模型
            rerank_model_name: Rerank 模型名称（使用 CrossEncoder）
            bm25_weight: BM25 权重
            vector_weight: 向量检索权重
            use_rerank: 是否使用 Rerank
        """
        self.embedding_model = embedding_model
        self.bm25_weight = bm25_weight
        self.vector_weight = vector_weight
        self.use_rerank = use_rerank

        # BM25 索引（文档级别）
        self.bm25_index: Optional[BM25Okapi] = None
        self.bm25_corpus: List[str] = []
        self.bm25_metadata: List[Dict[str, Any]] = []

        # 初始化 Rerank 模型（使用 CrossEncoder）
        model_cache = get_model_cache_dir()
        if use_rerank:
            try:
                logger.info(f"正在加载 Rerank 模型: {rerank_model_name}")
                # 先尝试从本地缓存加载（离线，快）
                try:
                    self.reranker = CrossEncoder(
                        rerank_model_name,
                        max_length=512,
                        cache_folder=model_cache,
                        local_files_only=True
                    )
                    logger.info(f"✅ 从本地缓存加载 Rerank 模型成功 ({model_cache})")
                except Exception:
                    # 本地没有，尝试从网络下载（全新 clone 的用户走这条）
                    logger.info(f"本地缓存无 Rerank 模型，尝试下载到 {model_cache} ...")
                    self.reranker = CrossEncoder(
                        rerank_model_name,
                        max_length=512,
                        cache_folder=model_cache
                    )
                    logger.info("✅ Rerank 模型下载并加载成功")
            except Exception as e:
                logger.warning(f"Rerank 模型加载失败，将禁用重排功能: {e}")
                self.use_rerank = False
                self.reranker = None
        else:
            self.reranker = None

    def build_bm25_index(
        self,
        documents: List[str],
        metadata: List[Dict[str, Any]]
    ):
        """
        构建 BM25 索引

        Args:
            documents: 文档列表
            metadata: 元数据列表
        """
        try:
            logger.info(f"正在构建 BM25 索引，文档数量: {len(documents)}")

            # 保存原始文档和元数据
            self.bm25_corpus = documents
            self.bm25_metadata = metadata

            # 分词
            tokenized_corpus = [
                list(jieba.cut_for_search(doc))
                for doc in documents
            ]

            # 构建 BM25 索引
            self.bm25_index = BM25Okapi(tokenized_corpus)

            logger.info("✅ BM25 索引构建完成")

        except Exception as e:
            logger.error(f"BM25 索引构建失败: {e}")
            raise

    def bm25_search(
        self,
        query: str,
        top_k: int = 20
    ) -> List[RetrievalResult]:
        """
        BM25 关键词检索

        Args:
            query: 查询文本
            top_k: 返回结果数量

        Returns:
            检索结果列表
        """
        if self.bm25_index is None:
            logger.warning("BM25 索引未构建，跳过关键词检索")
            return []

        try:
            # 查询分词
            tokenized_query = list(jieba.cut_for_search(query))

            # BM25 打分
            scores = self.bm25_index.get_scores(tokenized_query)

            # 获取 Top-K
            top_indices = np.argsort(scores)[::-1][:top_k]

            results = []
            for idx in top_indices:
                if scores[idx] > 0:  # 过滤零分结果
                    results.append(RetrievalResult(
                        doc_id=self.bm25_metadata[idx].get("id", str(idx)),
                        content=self.bm25_corpus[idx],
                        score=float(scores[idx]),
                        metadata=self.bm25_metadata[idx],
                        source="bm25"
                    ))

            logger.debug(f"BM25 检索到 {len(results)} 个结果")
            return results

        except Exception as e:
            logger.error(f"BM25 检索失败: {e}")
            return []

    def vector_search(
        self,
        query: str,
        collection,
        top_k: int = 20
    ) -> List[RetrievalResult]:
        """
        向量语义检索

        Args:
            query: 查询文本
            collection: ChromaDB collection
            top_k: 返回结果数量

        Returns:
            检索结果列表
        """
        try:
            # 查询向量化
            query_embedding = self.embedding_model.encode(
                query,
                normalize_embeddings=True
            ).tolist()

            # 向量检索
            results = collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k
            )

            # 转换为统一格式
            retrieval_results = []
            if results and results["documents"]:
                for i, doc in enumerate(results["documents"][0]):
                    retrieval_results.append(RetrievalResult(
                        doc_id=results["ids"][0][i],
                        content=doc,
                        score=1.0 - results["distances"][0][i],  # 距离转相似度
                        metadata=results["metadatas"][0][i] if results["metadatas"] else {},
                        source="vector"
                    ))

            logger.debug(f"向量检索到 {len(retrieval_results)} 个结果")
            return retrieval_results

        except Exception as e:
            logger.error(f"向量检索失败: {e}")
            return []

    def merge_results(
        self,
        bm25_results: List[RetrievalResult],
        vector_results: List[RetrievalResult]
    ) -> List[RetrievalResult]:
        """
        合并 BM25 和向量检索结果（RRF - Reciprocal Rank Fusion）

        Args:
            bm25_results: BM25 检索结果
            vector_results: 向量检索结果

        Returns:
            合并后的结果
        """
        # 使用 RRF 算法合并
        # RRF Score = sum(1 / (k + rank_i))
        k = 60  # RRF 常数

        doc_scores: Dict[str, Tuple[float, RetrievalResult]] = {}

        # 处理 BM25 结果
        for rank, result in enumerate(bm25_results, start=1):
            rrf_score = self.bm25_weight / (k + rank)
            doc_scores[result.doc_id] = (rrf_score, result)

        # 处理向量检索结果
        for rank, result in enumerate(vector_results, start=1):
            rrf_score = self.vector_weight / (k + rank)
            if result.doc_id in doc_scores:
                # 已存在，累加分数
                existing_score, existing_result = doc_scores[result.doc_id]
                doc_scores[result.doc_id] = (
                    existing_score + rrf_score,
                    existing_result  # 保留第一个来源的结果
                )
            else:
                doc_scores[result.doc_id] = (rrf_score, result)

        # 按分数排序
        merged_results = [
            RetrievalResult(
                doc_id=result.doc_id,
                content=result.content,
                score=score,
                metadata=result.metadata,
                source="hybrid"
            )
            for score, result in sorted(
                doc_scores.values(),
                key=lambda x: x[0],
                reverse=True
            )
        ]

        logger.debug(f"合并后共 {len(merged_results)} 个候选结果")
        return merged_results

    def rerank(
        self,
        query: str,
        candidates: List[RetrievalResult],
        top_k: int = 5
    ) -> List[RetrievalResult]:
        """
        使用 Rerank 模型重排序

        Args:
            query: 查询文本
            candidates: 候选结果
            top_k: 返回结果数量

        Returns:
            重排后的结果
        """
        if not self.use_rerank or self.reranker is None:
            logger.debug("Rerank 未启用，返回原始排序")
            return candidates[:top_k]

        if not candidates:
            return []

        try:
            # 构建 query-document pairs
            pairs = [[query, result.content] for result in candidates]

            # Rerank 打分（CrossEncoder 返回分数列表）
            scores = self.reranker.predict(pairs)

            # 如果只有一个结果，scores 可能是标量
            if not isinstance(scores, (list, np.ndarray)):
                scores = [scores]

            # 按分数重排
            reranked_results = [
                RetrievalResult(
                    doc_id=result.doc_id,
                    content=result.content,
                    score=float(score),
                    metadata=result.metadata,
                    source="reranked"
                )
                for result, score in sorted(
                    zip(candidates, scores),
                    key=lambda x: x[1],
                    reverse=True
                )
            ][:top_k]

            logger.debug(f"Rerank 后返回 Top-{len(reranked_results)} 结果")
            return reranked_results

        except Exception as e:
            logger.error(f"Rerank 失败，返回原始排序: {e}")
            return candidates[:top_k]

    def hybrid_search(
        self,
        query: str,
        collection,
        top_k: int = 5,
        bm25_top_k: int = 20,
        vector_top_k: int = 20
    ) -> List[RetrievalResult]:
        """
        混合检索（完整流程）

        Args:
            query: 查询文本
            collection: ChromaDB collection
            top_k: 最终返回结果数量
            bm25_top_k: BM25 候选数量
            vector_top_k: 向量检索候选数量

        Returns:
            最终检索结果
        """
        logger.info(f"开始混合检索: {query[:50]}...")

        # 1. BM25 关键词检索
        bm25_results = self.bm25_search(query, top_k=bm25_top_k)

        # 2. 向量语义检索
        vector_results = self.vector_search(query, collection, top_k=vector_top_k)

        # 3. 合并结果
        merged_results = self.merge_results(bm25_results, vector_results)

        # 4. Rerank 重排
        final_results = self.rerank(query, merged_results, top_k=top_k)

        logger.info(f"✅ 混合检索完成，返回 {len(final_results)} 个结果")

        # 打印调试信息
        if final_results:
            logger.debug("Top-3 结果:")
            for i, result in enumerate(final_results[:3], 1):
                logger.debug(
                    f"  {i}. [Score: {result.score:.4f}] "
                    f"{result.content[:100]}..."
                )

        return final_results


class AdaptiveRetriever:
    """
    自适应检索器

    根据查询类型自动选择最佳检索策略：
    - 短查询/关键词查询 → 偏向 BM25
    - 长查询/语义查询 → 偏向向量检索
    - 混合查询 → 平衡权重
    """

    def __init__(self, hybrid_retriever: HybridRetriever):
        self.retriever = hybrid_retriever

    def analyze_query(self, query: str) -> Dict[str, float]:
        """
        分析查询特征，动态调整权重

        Args:
            query: 查询文本

        Returns:
            权重配置 {"bm25_weight": float, "vector_weight": float}
        """
        # 查询长度
        query_length = len(query)

        # 分词数量
        tokens = list(jieba.cut(query))
        token_count = len(tokens)

        # 策略：
        # - 短查询（<10字）或少词（<5词）→ BM25 权重高
        # - 长查询（>30字）或多词（>10词）→ 向量权重高

        if query_length < 10 or token_count < 5:
            # 短查询，偏向关键词匹配
            bm25_weight = 0.6
            vector_weight = 0.4
        elif query_length > 30 or token_count > 10:
            # 长查询，偏向语义理解
            bm25_weight = 0.2
            vector_weight = 0.8
        else:
            # 中等查询，平衡权重
            bm25_weight = 0.4
            vector_weight = 0.6

        logger.debug(
            f"查询分析: 长度={query_length}, 词数={token_count}, "
            f"BM25权重={bm25_weight}, 向量权重={vector_weight}"
        )

        return {
            "bm25_weight": bm25_weight,
            "vector_weight": vector_weight
        }

    def search(
        self,
        query: str,
        collection,
        top_k: int = 5
    ) -> List[RetrievalResult]:
        """
        自适应检索

        Args:
            query: 查询文本
            collection: ChromaDB collection
            top_k: 返回结果数量

        Returns:
            检索结果
        """
        # 分析查询，动态调整权重
        weights = self.analyze_query(query)

        # 临时修改权重
        original_bm25_weight = self.retriever.bm25_weight
        original_vector_weight = self.retriever.vector_weight

        self.retriever.bm25_weight = weights["bm25_weight"]
        self.retriever.vector_weight = weights["vector_weight"]

        # 执行检索
        results = self.retriever.hybrid_search(query, collection, top_k=top_k)

        # 恢复原始权重
        self.retriever.bm25_weight = original_bm25_weight
        self.retriever.vector_weight = original_vector_weight

        return results
