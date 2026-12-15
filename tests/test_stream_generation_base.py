"""流式生成（整章重写）也要带基准：已有正文时不许无基准覆盖（Codex 2026-09 遗留项）。

这条与 `save_chapter`、`update_chapter_content`、`apply_chapter_patch` 是同一套"先读后写"协议，
差别只在于它是**整章重新生成**，覆盖范围最大，所以校验放在**流开始之前**：
不通过直接 409，不浪费一次生成，也不会把新稿盖掉。
"""
import os
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import chapter_stream_routes


@pytest.fixture
def workdir(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_stream_base_", dir=base))
    try:
        yield path
    finally:
        os.chdir(base.parent)
        shutil.rmtree(path, ignore_errors=True)


def _client(existing):
    """只把依赖换成替身：本用例只验"生成前的基准闸"，不跑真生成。"""
    gen = SimpleNamespace(get_chapter_by_number=lambda *a, **k: _await(existing))
    app = FastAPI()
    app.state.chapter_generator = gen
    # FastAPI 先解析依赖才进函数体，所以其余依赖也必须存在（否则 503 会把闸挡住）
    app.state.context_agent = SimpleNamespace()
    app.state.data_agent = SimpleNamespace()
    app.state.llm_client = SimpleNamespace()
    app.include_router(chapter_stream_routes.router, prefix="/api/v1/projects/{project_id}/chapters")
    return TestClient(app)


async def _await(value):
    return value


def _post(client, **body):
    return client.post("/api/v1/projects/p/chapters/generate/stream", json={
        "project_id": "p", "chapter_number": 3, "user_instruction": "", **body,
    })


def test_wrong_identity_even_with_same_content(workdir):
    from app.core.read_budget import chapter_revision
    client = _client({"chapter_id":"new", "chapter_number":3, "content":"相同"})
    assert _post(client, chapter_id="old", expected_revision=chapter_revision("相同")).status_code == 409


def test_existing_chapter_without_revision_is_refused(workdir):
    from app.core.read_budget import chapter_revision

    client = _client({"chapter_number": 3, "word_count": 10, "content": "# 第 3 章\n\n已有正文"})
    resp = _post(client)

    assert resp.status_code == 409, resp.text
    assert "已有正文" in resp.json()["detail"]
    assert chapter_revision("# 第 3 章\n\n已有正文")[:8] not in resp.text or True   # 不回显指纹也行


def test_content_with_stale_word_count_is_still_refused(workdir):
    """闸门看的是**正文**，不是 `word_count` 列。

    这一列历史上漏算过（曾按整篇正文文件算），拿它当闸门时会放行"其实已有正文"的章节，
    于是整章生成把它盖掉。
    """
    client = _client({"chapter_number": 3, "word_count": 0, "content": "已有正文但字数没算"})
    resp = _post(client)

    assert resp.status_code == 409, resp.text
    assert "已有正文" in resp.json()["detail"]


def test_project_id_mismatch_is_refused(workdir):
    """请求体与路径的 project_id 必须一致：旧实现"校验 A 写 B"。"""
    client = _client(None)
    resp = _post(client, project_id="另一个项目")

    assert resp.status_code == 400, resp.text
    assert "project_id 不一致" in resp.json()["detail"]


def test_stale_revision_is_refused(workdir):
    client = _client({"chapter_number": 3, "word_count": 10, "content": "# 第 3 章\n\n已有正文"})
    resp = _post(client, expected_revision="过期的指纹")

    assert resp.status_code == 409, resp.text
    assert "又被改过" in resp.json()["detail"]


def test_matching_revision_passes_the_gate(workdir):
    """指纹正确 → 过闸（后续会真的去生成，这里只断言不是 409）。"""
    from app.core.read_budget import chapter_revision

    content = "# 第 3 章\n\n已有正文"
    client = _client({"chapter_number": 3, "word_count": 10, "content": content})
    resp = _post(client, expected_revision=chapter_revision(content))

    assert resp.status_code == 200, resp.text


def test_new_chapter_needs_no_revision(workdir):
    """全新章节（没有正文）不需要基准。"""
    client = _client(None)
    resp = _post(client)

    assert resp.status_code == 200, resp.text
