"""
LLM 客户端
封装对 DeepSeek API 的调用，支持流式和非流式
"""
import os
import json  # ✅ 移到文件顶部，避免循环内导包
from typing import List, Dict, Any, Optional, AsyncGenerator
from loguru import logger
import httpx

# .env 由入口模块 main.py 以显式路径加载（load_dotenv(Path(__file__).parent / ".env")）。
# 这里曾有一处裸 load_dotenv()：它依赖 python-dotenv 的 find_dotenv() 向上查找，
# 行为随调用方文件位置变化，曾是该应用唯一能真正加载到 .env 的路径，属于侥幸依赖，故移除。
# 独立运行本模块（如脚本、测试）时请自行先设置环境变量或显式加载 .env。


class LLMClient:
    """LLM 客户端"""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None
    ):
        self.api_key = api_key or os.getenv("DEEPSEEK_API_KEY", "")
        self.base_url = base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        # 允许 .env 的 DEEPSEEK_MODEL 生效；未配置时回退到 deepseek-chat。
        # 此前这里是硬编码默认值且 main.py 调用时不传参，导致 .env 里配的模型被静默忽略。
        self.model = model or os.getenv("DEEPSEEK_MODEL") or "deepseek-chat"

        if not self.api_key:
            logger.warning("DeepSeek API Key 未设置，LLM 功能将不可用")

        # 全局复用的 HTTP 客户端（性能优化）
        self.http_client = httpx.AsyncClient(timeout=120.0)

        logger.info(f"LLM 客户端初始化完成: model={self.model}")

    async def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None
    ) -> str:
        """
        调用 LLM API

        Args:
            messages: 消息列表
            temperature: 温度参数
            max_tokens: 最大 token 数
            response_format: 响应格式（如 {"type": "json_object"}）

        Returns:
            生成的文本
        """
        if not self.api_key:
            raise ValueError("DeepSeek API Key 未设置")

        try:
            payload = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature
            }

            if max_tokens:
                payload["max_tokens"] = max_tokens

            if response_format:
                payload["response_format"] = response_format

            response = await self.http_client.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                },
                json=payload
            )

            response.raise_for_status()
            data = response.json()

            content = data["choices"][0]["message"]["content"]
            return content

        except httpx.HTTPStatusError as e:
            logger.error(f"LLM API 调用失败: {e.response.status_code} - {e.response.text}")
            raise
        except Exception as e:
            logger.error(f"LLM API 调用失败: {e}")
            raise

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None
    ) -> str:
        """
        适配器方法：兼容旧接口

        Args:
            prompt: 用户提示词
            system_prompt: 系统提示词
            temperature: 温度参数
            max_tokens: 最大 token 数
            response_format: 响应格式

        Returns:
            生成的文本
        """
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        return await self.chat(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format
        )

    async def generate_stream(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None
    ) -> AsyncGenerator[str, None]:
        """
        适配器方法：流式生成（兼容旧接口）

        Args:
            prompt: 用户提示词
            system_prompt: 系统提示词
            temperature: 温度参数
            max_tokens: 最大 token 数

        Yields:
            生成的文本块
        """
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        async for chunk in self.chat_stream(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens
        ):
            yield chunk

    async def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None
    ) -> AsyncGenerator[str, None]:
        """
        流式调用 LLM API

        Args:
            messages: 消息列表
            temperature: 温度参数
            max_tokens: 最大 token 数

        Yields:
            生成的文本块
        """
        if not self.api_key:
            raise ValueError("DeepSeek API Key 未设置")

        try:
            payload = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "stream": True  # 启用流式
            }

            if max_tokens:
                payload["max_tokens"] = max_tokens

            async with self.http_client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                },
                json=payload
            ) as response:
                response.raise_for_status()

                # 逐行读取 SSE 流
                async for line in response.aiter_lines():
                    if not line or line.startswith(":"):
                        continue

                    if line.startswith("data: "):
                        data_str = line[6:]  # 去掉 "data: " 前缀

                        if data_str == "[DONE]":
                            break

                        try:
                            # ✅ json 已在文件顶部导入
                            data = json.loads(data_str)

                            # ✅ 链式安全取值，防止 IndexError
                            choices = data.get("choices", [])
                            if not choices:
                                continue

                            delta = choices[0].get("delta", {})
                            content = delta.get("content")

                            # 只在 content 真实存在且不为空时 yield
                            if content:
                                yield content

                        except json.JSONDecodeError:
                            logger.warning(f"无法解析 JSON: {data_str}")
                            continue

        except httpx.HTTPStatusError as e:
            logger.error(f"LLM 流式调用失败: {e.response.status_code}")
            raise
        except Exception as e:
            logger.error(f"LLM 流式调用失败: {e}")
            raise

    async def close(self):
        """关闭 HTTP 客户端"""
        await self.http_client.aclose()
        logger.info("LLM 客户端已关闭")
