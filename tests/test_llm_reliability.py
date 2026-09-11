"""通过本地 HTTP 响应复现输出耗尽和流中断，不调用真实模型。"""
import json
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
    llm = AsyncMock()
    llm.chat.return_value = json.dumps({"hook": {}, "strand": {}, "ending": {}})
    analyzer = ChapterAnalyzer(llm)
    # 只隔离结构校验，验证真正发送给模型的章节边界。
    analyzer._validate_analysis = lambda result: None
    await analyzer.analyze("正文" * 3000 + "章末关键事件", "玄幻")
    kwargs = llm.chat.call_args.kwargs
    assert "章末关键事件" in kwargs["messages"][0]["content"]
    assert kwargs["max_tokens"] >= 4096
