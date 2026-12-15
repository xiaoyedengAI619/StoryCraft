"""
单元测试示例

测试 AI Core 各个模块的功能
"""

import gc
import os
import shutil
import tempfile
import warnings
from pathlib import Path

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock, patch

from app.config.schemas import GenerateRequest, RAGContext, ShortMemory
from app.knowledge.prompt_manager import PromptManager
from app.core.memory import MemoryManager, MemoryTagSchema
from app.rag.engine import RAGEngine


@pytest.fixture
def tmp_dir():
    """独立的临时目录。

    不使用 pytest 内置的 tmp_path：其基准目录（%TEMP%\\pytest-of-<user>）在本机
    可能不可访问（WinError 5），会让整组用例在 setup 阶段就 ERROR。
    同理也不直接用 %TEMP%：那里有历史权限残留，建出来的目录删不掉。
    """
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = tempfile.mkdtemp(prefix="sc_test_", dir=base)
    try:
        yield path
    finally:
        # ChromaDB 的 PersistentClient 会把目录里的 sqlite 文件一直开着，Windows 上
        # rmtree 直接失败——于是每跑一次测试就在 data/ 漏一个 sc_test_*（实测累积 100+ 个，
        # 且部分目录连 ACL 都读不出来、只能管理员清理）。先清掉 Chroma 的全局客户端缓存
        # 再删，才能真正删干净。
        try:
            import chromadb

            chromadb.api.client.SharedSystemClient.clear_system_cache()
        except Exception:
            pass
        gc.collect()
        shutil.rmtree(path, ignore_errors=True)
        if os.path.exists(path):
            # 清理失败不能静默：否则临时目录会持续堆积且无人察觉
            warnings.warn(f"临时目录未能清理，请手动删除: {path}", RuntimeWarning, stacklevel=2)



class TestSchemas:
    """测试数据模型"""

    def test_generate_request(self):
        """测试 GenerateRequest 模型"""
        request = GenerateRequest(
            novel_id="novel_001",
            chapter_id="chapter_001",
            user_instruction="描写战斗场景"
        )
        assert request.novel_id == "novel_001"
        assert request.chapter_id == "chapter_001"
        assert request.max_tokens == 2000
        assert request.temperature == 0.7

    def test_rag_context_to_text(self):
        """测试 RAGContext 转文本"""
        context = RAGContext(
            lore_chunks=[
                {"content": "世界观设定1"},
                {"content": "世界观设定2"}
            ],
            history_chunks=[
                {"content": "历史剧情1"}
            ]
        )
        text = context.to_text()
        assert "世界观设定1" in text
        assert "历史剧情1" in text

    def test_short_memory_to_messages(self):
        """测试 ShortMemory 转消息列表"""
        memory = ShortMemory(
            messages=[
                {"role": "user", "content": "你好"},
                {"role": "assistant", "content": "你好！"}
            ]
        )
        messages = memory.to_messages()
        assert len(messages) == 2
        assert messages[0]["role"] == "user"


class TestPromptManager:
    """测试 Prompt 管理器"""

    def test_build_simple_prompt(self):
        """测试简单 Prompt 构建"""
        manager = PromptManager()
        messages = manager.build_simple_prompt(
            instruction="描写战斗场景",
            current_context="主角站在擂台上..."
        )
        assert len(messages) >= 2
        assert messages[0]["role"] == "system"
        assert "描写战斗场景" in messages[-1]["content"]

    def test_build_final_prompt(self):
        """测试完整 Prompt 构建"""
        manager = PromptManager()
        rag_context = RAGContext(
            lore_chunks=[{"content": "世界观设定"}],
            history_chunks=[{"content": "历史剧情"}]
        )
        memory = ShortMemory(
            messages=[{"role": "user", "content": "之前的对话"}]
        )

        messages = manager.build_final_prompt(
            instruction="描写战斗场景",
            rag_context=rag_context,
            short_memory=memory,
            current_context="当前上下文"
        )

        assert len(messages) >= 2
        assert any("世界观设定" in str(msg) for msg in messages)

    def test_update_system_prompt(self):
        """测试更新系统提示词"""
        manager = PromptManager()
        new_prompt = "这是新的系统提示词"
        manager.update_system_prompt(new_prompt)
        assert manager.system_prompt_template == new_prompt


@pytest.mark.asyncio
class TestMemoryManager:
    """测试记忆管理器（Tier 2: ChromaDB 语义记忆）

    历史说明：这两个用例原本针对一个 **Redis 实现**（MemoryManager(redis_url=...) /
    _build_key() / add_message() / get_recent_context()），而当前 MemoryManager 是
    chroma_client + db_manager + llm，早已不提供那些方法与参数，因此一直失败。
    这类"为不存在的实现断言"的测试比没有测试更危险，故改写为验证真实接口。
    """

    async def test_chroma_roundtrip(self, tmp_dir):
        """store_semantic 应真正落库，search_semantic 应能检索到。

        这条同时是对一个真实缺陷的回归保护：memory.py 曾把 collection_name
        直接传给注入的 PersistentClient（Client 没有 add/query 方法），
        每次读写都抛 AttributeError 并被 except 吞掉，使 Tier 2 静默失效。
        """
        import chromadb

        client = chromadb.PersistentClient(path=os.path.join(tmp_dir, "chroma"))
        manager = MemoryManager(chroma_client=client)

        tags = MemoryTagSchema(
            memory_type="project_chapters",
            scope="project",
            project_id="proj_test_001",
            chapter_range="1-3",
        )

        doc_id = await manager.store_semantic("主角在第一章觉醒了火系能力", tags)
        assert doc_id, "store_semantic 返回空串说明 ChromaDB 写入失败（被 except 吞掉）"

        results = await manager.search_semantic(
            "觉醒能力", memory_type="project_chapters", project_id="proj_test_001"
        )
        assert isinstance(results, list)
        assert len(results) >= 1, "刚写入的记忆应当可以被检索到"
        # _format_chroma_results 返回的键是 content（不是 document）
        assert "觉醒" in results[0].get("content", "")
        assert "score" in results[0]

    async def test_requires_tags(self):
        """未注入 ChromaDB 时不应抛异常；缺少必填标签则应报错。"""
        manager = MemoryManager()  # chroma_client=None
        assert manager.chroma is None

        with pytest.raises(ValueError):
            MemoryTagSchema(memory_type="", scope="project")
        with pytest.raises(ValueError):
            MemoryTagSchema(memory_type="project_chapters", scope="")

        # 未注入 client 时必须优雅降级为空，而不是抛错
        assert await manager.search_semantic("任意查询") == []


@pytest.mark.asyncio
class TestRAGEngine:
    """测试 RAG 引擎"""

    async def test_get_embedding(self, tmp_dir):
        """_get_embedding 应使用**本地** sentence-transformers 模型。

        原用例 mock 了 openai.AsyncOpenAI 并断言 [0.1, 0.2, 0.3]，
        但当前实现是 SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        的本地编码（engine.py:67-71, 145），根本没有 OpenAI 调用，
        所以旧断言永远不可能成立。这里按真实模型验证维度与归一化。
        """
        engine = RAGEngine(chroma_path=os.path.join(tmp_dir, "chroma"))

        embedding = await engine._get_embedding("测试文本")
        assert isinstance(embedding, list)
        # paraphrase-multilingual-MiniLM-L12-v2 的 hidden_size 为 384
        assert len(embedding) == 384
        # 实现使用 normalize_embeddings / 归一化输出，模长应接近 1
        norm = sum(float(v) ** 2 for v in embedding) ** 0.5
        assert abs(norm - 1.0) < 0.05, f"向量未归一化: |v| = {norm}"


def test_import_modules():
    """测试模块导入"""
    from app.config import GenerateRequest, GenerateResponse
    assert GenerateRequest is not None
    assert GenerateResponse is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
