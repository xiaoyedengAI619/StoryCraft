"""
AI Core 数据模型定义

定义 AI 服务层的请求和响应数据结构
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict


class GenerateRequest(BaseModel):
    """
    AI 生成请求模型

    用于接收前端或业务层的小说生成请求
    """
    novel_id: str = Field(..., description="小说 ID")
    chapter_id: str = Field(..., description="章节 ID")
    user_instruction: str = Field(..., description="用户指令，如'描写一场战斗'")
    current_context: Optional[str] = Field(
        None,
        description="当前正在写的最后几段话，用于保持上下文连贯性"
    )
    max_tokens: Optional[int] = Field(2000, description="生成的最大 token 数")
    temperature: Optional[float] = Field(0.7, description="生成温度，控制创造性")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "novel_id": "novel_123",
                "chapter_id": "chapter_456",
                "user_instruction": "描写主角与反派的第一次正面交锋",
                "current_context": "夜幕降临，城市的霓虹灯逐渐亮起...",
                "max_tokens": 2000,
                "temperature": 0.7
            }
        }
    )


class GenerateResponse(BaseModel):
    """
    AI 生成响应模型

    用于返回生成的文本内容（非流式场景）
    """
    content: str = Field(..., description="生成的小说内容")
    novel_id: str = Field(..., description="小说 ID")
    chapter_id: str = Field(..., description="章节 ID")
    tokens_used: Optional[int] = Field(None, description="本次生成使用的 token 数")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "content": "主角缓缓抬起头，眼神中闪过一丝坚定...",
                "novel_id": "novel_123",
                "chapter_id": "chapter_456",
                "tokens_used": 1500
            }
        }
    )


class RAGContext(BaseModel):
    """
    RAG 检索上下文模型

    存储从向量数据库检索到的相关信息
    """
    lore_chunks: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="角色设定和世界观片段"
    )
    history_chunks: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="历史剧情片段"
    )

    def to_text(self) -> str:
        """
        将 RAG 上下文转换为文本格式，用于注入 Prompt

        Returns:
            格式化的上下文文本
        """
        text_parts = []

        if self.lore_chunks:
            text_parts.append("【世界观与角色设定】")
            for chunk in self.lore_chunks:
                text_parts.append(f"- {chunk.get('content', '')}")

        if self.history_chunks:
            text_parts.append("\n【相关历史剧情】")
            for chunk in self.history_chunks:
                text_parts.append(f"- {chunk.get('content', '')}")

        return "\n".join(text_parts)


class ShortMemory(BaseModel):
    """
    短期记忆模型

    存储最近几轮的对话历史
    """
    messages: List[Dict[str, str]] = Field(
        default_factory=list,
        description="最近的对话消息列表，格式为 [{'role': 'user', 'content': '...'}]"
    )

    def to_messages(self) -> List[Dict[str, str]]:
        """
        转换为 OpenAI 格式的消息列表

        Returns:
            消息列表
        """
        return self.messages
