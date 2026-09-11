"""编辑器内 AI 续写（FIM）的接口与客户端回归测试。"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.writing_assist_routes import CONTINUE_PREFIX_LIMIT, router
from app.llm.llm_client import LLMClient


def _app(llm):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/ai")
    if llm is not None:
        app.state.llm_client = llm
    return app


def test_continue_returns_continuation():
    llm = SimpleNamespace(fim_completion=AsyncMock(return_value="他抬手推开木门。"))
    with TestClient(_app(llm)) as client:
        response = client.post("/api/v1/ai/continue", json={"prefix": "墨笑站在门口。", "max_tokens": 100})

    assert response.status_code == 200
    assert response.json()["data"]["continuation"] == "他抬手推开木门。"
    assert llm.fim_completion.call_args.kwargs["prompt"] == "墨笑站在门口。"


def test_continue_only_sends_tail_of_long_text():
    """续写只需要最近的语境：前缀过长既贵又没必要。"""
    llm = SimpleNamespace(fim_completion=AsyncMock(return_value="继续"))
    long_prefix = "前" * 5000
    with TestClient(_app(llm)) as client:
        response = client.post("/api/v1/ai/continue", json={"prefix": long_prefix})

    assert response.status_code == 200
    assert len(llm.fim_completion.call_args.kwargs["prompt"]) == CONTINUE_PREFIX_LIMIT


def test_continue_requires_initialized_llm():
    with TestClient(_app(None)) as client:
        response = client.post("/api/v1/ai/continue", json={"prefix": "开头"})
    assert response.status_code == 503


def test_continue_rejects_empty_prefix():
    llm = SimpleNamespace(fim_completion=AsyncMock(return_value="x"))
    with TestClient(_app(llm)) as client:
        response = client.post("/api/v1/ai/continue", json={"prefix": ""})
    assert response.status_code == 422
    llm.fim_completion.assert_not_awaited()


def test_continue_reports_upstream_error():
    """上游 401/402/400 要让用户看到具体状态码，而不是笼统的 500。"""
    error = httpx.HTTPStatusError(
        "bad",
        request=httpx.Request("POST", "https://example.test/beta/completions"),
        response=httpx.Response(402, text="Insufficient Balance"),
    )
    llm = SimpleNamespace(fim_completion=AsyncMock(side_effect=error))
    with TestClient(_app(llm)) as client:
        response = client.post("/api/v1/ai/continue", json={"prefix": "开头"})

    assert response.status_code == 502
    assert "402" in response.json()["detail"]


async def test_fim_client_hits_beta_completions():
    calls = []

    def respond(request):
        calls.append((request.url.path, __import__("json").loads(request.content)))
        return httpx.Response(200, json={
            "choices": [{"text": "，他把刀收回鞘里。", "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 9, "total_tokens": 21},
        })

    client = LLMClient(api_key="test", model="deepseek-flash")
    await client.http_client.aclose()
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    try:
        text = await client.fim_completion(prompt="墨笑走进森林", max_tokens=256)
    finally:
        await client.close()

    assert text == "，他把刀收回鞘里。"
    path, body = calls[0]
    assert path == "/beta/completions"          # FIM 不在 /chat/completions
    assert body["prompt"] == "墨笑走进森林"
    assert body["max_tokens"] == 256
    assert "suffix" not in body                  # 没给后缀时不应发送该字段
    assert "thinking" not in body                # FIM 不支持思考模式


async def test_fim_client_rejects_empty_prefix():
    client = LLMClient(api_key="test", model="deepseek-flash")
    try:
        with pytest.raises(ValueError):
            await client.fim_completion(prompt="   ")
    finally:
        await client.close()


def test_context_mode_uses_project_constraints(monkeypatch):
    """带设定续写必须把总纲/世界设定交给模型，并走 chat 而不是 FIM。"""
    from app.api import writing_assist_routes as routes

    monkeypatch.setattr(
        "app.services.writing_context.load_project_constraints",
        lambda db, project_id: "核心冲突: 墨笑必须在契约限制下保护森林入口。禁止使用普通技能。",
    )
    llm = SimpleNamespace(
        chat=AsyncMock(return_value="墨笑握紧了拳头。"),
        fim_completion=AsyncMock(side_effect=AssertionError("带设定模式不应走 FIM")),
    )
    app = _app(llm)
    app.state.db = object()
    with TestClient(app) as client:
        response = client.post("/api/v1/ai/continue", json={
            "prefix": "墨笑站在界石前。",
            "project_id": "p",
            "use_context": True,
        })

    assert response.status_code == 200
    assert response.json()["data"]["continuation"] == "墨笑握紧了拳头。"
    assert response.json()["data"]["mode"] == "context"
    prompt = llm.chat.call_args.kwargs["messages"][0]["content"]
    assert "禁止使用普通技能" in prompt          # 设定进提示词
    assert "墨笑站在界石前。" in prompt
    llm.fim_completion.assert_not_awaited()


def test_context_mode_requires_project_id():
    llm = SimpleNamespace(chat=AsyncMock(), fim_completion=AsyncMock())
    with TestClient(_app(llm)) as client:
        response = client.post("/api/v1/ai/continue", json={"prefix": "开头", "use_context": True})
    assert response.status_code == 422
    llm.chat.assert_not_awaited()


def test_context_mode_degrades_when_constraints_unavailable(monkeypatch):
    """设定读取失败不能让续写不可用：退化为"按上文续写"并照常返回。"""
    from app.api import writing_assist_routes as routes

    def boom(db, project_id):
        raise RuntimeError("数据库不可用")

    monkeypatch.setattr("app.services.writing_context.load_project_constraints", boom)
    llm = SimpleNamespace(chat=AsyncMock(return_value="他抬头看向树冠。"), fim_completion=AsyncMock())
    app = _app(llm)
    app.state.db = object()
    with TestClient(app) as client:
        response = client.post("/api/v1/ai/continue", json={
            "prefix": "风停了。", "project_id": "p", "use_context": True,
        })

    assert response.status_code == 200
    assert response.json()["data"]["continuation"] == "他抬头看向树冠。"
    assert "暂无设定" in llm.chat.call_args.kwargs["messages"][0]["content"]
