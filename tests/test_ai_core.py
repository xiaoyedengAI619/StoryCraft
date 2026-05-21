"""
单元测试示例

测试 AI Core 各个模块的功能
"""

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock, patch

from app.ai_core.schemas import GenerateRequest, RAGContext, ShortMemory
from app.ai_core.prompt_manager import PromptManager
from app.ai_core.memory import MemoryManager
from app.ai_core.rag_engine import RAGEngine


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
    """测试记忆管理器"""

    async def test_memory_key_building(self):
        """测试 Redis 键名构建"""
        manager = MemoryManager(redis_url="redis://localhost:6379")
        key = manager._build_key("novel_001", "chapter_001")
        assert key == "storycraft:memory:novel_001:chapter_001"

    @patch('redis.asyncio.from_url')
    async def test_add_and_get_message(self, mock_redis):
        """测试添加和获取消息"""
        # Mock Redis 客户端
        mock_client = AsyncMock()
        mock_redis.return_value = mock_client
        mock_client.lrange.return_value = [
            '{"role": "user", "content": "测试消息"}'
        ]

        manager = MemoryManager(redis_url="redis://localhost:6379")

        # 测试添加消息
        await manager.add_message(
            novel_id="novel_001",
            chapter_id="chapter_001",
            role="user",
            content="测试消息"
        )

        # 测试获取消息
        memory = await manager.get_recent_context(
            novel_id="novel_001",
            chapter_id="chapter_001"
        )

        assert len(memory.messages) == 1
        assert memory.messages[0]["content"] == "测试消息"


@pytest.mark.asyncio
class TestRAGEngine:
    """测试 RAG 引擎"""

    @patch('chromadb.PersistentClient')
    @patch('openai.AsyncOpenAI')
    async def test_get_embedding(self, mock_openai, mock_chroma):
        """测试 Embedding 获取"""
        # Mock OpenAI 客户端
        mock_client = AsyncMock()
        mock_openai.return_value = mock_client
        mock_response = Mock()
        mock_response.data = [Mock(embedding=[0.1, 0.2, 0.3])]
        mock_client.embeddings.create.return_value = mock_response

        engine = RAGEngine(
            chroma_path="./test_chroma",
            openai_api_key="test_key"
        )

        embedding = await engine._get_embedding("测试文本")
        assert embedding == [0.1, 0.2, 0.3]


def test_import_modules():
    """测试模块导入"""
    from app.ai_core import AIOrchestrator, GenerateRequest, GenerateResponse
    assert AIOrchestrator is not None
    assert GenerateRequest is not None
    assert GenerateResponse is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
