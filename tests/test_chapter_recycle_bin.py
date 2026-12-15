"""回收站：删除只删记录（正文与版本保留），所以"删错了"必须能正式恢复。

不变量：
1. 删掉的章节出现在回收站里，且能列出它的最新内容长度；
2. 恢复后**内容逐字符相同**、复用原 chapter_id（版本链不断）、指针指向真实文件；
3. 恢复走的还是统一写入层（新版本 + 指针切换），所以恢复出来的章节照样能回退/对比；
4. 章号被占用时明确报错，不覆盖别的章节。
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
from app.db import DatabaseManager
from app.db.models import Chapter as DBChapter, Project
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_store import ChapterStore

PREFIX = "/api/v1/projects"


@pytest.fixture
def workdir(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_recycle_", dir=base))
    try:
        yield path
    finally:
        os.chdir(base.parent)
        shutil.rmtree(path, ignore_errors=True)


def _setup(workdir):
    os.chdir(workdir)
    db = DatabaseManager(str(workdir / "storycraft.db"))
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))

    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    gen._resolve_volume_id = AsyncMock(return_value=None)

    app = FastAPI()
    app.state.chapter_generator = gen
    app.include_router(chapter_routes.router, prefix=f"{PREFIX}/{{project_id}}/chapters")
    return db, gen, app


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def _content(db, chapter_id: str) -> str:
    with db.get_session() as session:
        row = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
        return ChapterStore.read_text(row.file_path) if row else ""


async def test_restore_outline_without_body(workdir):
    db, gen, _ = _setup(workdir)
    try:
        with db.get_session() as s:
            s.add(DBChapter(project_id="p", chapter_id="only", chapter_number=1,
                            title="未写", status="draft", chapter_outline={"goal":"出海"}))
        await gen.delete_chapter("only")
        assert (await gen.list_deleted_chapters("p"))[0]["title"] == "未写"
        await gen.restore_chapter("p", "only")
        assert (await gen.get_chapter_by_number("p", 1))["chapter_outline"] == {"goal":"出海"}
    finally:
        db.close()


async def test_deleted_chapter_can_be_listed_and_restored(workdir):
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            chapter_id = await gen.upsert_chapter("p", 2, "第 2 章", "不能丢的正文")
            original = _content(db, chapter_id)
            assert original == "# 第 2 章\n\n不能丢的正文"

            assert await gen.delete_chapter(chapter_id) is True
            with db.get_session() as session:
                assert session.query(DBChapter).filter_by(chapter_id=chapter_id).first() is None

            # 1. 出现在回收站
            listed = await client.get(f"{PREFIX}/p/chapters/deleted")
            assert listed.status_code == 200, listed.text
            items = listed.json()["data"]["chapters"]
            assert [c["chapter_id"] for c in items] == [chapter_id]
            assert items[0]["word_count"] == len("不能丢的正文")
            assert items[0]["title"] == "第 2 章"

            # 2. 恢复（放回原来那一章号）
            restored = await client.post(f"{PREFIX}/p/chapters/restore", json={"chapter_id": chapter_id})
            assert restored.status_code == 200, restored.text
            data = restored.json()["data"]
            assert data["chapter_id"] == chapter_id          # 复用 ID：版本链不断
            assert data["chapter_number"] == 2               # 回到删除前的章号
            assert data["word_count"] == len("不能丢的正文")

            # 3. 内容逐字符相同，指针指向真实文件
            assert _content(db, chapter_id) == original
            with db.get_session() as session:
                row = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
                assert Path(row.file_path).exists()
                assert ChapterStore.is_managed(row.file_path, chapter_id)

            # 4. 恢复后照样能回退（版本链完整）
            versions = await gen.list_versions("p", 2)
            assert len(versions) >= 2, f"版本链应包含删除前的历史: {versions}"

            # 5. 回收站里不再有它
            listed2 = (await client.get(f"{PREFIX}/p/chapters/deleted")).json()["data"]["chapters"]
            assert listed2 == []
    finally:
        db.close()


async def test_restore_refuses_occupied_number(workdir):
    """指定了已被占用的章号 → 明确报错，不覆盖别人。"""
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            deleted = await gen.upsert_chapter("p", 1, "第 1 章", "被删的正文")
            await gen.delete_chapter(deleted)
            await gen.upsert_chapter("p", 5, "第 5 章", "别人的正文")   # 5 被占用

            resp = await client.post(
                f"{PREFIX}/p/chapters/restore",
                json={"chapter_id": deleted, "chapter_number": 5},
            )
            assert resp.status_code == 400, resp.text
            assert "已经被占用" in resp.json()["detail"]
            # 别人的正文没被动
            other = await gen.get_chapter_by_number("p", 5)
            assert _content(db, other["chapter_id"]) == "# 第 5 章\n\n别人的正文"
    finally:
        db.close()


async def test_restore_rejects_live_or_unknown_chapter(workdir):
    db, gen, app = _setup(workdir)
    try:
        async with _client(app) as client:
            live = await gen.upsert_chapter("p", 1, "第 1 章", "还在的正文")
            still_here = await client.post(f"{PREFIX}/p/chapters/restore", json={"chapter_id": live})
            assert still_here.status_code == 400
            assert "不需要恢复" in still_here.json()["detail"]

            unknown = await client.post(f"{PREFIX}/p/chapters/restore", json={"chapter_id": "chapter_nope"})
            assert unknown.status_code == 400
            assert "找不到" in unknown.json()["detail"]
    finally:
        db.close()
