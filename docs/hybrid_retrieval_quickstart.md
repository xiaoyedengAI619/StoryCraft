# 混合检索系统快速开始

## 1. 安装依赖

```bash
# 进入项目目录
cd d:/github/StoryCraft

# 安装混合检索相关依赖
pip install rank-bm25 jieba

# 验证安装
python -c "import rank_bm25; import jieba; print('✅ 依赖安装成功')"
```

## 2. 运行测试

```bash
# 测试混合检索系统
python test_hybrid_retrieval.py
```

**预期输出**：
```
=== 开始测试混合检索系统 ===

1. 加载 Embedding 模型...
✅ Embedding 模型加载完成

2. 初始化混合检索器...
正在加载 Rerank 模型: cross-encoder/ms-marco-MiniLM-L-6-v2
✅ Rerank 模型加载成功
✅ 混合检索器初始化完成

3. 准备测试数据...
✅ 准备了 10 个测试文档

4. 构建 BM25 索引...
✅ BM25 索引构建完成

5. 开始测试查询...

查询: 主角
📊 BM25 关键词检索:
  1. [Score: 0.5470] 神秘老者是主角的师父...
  2. [Score: 0.4350] 女主角的梦想是炼制...
  3. [Score: 0.4098] 反派的阴谋是夺取主角的火系灵根...

🎯 Rerank 重排序:
  1. [Score: 6.6985] 女主角的梦想是炼制...
  2. [Score: 6.1511] 神秘老者是主角的师父...
  3. [Score: 4.5166] 反派的阴谋是夺取主角的火系灵根...

✅ 所有功能正常工作！
```

## 3. 在代码中使用

### 方式一：通过 RAG 引擎

```python
from app.ai_core.rag_engine import RAGEngine

# 初始化（自动启用混合检索）
rag_engine = RAGEngine(
    chroma_path="./data/chroma",
    enable_hybrid_search=True
)

# 混合检索
results = await rag_engine.hybrid_retrieve_project_context(
    project_id="proj_123",
    query="主角的性格特点",
    top_k=5
)

# 处理结果
for result in results["characters"]:
    print(f"[{result.score:.4f}] {result.content}")
    print(f"来源: {result.source}")  # bm25, vector, hybrid, reranked
```

### 方式二：直接使用混合检索器

```python
from app.ai_core.hybrid_retriever import HybridRetriever, AdaptiveRetriever
from sentence_transformers import SentenceTransformer

# 1. 加载 Embedding 模型
model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")

# 2. 初始化混合检索器
hybrid_retriever = HybridRetriever(
    embedding_model=model,
    rerank_model_name="cross-encoder/ms-marco-MiniLM-L-6-v2",
    bm25_weight=0.3,
    vector_weight=0.7,
    use_rerank=True
)

# 3. 构建 BM25 索引
documents = ["文档1", "文档2", "文档3"]
metadata = [{"id": "doc_1"}, {"id": "doc_2"}, {"id": "doc_3"}]
hybrid_retriever.build_bm25_index(documents, metadata)

# 4. BM25 检索
bm25_results = hybrid_retriever.bm25_search("查询文本", top_k=5)

# 5. Rerank 重排序
reranked_results = hybrid_retriever.rerank("查询文本", bm25_results, top_k=3)

# 6. 自适应检索（推荐）
adaptive_retriever = AdaptiveRetriever(hybrid_retriever)
results = adaptive_retriever.search("查询文本", collection, top_k=5)
```

## 4. 配置选项

### 调整权重

```python
# 手动调整 BM25 和向量检索的权重
hybrid_retriever.bm25_weight = 0.4  # BM25 权重
hybrid_retriever.vector_weight = 0.6  # 向量权重
```

### 禁用 Rerank

```python
# 如果 Rerank 模型加载太慢，可以禁用
hybrid_retriever = HybridRetriever(
    embedding_model=model,
    use_rerank=False  # 禁用 Rerank
)
```

### 更换模型

```python
# 使用更大的 Rerank 模型（更准确但更慢）
hybrid_retriever = HybridRetriever(
    embedding_model=model,
    rerank_model_name="cross-encoder/ms-marco-MiniLM-L-12-v2"  # 12层模型
)
```

## 5. 性能优化

### 缓存 BM25 索引

```python
# 对于大量文档，可以缓存 BM25 索引
import pickle

# 保存索引
with open("bm25_index.pkl", "wb") as f:
    pickle.dump({
        "index": hybrid_retriever.bm25_index,
        "corpus": hybrid_retriever.bm25_corpus,
        "metadata": hybrid_retriever.bm25_metadata
    }, f)

# 加载索引
with open("bm25_index.pkl", "rb") as f:
    data = pickle.load(f)
    hybrid_retriever.bm25_index = data["index"]
    hybrid_retriever.bm25_corpus = data["corpus"]
    hybrid_retriever.bm25_metadata = data["metadata"]
```

### 批量检索

```python
# 批量处理多个查询
queries = ["查询1", "查询2", "查询3"]
all_results = []

for query in queries:
    results = hybrid_retriever.hybrid_search(query, collection, top_k=5)
    all_results.append(results)
```

## 6. 常见问题

### Q1: Rerank 模型加载很慢

**A**: 首次加载需要下载模型（约 100MB），后续会使用缓存。可以：
1. 使用更小的模型：`cross-encoder/ms-marco-MiniLM-L-6-v2`
2. 或者禁用 Rerank：`use_rerank=False`

### Q2: 中文分词效果不好

**A**: jieba 首次运行会构建词典，后续会更快。可以：
1. 添加自定义词典：`jieba.load_userdict("custom_dict.txt")`
2. 调整分词模式：`jieba.cut_for_search()` 用于搜索

### Q3: 如何评估检索质量

**A**: 使用标准评估指标：
```python
from sklearn.metrics import ndcg_score

# 计算 NDCG
true_relevance = [3, 2, 1, 0, 0]  # 真实相关性
pred_scores = [0.9, 0.8, 0.7, 0.3, 0.1]  # 预测分数
ndcg = ndcg_score([true_relevance], [pred_scores])
print(f"NDCG: {ndcg:.4f}")
```

## 7. 下一步

- 查看 [混合检索架构文档](hybrid_retrieval_architecture.md) 了解详细原理
- 查看 [混合检索总结](hybrid_retrieval_summary.md) 了解性能对比
- 集成到你的项目中，提升检索质量

## 8. 技术支持

如果遇到问题：
1. 检查依赖是否正确安装：`pip list | grep -E "rank-bm25|jieba"`
2. 查看日志输出，定位错误
3. 参考测试脚本 `test_hybrid_retrieval.py`

---

**祝你使用愉快！** 🎉
