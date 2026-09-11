"""通过本地 HTTP 响应复现输出耗尽和流中断，不调用真实模型。"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.llm.llm_client import LLMClient
from app.llm.client import LLMAdapter
from app.core.chapter_analyzer import ChapterAnalyzer


@pytest.fixture(autouse=True)
def isolated_model_environment(monkeypatch):
    # 本地模拟响应不应受宿主机代理或用户模型配置影响。
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy", "DEEPSEEK_THINKING"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("content", ["", '{"goal":"未完成'])
async def test_length_retries_with_larger_budget(content):
    payloads = []
    def respond(request):
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": content if len(payloads) == 1 else '{"ok":true}'}, "finish_reason": "length" if len(payloads) == 1 else "stop"}], "usage": {"completion_tokens": 2000}})
    client = LLMClient(api_key="test", model="deepseek-v4-flash")
    await client.http_client.aclose()
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    try:
        assert await client.chat([{"role": "user", "content": "返回 JSON"}], max_tokens=2000) == '{"ok":true}'
        assert len(payloads) == 2
        assert payloads[1]["max_tokens"] > payloads[0]["max_tokens"]
        assert payloads[0]["thinking"] == {"type": "disabled"}
    finally:
        await client.close()


def test_langchain_uses_same_explicit_thinking_mode(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_THINKING", raising=False)
    model = LLMAdapter(api_key="test", model="deepseek-v4-flash").lc_model
    assert model.extra_body["thinking"] == {"type": "disabled"}


@pytest.mark.parametrize("model", ["deepseek-flash", "deepseek-v4-flash", "deepseek-chat", "随便一个名字"])
def test_thinking_is_disabled_by_default_for_every_model_name(monkeypatch, model):
    """默认关闭思考必须与模型名解耦。

    实测 /models 返回的是 `deepseek-flash`，而文档写 `deepseek-v4-flash`；按前缀猜
    （旧实现只认 `deepseek-v4-`）会在换用规范 id 时静默失效，思考被重新打开，
    思维链吃光 max_tokens，表现为 content 为空 + finish_reason=length。
    """
    monkeypatch.delenv("DEEPSEEK_THINKING", raising=False)
    from app.llm.llm_client import deepseek_request_options

    assert deepseek_request_options(model) == {"thinking": {"type": "disabled"}}


def test_thinking_enabled_carries_top_level_effort(monkeypatch):
    """reasoning_effort 是顶层字段（不在 thinking 内），合法值只有 low/high/max。"""
    monkeypatch.setenv("DEEPSEEK_THINKING", "enabled")
    monkeypatch.setenv("DEEPSEEK_REASONING_EFFORT", "low")
    from app.llm.llm_client import deepseek_request_options

    assert deepseek_request_options("deepseek-flash") == {
        "thinking": {"type": "enabled"},
        "reasoning_effort": "low",
    }


@pytest.mark.parametrize(
    "env,value",
    [("DEEPSEEK_THINKING", "maybe"), ("DEEPSEEK_REASONING_EFFORT", "turbo")],
)
def test_invalid_thinking_config_is_reported(monkeypatch, env, value):
    monkeypatch.delenv("DEEPSEEK_THINKING", raising=False)
    monkeypatch.delenv("DEEPSEEK_REASONING_EFFORT", raising=False)
    monkeypatch.setenv(env, value)
    if env == "DEEPSEEK_REASONING_EFFORT":
        monkeypatch.setenv("DEEPSEEK_THINKING", "enabled")
    from app.llm.llm_client import deepseek_request_options

    with pytest.raises(ValueError, match=env):
        deepseek_request_options("deepseek-flash")


def test_tools_are_blocked_while_thinking_enabled(monkeypatch):
    """带 tools 时必须回传 reasoning_content，否则 API 返回 400，所以本地提前拦住。"""
    monkeypatch.setenv("DEEPSEEK_THINKING", "enabled")
    from app.llm.llm_client import ensure_tools_compatible_with_thinking

    with pytest.raises(ValueError, match="reasoning_content"):
        ensure_tools_compatible_with_thinking()


def test_stream_usage_summary_reports_cache_hits(monkeypatch):
    """usage 里必须能看出上下文缓存命中，否则无法验证 prompt 排序是否吃到缓存。"""
    monkeypatch.delenv("DEEPSEEK_THINKING", raising=False)
    text = LLMClient.describe_usage({
        "prompt_tokens": 3611,
        "prompt_cache_hit_tokens": 3456,
        "prompt_cache_miss_tokens": 155,
        "completion_tokens": 20,
        "total_tokens": 3631,
        "completion_tokens_details": {"reasoning_tokens": 0},
    })
    assert "缓存命中=3456" in text and "未命中=155" in text


@pytest.mark.parametrize("ending", ["length", "missing", "empty"])
async def test_stream_never_reports_truncated_or_empty_output_as_success(ending):
    chunks = [] if ending == "empty" else [{"choices": [{"delta": {"content": "未完成正文"}, "finish_reason": None}]}]
    if ending != "missing":
        chunks.append({"choices": [{"delta": {}, "finish_reason": "length" if ending == "length" else "stop"}]})
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    if ending != "missing":
        body += "data: [DONE]\n\n"
    client = LLMClient(api_key="test")
    await client.http_client.aclose()
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=body)))
    try:
        with pytest.raises(ValueError):
            _ = [chunk async for chunk in client.chat_stream([{"role": "user", "content": "写正文"}])]
    finally:
        await client.close()


async def test_analyzer_reads_chapter_ending_and_has_sufficient_budget():
    # 用 SimpleNamespace 而不是 AsyncMock()：后者会自动"长出" structured_json 属性，
    # 让用例意外走到结构化路径，测不到 json_object 这条回退路径。
    llm = SimpleNamespace(chat=AsyncMock())
    llm.chat.return_value = json.dumps({"hook": {}, "strand": {}, "ending": {}})
    analyzer = ChapterAnalyzer(llm)
    # 只隔离结构校验，验证真正发送给模型的章节边界。
    analyzer._validate_analysis = lambda result: None
    await analyzer.analyze("正文" * 3000 + "章末关键事件", "玄幻")
    kwargs = llm.chat.call_args.kwargs
    assert "章末关键事件" in kwargs["messages"][0]["content"]
    assert kwargs["max_tokens"] >= 4096


async def test_structured_json_uses_responses_api_contract():
    """结构化输出必须打到 /responses，并用它自己的字段（thinking 在该端点会被静默忽略）。"""
    requests = []

    def respond(request):
        requests.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"goal": "守城"}'}]}],
            "usage": {"input_tokens": 120, "output_tokens": 40, "input_tokens_details": {"cached_tokens": 96}},
        })

    client = LLMClient(api_key="test", model="deepseek-flash")
    await client.http_client.aclose()
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    try:
        result = await client.structured_json(
            instructions="你是章纲策划师",
            user_input="第7章上下文",
            schema={"type": "object", "properties": {"goal": {"type": "string"}}},
            schema_name="chapter_outline",
        )
    finally:
        await client.close()

    assert result == {"goal": "守城"}
    path, body = requests[0]
    assert path == "/responses"
    assert body["reasoning"] == {"effort": "none"}     # 该端点靠 reasoning 关思考
    assert "thinking" not in body                      # thinking 在 /responses 无效
    assert body["text"]["format"]["type"] == "json_schema"
    assert body["text"]["format"]["name"] == "chapter_outline"
    assert body["max_output_tokens"] == 1600


async def test_structured_json_reports_unavailable_for_fallback():
    """/responses 未开放时要给出可回退的信号，而不是把整条生成链路带崩。"""
    from app.llm.llm_client import StructuredOutputUnavailable

    client = LLMClient(api_key="test", model="deepseek-flash")
    await client.http_client.aclose()
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": {"message": "This response_format type is unavailable now"}})
    ))
    try:
        with pytest.raises(StructuredOutputUnavailable):
            await client.structured_json(instructions="i", user_input="u", schema={}, schema_name="s")
    finally:
        await client.close()


@pytest.mark.parametrize("payload", [
    {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": []},
    {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "不是JSON"}]}]},
])
async def test_structured_json_rejects_empty_or_invalid_output(payload):
    client = LLMClient(api_key="test", model="deepseek-flash")
    await client.http_client.aclose()
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)))
    try:
        with pytest.raises(ValueError):
            await client.structured_json(instructions="i", user_input="u", schema={}, schema_name="s")
    finally:
        await client.close()


async def test_insufficient_system_resource_is_retried():
    """服务端资源不足是抖动而非内容问题，重试一次应能拿到正常结果。"""
    calls = []

    def respond(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(200, json={
                "choices": [{"message": {"content": ""}, "finish_reason": "insufficient_system_resource"}],
                "usage": {},
            })
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "好"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })

    client = LLMClient(api_key="test", model="deepseek-flash")
    await client.http_client.aclose()
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    try:
        assert await client.chat([{"role": "user", "content": "说一个字"}], max_tokens=8) == "好"
    finally:
        await client.close()
    assert len(calls) == 2
