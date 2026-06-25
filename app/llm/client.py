"""
LLM 适配器 — 桥接现有 LLMClient 与 LangChain/LangGraph

提供两层接口：
1. LLMAdapter — LangChain 兼容适配器（用于 LangGraph Agent）
2. 保留对旧 LLMClient 的兼容调用
"""

import os
from typing import Optional, AsyncGenerator
from loguru import logger
from dotenv import load_dotenv
from langchain_deepseek import ChatDeepSeek

load_dotenv()


class LLMAdapter:
    """LangChain 兼容的 LLM 适配器，用于 LangGraph Plan-and-Execute"""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: str = "deepseek-chat",
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ):
        self.api_key = api_key or os.getenv("DEEPSEEK_API_KEY", "")
        self.base_url = base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens

        if not self.api_key:
            logger.warning("DeepSeek API Key 未设置")

        # LangChain ChatDeepSeek 实例
        self._lc_model: Optional[ChatDeepSeek] = None

    @property
    def lc_model(self) -> ChatDeepSeek:
        """懒初始化 LangChain ChatDeepSeek 实例"""
        if self._lc_model is None:
            kwargs = {
                "model": self.model,
                "api_key": self.api_key,
                "base_url": self.base_url,
                "temperature": self.temperature,
            }
            if self.max_tokens:
                kwargs["max_tokens"] = self.max_tokens
            self._lc_model = ChatDeepSeek(**kwargs)
            logger.info(f"LangChain ChatDeepSeek 初始化: model={self.model}")
        return self._lc_model

    def bind_tools(self, tools: list):
        """绑定工具列表到 LLM，返回带工具的新实例"""
        return self.lc_model.bind_tools(tools)

    async def generate(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        """简单文本生成（兼容旧接口）"""
        messages = []
        if system_prompt:
            messages.append(("system", system_prompt))
        messages.append(("human", prompt))
        response = await self.lc_model.ainvoke(messages)
        return response.content

    def __repr__(self) -> str:
        return f"<LLMAdapter model={self.model}>"
