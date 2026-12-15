"""接口级回归：编辑器旧稿不能覆盖 AI 已保存的新稿（Codex 2026-09 P1）。

复现路径（真实路由 + 真 SQLite + 真文件 + ASGI 传输层）：
```
编辑器 GET → 旧稿 + revision=r0
AI 保存新稿（正文已变、revision=r1）
编辑器 PUT 旧稿 + expected_revision=r0   ← 旧实现返回 200，正文被打回旧稿
```
两个缺陷叠加才会出现这个结果：
1. `UpdateChapterRequest` 没有 `expected_revision` 字段，客户端传了也被 pydantic 丢掉；
2. 存储层的事务内 CAS 比较的是**保存请求开始时**的指针（那时已经是 AI 的新稿了），
   管不到"用户读稿 → AI 保存 → 用户保存"这整段编辑过程。

修好后：PUT 必须 **409** 且一个字节都不写；重新读取拿到新基准后才能保存成功。
"""
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api import chapter_routes
from app.core.read_budget import chapter_revision
from app.db import DatabaseManager
from app.db.models import Chapter as DBChapter, Project
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_store import ChapterStore

PREFIX = "/api/v1/projects"
ROUTER_PREFIX = f"{PREFIX}/{{project_id}}/chapters"


@pytest.fixture
def workdir(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_revision_api_", dir=base))
    try:
        yield path
    finally:
        os.chdir(base.parent)
        shutil.rmtree(path, ignore_errors=True)


def _setup(workdir):
    """真路由 + 真库 + 真生成器（挂载方式与 main.py 一致）。"""
    os.chdir(workdir)
    db = DatabaseManager(str(workdir / "storycraft.db"))
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
        session.add(DBChapter(
            chapter_id="c1", project_id="p", chapter_number=1, title="第 1 章",
            status="writing", word_count=0, file_path="",
        ))

    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    gen._resolve_volume_id = AsyncMock(return_value=None)

    app = FastAPI()
    app.state.chapter_generator = gen
    # main.py: include_router(chapter_routes.router, prefix="/api/v1/projects/{project_id}/chapters")
    app.include_router(chapter_routes.router, prefix=ROUTER_PREFIX)
    return db, gen, app


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def _content(db, chapter_id="c1") -> str:
    with db.get_session() as session:
        row = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
        return ChapterStore.read_text(row.file_path)


async def test_editor_stale_draft_cannot_overwrite_ai_draft(workdir):
    """核心回归：旧稿 + 过期基准 → 409，正文保持 AI 的新稿。"""
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            # 1) AI 先写一版（编辑器还没打开）
            await gen.update_chapter("c1", "第一版：编辑器看到的原稿")

            # 2) 编辑器读取：正文 + 基准指纹
            got = await client.get(f"{PREFIX}/p/chapters/1")
            assert got.status_code == 200, got.text
            editor_body = got.json()["data"]
            old_revision = editor_body["revision"]
            assert old_revision, "读取接口必须返回 revision，否则编辑器无从携带基准"
            assert editor_body["content"] == "# 第 1 章\n\n第一版：编辑器看到的原稿"

            # 3) 编辑器打开期间，AI 保存了新稿
            await gen.update_chapter("c1", "第二版：AI 写的新稿")
            assert "AI 写的新稿" in _content(db)

            # 4) 编辑器提交旧稿 + 过期基准 → 必须被拒绝
            stale = await client.put(
                f"{PREFIX}/p/chapters/1",
                json={"content": "第一版：编辑器看到的原稿", "expected_revision": old_revision},
            )
            assert stale.status_code == 409, f"旧稿被接受了: {stale.status_code} {stale.text}"
            detail = stale.json()["detail"]
            assert "过期" in detail or "已被修改" in detail
            assert "AI 写的新稿" in _content(db), "AI 的新稿被旧稿覆盖了"

            # 5) 重新读取 → 新基准 → 保存成功，响应回带更新的基准
            fresh = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            assert fresh["revision"] != old_revision
            ok = await client.put(
                f"{PREFIX}/p/chapters/1",
                json={"content": "编辑器确认后的稿子", "expected_revision": fresh["revision"]},
            )
            assert ok.status_code == 200, ok.text
            assert "编辑器确认后的稿子" in _content(db)
            new_revision = ok.json()["data"]["revision"]
            assert new_revision and new_revision != fresh["revision"]

            # 6) 用保存响应回带的基准继续保存，不必重新读取
            again = await client.put(
                f"{PREFIX}/p/chapters/1",
                json={"content": "编辑器又改了一句", "expected_revision": new_revision},
            )
            assert again.status_code == 200, again.text
            assert "编辑器又改了一句" in _content(db)
    finally:
        db.close()


async def test_save_without_revision_still_works(workdir):
    """不带基准的旧客户端仍能保存（向后兼容），只是拿不到过期保护。"""
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            resp = await client.put(f"{PREFIX}/p/chapters/1", json={"content": "无基准保存"})
            assert resp.status_code == 200, resp.text
            assert "无基准保存" in _content(db)
            assert resp.json()["data"]["revision"], "响应应回带新的基准指纹"
    finally:
        db.close()


async def test_read_response_revision_matches_content(workdir):
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            await gen.update_chapter("c1", "内容")
            data = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            assert data["revision"] == chapter_revision(data["content"])
            assert data["revision"] == chapter_revision(_content(db))
    finally:
        db.close()


async def test_save_after_reorder_does_not_write_to_another_chapter(workdir):
    """排队 3 秒后才执行的保存，必须被"稳定 ID 对不上"拦下（Codex 2026-09 P1）。

    章号会被重排改变，而版本指纹是**内容哈希、不绑定章节身份**：
    两章内容相同时指纹校验也放行，于是"给 A 打的草稿"会写进 B。
    所以目标必须带上读取时的 chapter_id，由后端校验章号与 ID 的对应关系。
    """
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            # 两章内容**逐字符相同**（含标题行）→ 版本指纹相同，
            # 这正是"指纹挡不住写错对象"的前提
            await gen.update_chapter("c1", "一样的正文", title="同名")
            await gen.upsert_chapter("p", 2, "同名", "一样的正文")
            first = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            second = (await client.get(f"{PREFIX}/p/chapters/2")).json()["data"]
            assert first["content"] == second["content"]
            assert first["revision"] == second["revision"], "前提：两章内容相同，指纹相同"

            # 编辑器读到第 1 章（c1）后排队保存；期间章节被重排：现在第 1 章是 c2
            await gen.reorder_chapters("p", [2, 1])
            number_one = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            assert number_one["chapter_id"] == second["chapter_id"]

            resp = await client.put(f"{PREFIX}/p/chapters/1", json={
                "content": "编辑器在 A 上打的草稿",
                "chapter_id": first["chapter_id"],
                "expected_revision": first["revision"],
            })

            assert resp.status_code == 409, f"写进了别人的章: {resp.status_code} {resp.text}"
            assert "顺序已变化" in resp.json()["detail"]
            assert "草稿" not in _content(db, second["chapter_id"]), "A 的草稿被写到了 B"
            assert _content(db, second["chapter_id"]) == "# 同名\n\n一样的正文"
    finally:
        db.close()


async def test_matching_chapter_id_still_saves(workdir):
    """章号与 ID 对得上时正常保存（校验不能变成"保存永远失败"）。"""
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            await gen.update_chapter("c1", "第一版")
            data = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            resp = await client.put(f"{PREFIX}/p/chapters/1", json={
                "content": "第二版",
                "chapter_id": data["chapter_id"],
                "expected_revision": data["revision"],
            })
            assert resp.status_code == 200, resp.text
            assert "第二版" in _content(db)
    finally:
        db.close()


# ── 按 ID 的入口（另一条路径，协议必须一致）──


async def test_id_route_accepts_revision_and_outline(workdir):
    """`PUT /chapters/id/{id}` 以前丢掉 expected_revision 与 chapter_outline（Codex 2026-09 P2 #9）。

    表现：旧稿照样覆盖新稿；只改章纲返回成功却什么都没存。
    """
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            await gen.update_chapter("c1", "第一版")
            first = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            await gen.update_chapter("c1", "AI 的第二版")

            stale = await client.put(f"{PREFIX}/p/chapters/id/c1", json={
                "content": "旧稿",
                "expected_revision": first["revision"],
            })
            assert stale.status_code == 409, f"ID 入口把 revision 丢了: {stale.text}"
            assert "AI 的第二版" in _content(db)

            fresh = (await client.get(f"{PREFIX}/p/chapters/id/c1")).json()["data"]
            ok = await client.put(f"{PREFIX}/p/chapters/id/c1", json={
                "chapter_outline": "只改章纲",
                "expected_revision": fresh["revision"],
            })
            assert ok.status_code == 200, ok.text
            after = (await client.get(f"{PREFIX}/p/chapters/id/c1")).json()["data"]
            assert after["chapter_outline"] == "只改章纲", "章纲字段被丢掉了"
            assert "AI 的第二版" in _content(db), "只改章纲不该动正文"
    finally:
        db.close()


async def test_id_routes_check_project_ownership(workdir):
    """URL 里是 A 项目、ID 属于 B 项目时必须 404（旧实现没接 project_id）。"""
    db, gen, app = _setup(workdir)
    try:
        with db.get_session() as session:
            session.add(Project(project_id="other", user_id="u", title="另一个项目",
                                status="active", config={}))
        async with _client(app) as client:
            other = await gen.upsert_chapter("other", 1, "第 1 章", "别人的正文")
            got = await client.get(f"{PREFIX}/p/chapters/id/{other}")
            assert got.status_code == 404, f"跨项目读到了别人的章节: {got.text}"
            put = await client.put(f"{PREFIX}/p/chapters/id/{other}", json={"content": "改别人的"})
            assert put.status_code == 404, f"跨项目改到了别人的章节: {put.text}"
            assert "别人的正文" in _content(db, other)
    finally:
        db.close()


# ── 清空正文（显式提交空串）──


async def test_explicit_empty_content_clears_chapter(workdir):
    """明确提交空串要真的清空；字段缺失才是"不动正文"（Codex 2026-09 P2 #11）。"""
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            await gen.update_chapter("c1", "要被清空的正文")

            only_title = await client.put(f"{PREFIX}/p/chapters/1", json={"title": "只改标题"})
            assert only_title.status_code == 200, only_title.text
            assert "要被清空的正文" in _content(db), "没提交 content 却把正文动了"

            cleared = await client.put(f"{PREFIX}/p/chapters/1", json={"content": ""})
            assert cleared.status_code == 200, cleared.text
            with db.get_session() as session:
                row = session.query(DBChapter).filter_by(chapter_id="c1").first()
                word_count = row.word_count
            assert "要被清空的正文" not in _content(db), "清空是假成功"
            assert word_count == 0
    finally:
        db.close()


# ── 章纲的独立基准（正文指纹管不到章纲）──


async def test_stale_outline_revision_is_rejected(workdir):
    """AI 改了章纲、正文没动时，编辑器拿旧章纲保存必须 409（2026-09 评审遗留项）。

    正文指纹只看正文文件：章纲变了它一点不变，所以章纲必须有自己的指纹，
    否则"编辑器旧章纲覆盖 AI 新章纲"照样发生。
    """
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            await gen.update_chapter("c1", "正文", chapter_outline="编辑器看到的旧章纲")
            seen = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            assert seen["outline_revision"], "读取接口必须返回章纲指纹"

            # AI 生成新章纲（正文一字未动）
            await gen.update_chapter("c1", "", chapter_outline="AI 新生成的章纲")

            stale = await client.put(f"{PREFIX}/p/chapters/1", json={
                "chapter_outline": "编辑器看到的旧章纲",
                "expected_outline_revision": seen["outline_revision"],
            })
            assert stale.status_code == 409, f"旧章纲覆盖了 AI 的: {stale.text}"
            assert "章纲已被修改" in stale.json()["detail"]
            after = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            assert after["chapter_outline"] == "AI 新生成的章纲"

            # 重新读取拿到新指纹 → 保存成功，并且响应回带更新的指纹
            fresh = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            assert fresh["outline_revision"] != seen["outline_revision"]
            ok = await client.put(f"{PREFIX}/p/chapters/1", json={
                "chapter_outline": "编辑器确认后的章纲",
                "expected_outline_revision": fresh["outline_revision"],
            })
            assert ok.status_code == 200, ok.text
            assert ok.json()["data"]["outline_revision"] != fresh["outline_revision"]
            after2 = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            assert after2["chapter_outline"] == "编辑器确认后的章纲"
    finally:
        db.close()


async def test_content_save_is_not_blocked_by_outline_revision(workdir):
    """只改正文（没提交 chapter_outline）时，不该被章纲指纹挡住。"""
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            await gen.update_chapter("c1", "第一版", chapter_outline="章纲 A")
            seen = (await client.get(f"{PREFIX}/p/chapters/1")).json()["data"]
            await gen.update_chapter("c1", "", chapter_outline="章纲 B")   # 章纲被改，指纹过期

            ok = await client.put(f"{PREFIX}/p/chapters/1", json={
                "content": "第二版正文",
                "expected_revision": seen["revision"],
                "expected_outline_revision": seen["outline_revision"],   # 过期，但本次不改章纲
            })
            assert ok.status_code == 200, f"只改正文被章纲指纹挡住: {ok.text}"
            assert "第二版正文" in _content(db)
    finally:
        db.close()
