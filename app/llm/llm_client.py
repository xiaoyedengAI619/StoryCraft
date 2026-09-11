"""
LLM 客户端
封装对 DeepSeek API 的调用，支持流式和非流式
"""
import os
import json  # ✅ 移到文件顶部，避免循环内导包
import asyncio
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


def structured_output_enabled() -> bool:
    """是否允许使用 Responses API 的 json_schema 强约束输出（默认允许）。

    可用 DEEPSEEK_STRUCTURED_OUTPUT=0 关闭，回退到 /chat/completions 的 json_object + 本地校验。
    """
    return os.getenv("DEEPSEEK_STRUCTURED_OUTPUT", "").strip().lower() not in ("0", "false", "no", "off")


# 进程内记忆：一旦发现该端点不可用，后续调用直接走 json_object，避免每次都白试一次
_structured_disabled = False


def structured_output_available() -> bool:
    """是否应该尝试结构化输出（开关打开、且未因端点不可用被禁用）。"""
    return structured_output_enabled() and not _structured_disabled


def disable_structured_output(reason: str = "") -> None:
    """记住"结构化输出不可用"，后续回退到 json_object 路径。"""
    global _structured_disabled
    if not _structured_disabled:
        logger.warning(f"[LLM] 关闭结构化输出路径，改用 json_object + 本地校验: {reason}")
    _structured_disabled = True


def reset_structured_output_state() -> None:
    """重置上述记忆（供测试与运行期恢复使用）。"""
    global _structured_disabled
    _structured_disabled = False


class StructuredOutputUnavailable(RuntimeError):
    """当前账号/部署不支持 Responses API 的结构化输出，调用方应回退到 json_object 路径。"""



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
        兼容两种字段命名：/chat/completions 用 prompt_tokens/completion_tokens，
        /responses 用 input_tokens/output_tokens（缓存只给 cached_tokens）。
        """
        if not usage:
            return "无 usage 数据"
        details = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
        prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
        completion = usage.get("completion_tokens", usage.get("output_tokens"))
        hit = usage.get("prompt_cache_hit_tokens")
        miss = usage.get("prompt_cache_miss_tokens")
        if hit is None:
            hit = (usage.get("input_tokens_details") or {}).get("cached_tokens")
        if miss is None and hit is not None and prompt is not None:
            # /responses 只给 cached_tokens，未命中数按输入总量减出来，便于直接对比
            try:
                miss = int(prompt) - int(hit)
            except (TypeError, ValueError):
                miss = None
        return (
            f"prompt={prompt} (缓存命中={hit}/未命中={miss}) "
            f"completion={completion} "
            f"reasoning={details.get('reasoning_tokens') or 0} "
            f"total={usage.get('total_tokens')}"
        )

    @staticmethod
    def _extract_response_text(data: Dict[str, Any]) -> str:
        """从 Responses API 响应里取正文（兼容 output_text 与 output[] 两种形态）。"""
        text = data.get("output_text")
        if isinstance(text, str) and text.strip():
            return text.strip()
        parts: List[str] = []
        for item in data.get("output") or []:
            if item.get("type") != "message":
                continue
            for chunk in item.get("content") or []:
                if chunk.get("type") in ("output_text", "text") and chunk.get("text"):
                    parts.append(str(chunk["text"]))
        return "".join(parts).strip()

    async def structured_json(
        self,
        *,
        instructions: str,
        user_input: str,
        schema: Dict[str, Any],
        schema_name: str,
        max_output_tokens: int = 1600,
        retries: int = 2,
    ) -> Dict[str, Any]:
        """用 Responses API 的 json_schema 做**服务端强约束**的结构化输出。

        为什么需要它：/chat/completions 的 response_format 只有 text / json_object
        （json_schema 实测返回 400 "This response_format type is unavailable now"），
        而 json_object 只保证"是合法 JSON"，不保证枚举合法、字段齐全——模型会把 prompt
        里的候选值串原样抄回来（真实故障：pacing_label 连续 3 次返回
        "quest/fire/constellation"，重试 3 次全废、章纲生成必失败）。改用 json_schema 后
        enum 之外的取值在机制上无法产生。

        该端点与 /chat/completions 的差异（实测 + 文档）：
          - 控制思考的是**顶层 `reasoning.effort`**，`thinking` 在此被静默忽略（默认开启思考）
          - 无状态：不支持 previous_response_id / store，每次都必须带完整指令
          - 不支持 truncation，输入或输出超限直接 400
          - 输出被截断时 status=incomplete + incomplete_details.reason=max_output_tokens

        Raises:
            StructuredOutputUnavailable: 端点或该能力不可用（400/404/405），调用方应回退。
            httpx.HTTPStatusError: 其它 HTTP 错误（401/402/422 等由调用方分类）。
        """
        if not self.api_key:
            raise ValueError("DeepSeek API Key 未设置")

        payload: Dict[str, Any] = {
            "model": self.model,
            "instructions": instructions,
            "input": user_input,
            "reasoning": {"effort": "none"},
            "text": {"format": {"type": "json_schema", "name": schema_name, "schema": schema}},
            "max_output_tokens": max_output_tokens,
        }

        for attempt in range(retries + 1):
            response = await self.http_client.post(
                f"{self.base_url}/responses",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            if response.status_code in (400, 404, 405):
                # 端点不存在或该能力未开放：交给调用方回退，而不是让整个生成链路失败
                raise StructuredOutputUnavailable(
                    f"Responses API 结构化输出不可用（HTTP {response.status_code}）：{response.text[:200]}"
                )
            if response.status_code in (408, 429) or response.status_code >= 500:
                if attempt < retries:
                    logger.warning(
                        f"[LLM] 结构化输出返回 HTTP {response.status_code}，{attempt + 1}/{retries} 次重试"
                    )
                    await asyncio.sleep(attempt + 1)
                    continue
            response.raise_for_status()

            data = response.json()
            usage = data.get("usage") or {}
            status = data.get("status")
            text = self._extract_response_text(data)
            if not text:
                reason = (data.get("incomplete_details") or {}).get("reason")
                if reason == "max_output_tokens" and attempt == 0:
                    payload["max_output_tokens"] = int(max_output_tokens * 2)
                    logger.warning(
                        f"[LLM] 结构化输出被截断（max_output_tokens={max_output_tokens}），"
                        f"提高预算后重试: {payload['max_output_tokens']}"
                    )
                    continue
                raise ValueError(
                    f"结构化输出为空（status={status}, reason={reason}, "
                    f"usage={self.describe_usage(usage)}）"
                )
            try:
                result = json.loads(text)
            except json.JSONDecodeError as e:
                raise ValueError(f"结构化输出不是合法 JSON: {e}") from e
            if not isinstance(result, dict):
                raise ValueError("结构化输出不是 JSON 对象")
            logger.debug(f"[LLM] 结构化输出完成 usage: {self.describe_usage(usage)}")
            return result

        raise ValueError("结构化输出重试后仍失败")  # pragma: no cover - 循环内必然 return/raise

    async def fim_completion(
        self,
        *,
        prompt: str,
        suffix: str = "",
        max_tokens: int = 400,
        temperature: float = 0.7,
    ) -> str:
        """FIM（Beta）补全：按给定前缀续写，可选给出后文（suffix）做中间填充。

        用途是编辑器里的"按我写的开头继续写"，与整章生成的区别是**不需要大纲/上下文**，
        直接让模型沿着已有文字往下写。

        端点差异（文档 + 实测）：
          - 路径在 `/beta/completions`，不在 `/chat/completions`
          - 返回体是 `choices[0].text`，不是 message.content
          - 只支持非思考模式，补全上限 4K；该端点不接受 thinking 字段
        """
        if not self.api_key:
            raise ValueError("DeepSeek API Key 未设置")
        if not prompt.strip():
            raise ValueError("续写需要非空的上下文（prompt）")

        payload: Dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "max_tokens": max(32, min(int(max_tokens), 4000)),
            "temperature": temperature,
        }
        if suffix.strip():
            payload["suffix"] = suffix

        response = await self.http_client.post(
            f"{self.base_url}/beta/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("续写接口未返回内容")
        text = (choices[0].get("text") or "").strip()
        if not text:
            raise ValueError("续写接口返回空内容")
        logger.debug(f"[LLM] FIM 续写完成 usage: {self.describe_usage(data.get('usage'))}")
        return text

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
                if finish_reason == "insufficient_system_resource" and attempt == 0:
                    # 服务端资源不足导致的抖动，不是内容问题，重试一次是合理的
                    logger.warning("[LLM] 服务端资源不足（insufficient_system_resource），重试一次")
                    await asyncio.sleep(1)
                    continue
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
