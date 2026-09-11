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


VALID_THINKING_MODES = ("enabled", "disabled")
# Chat Completions 的 reasoning_effort 是**顶层**字段（不是 thinking 内的 effort）；
# 合法值只有三个，medium/xhigh 会被服务端映射为 high，none 在这里不合法。
VALID_REASONING_EFFORTS = ("low", "high", "max")


def deepseek_thinking_mode() -> str:
    """当前生效的思考模式，默认 disabled。

    为什么默认关闭：DeepSeek 的 `thinking.type` 默认是 `enabled` 且 `reasoning_effort`
    默认 `high`，思维链会计入 completion_tokens 并先耗尽 max_tokens —— 实测同一条章纲
    请求不传 thinking 时 reasoning 吃光预算、content 为空、finish_reason=length。
    本项目的所有任务（章纲/正文/审查/抽取）都是预算敏感且要求严格输出，因此显式关闭，
    由 DEEPSEEK_THINKING=enabled 才打开。

    刻意**不再**按模型名前缀判断：/models 实际返回 `deepseek-flash`，而文档写
    `deepseek-v4-flash`，两者都可用；靠前缀猜会在换名时静默失效（思考被重新打开）。
    """
    mode = os.getenv("DEEPSEEK_THINKING", "").strip().lower()
    if not mode:
        return "disabled"
    if mode not in VALID_THINKING_MODES:
        raise ValueError(f"DEEPSEEK_THINKING 只能是 {' 或 '.join(VALID_THINKING_MODES)}")
    return mode


def deepseek_request_options(model: str) -> Dict[str, Any]:
    """构造思考模式相关请求选项（与模型名无关）。

    Returns:
        {"thinking": {"type": ...}} 以及开启思考时可能附带顶层 "reasoning_effort"。
    """
    mode = deepseek_thinking_mode()
    options: Dict[str, Any] = {"thinking": {"type": mode}}
    if mode == "enabled":
        effort = os.getenv("DEEPSEEK_REASONING_EFFORT", "").strip().lower()
        if effort:
            if effort not in VALID_REASONING_EFFORTS:
                raise ValueError(
                    f"DEEPSEEK_REASONING_EFFORT 只能是 {'/'.join(VALID_REASONING_EFFORTS)}"
                )
            options["reasoning_effort"] = effort
    return options


def ensure_tools_compatible_with_thinking() -> None:
    """带 tools 的请求在思考模式下必须回传 reasoning_content，否则 API 返回 400。

    本项目用 LangChain 的 bind_tools 走 ReAct，不保留 reasoning_content，
    因此开思考 + 用工具必然失败——在本地提前拦住，给出可操作的报错，
    而不是让每一轮工具调用都撞 400。
    """
    if deepseek_thinking_mode() == "enabled":
        raise ValueError(
            "DEEPSEEK_THINKING=enabled 与工具调用不兼容：DeepSeek 要求携带 tools 的请求"
            "在后续每一轮都完整回传 reasoning_content，否则返回 400。"
            "请改用 DEEPSEEK_THINKING=disabled（默认）后再启用 ReAct 工具链。"
        )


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
        # 允许 .env 的 DEEPSEEK_MODEL 生效；未配置时回退到接口实测支持的 deepseek-flash。
        # 此前这里是硬编码默认值且 main.py 调用时不传参，导致 .env 里配的模型被静默忽略。
        # 注意：官方文档写 deepseek-v4-flash，而 GET /models 实际返回 deepseek-flash；
        # 两者目前都能用，启动脚本 preflight 会用 /models 校验 .env 里的取值。
        self.model = model or os.getenv("DEEPSEEK_MODEL") or "deepseek-flash"

        if not self.api_key:
            logger.warning("DeepSeek API Key 未设置，LLM 功能将不可用")

        # 全局复用的 HTTP 客户端（性能优化）
        self.http_client = httpx.AsyncClient(timeout=120.0)

        logger.info(
            f"LLM 客户端初始化完成: model={self.model}, "
            f"DEEPSEEK_THINKING={os.getenv('DEEPSEEK_THINKING') or '(未设置→默认 disabled)'}"
        )

    @staticmethod
    def describe_usage(usage: Optional[Dict[str, Any]]) -> str:
        """把 usage 压成一行，用于观察成本与上下文缓存命中率。

        DeepSeek 的输入按缓存命中/未命中分别计费（命中价约为未命中的 1/30），
        所以 prompt_cache_hit_tokens 是判断"prompt 排序是否吃到了缓存"的关键指标。
        """
        if not usage:
            return "无 usage 数据"
        details = usage.get("completion_tokens_details") or {}
        return (
            f"prompt={usage.get('prompt_tokens')} "
            f"(缓存命中={usage.get('prompt_cache_hit_tokens')}/未命中={usage.get('prompt_cache_miss_tokens')}) "
            f"completion={usage.get('completion_tokens')} "
            f"reasoning={details.get('reasoning_tokens') or 0} "
            f"total={usage.get('total_tokens')}"
        )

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
            payload.update(deepseek_request_options(self.model))

            # 仅对非流式输出截断补偿一次；不自动重试鉴权错误或工具执行。
            for attempt in range(2):
                response = await self.http_client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json"
                    },
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
                choices = data.get("choices") or []
                if not choices:
                    raise ValueError("模型返回空响应（缺少 choices）")
                choice = choices[0]
                message = choice.get("message") or {}
                content = message.get("content") or ""
                finish_reason = choice.get("finish_reason")
                usage = data.get("usage") or {}
                if finish_reason == "length" or not content.strip():
                    logger.warning(
                        "LLM 输出不完整: model={}, finish_reason={}, max_tokens={}, "
                        "completion_tokens={}, reasoning_chars={}, content_chars={}",
                        self.model, finish_reason, payload.get("max_tokens"),
                        usage.get("completion_tokens"), len(message.get("reasoning_content") or ""), len(content),
                    )
                if finish_reason == "length":
                    budget = payload.get("max_tokens")
                    if attempt == 0 and budget and budget < 16384:
                        payload["max_tokens"] = min(max(budget * 2, 4096), 16384)
                        continue
                    raise ValueError("模型输出被截断（finish_reason=length），请提高输出预算或关闭思考模式")
                if finish_reason not in (None, "stop"):
                    raise ValueError(f"模型未正常完成（finish_reason={finish_reason}）")
                if not content.strip():
                    raise ValueError(f"模型返回空响应（finish_reason={finish_reason}）")
                logger.debug(f"[LLM] 调用完成 usage: {self.describe_usage(usage)}")
                return content

        except httpx.HTTPStatusError as e:
            logger.error(f"LLM API 调用失败: HTTP {e.response.status_code}")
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

            payload.update(deepseek_request_options(self.model))
            has_content = False
            finish_reason = None
            usage = None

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

                    if line.startswith("data:"):
                        data_str = line[5:].strip()

                        if data_str == "[DONE]":
                            break

                        try:
                            # ✅ json 已在文件顶部导入
                            data = json.loads(data_str)

                            # usage 挂在最后一个内容帧上（实测：无需 stream_options 也带），
                            # 用于成本与上下文缓存命中率观测。
                            if data.get("usage"):
                                usage = data["usage"]

                            # ✅ 链式安全取值，防止 IndexError
                            choices = data.get("choices", [])
                            if not choices:
                                continue

                            delta = choices[0].get("delta", {})
                            content = delta.get("content")
                            reason = choices[0].get("finish_reason")
                            if reason:
                                finish_reason = reason
                                if reason != "stop":
                                    raise ValueError(f"模型流式输出未完成（finish_reason={reason}），未保存为完整章节")

                            # 只在 content 真实存在且不为空时 yield
                            if content:
                                has_content = has_content or bool(content.strip())
                                yield content

                        except json.JSONDecodeError:
                            raise ValueError("模型流式响应格式错误，输出可能不完整")

                logger.info(f"[LLM] 流式完成 usage: {self.describe_usage(usage)}")
                if finish_reason != "stop":
                    raise ValueError("模型连接提前结束，未收到正常完成标志")
                if not has_content:
                    raise ValueError("模型返回空响应，未生成正文")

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
