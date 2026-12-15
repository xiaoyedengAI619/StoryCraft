"""并发写入的指针切换必须是**比较并交换（CAS）**，不能是直接赋值。

复现（Codex 2026-09 评审 P1，真实 SQLite 双会话）：
```
A、B 读到同一基准（都指向 v1）
B 先提交（指针 → v2）
A 后提交（基于 v1 的旧结果）→ 直接赋值会把指针改回 A 的版本
```
两个提交都"成功"，于是当前正文被旧结果静默覆盖，而且当前正文与最新版本号不一致。

不变量：**基于旧基准的写入必须失败并报冲突**，当前指针只能被"看到最新状态的那次提交"推进。
"""
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.db import DatabaseManager
from app.db.models import Chapter as DBChapter, Project
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_store import ChapterStore, ConcurrentWriteConflict


@pytest.fixture
def workdir(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_conflict_", dir=base))
    try:
        yield path
    finally:
        os.chdir(base.parent)
        shutil.rmtree(path, ignore_errors=True)


def _db(workdir) -> DatabaseManager:
    os.chdir(workdir)
    db = DatabaseManager(str(workdir / "storycraft.db"))
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
    return db


def _generator(db):
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    gen._resolve_volume_id = AsyncMock(return_value=None)
    return gen


def _add_chapter(db, chapter_id="c1", number=1, *, title=None, status="writing",
                 file_path="", word_count=0):
    with db.get_session() as session:
        session.add(DBChapter(
            chapter_id=chapter_id, project_id="p", chapter_number=number,
            title=title or f"第{number}章", status=status, word_count=word_count,
            file_path=file_path,
        ))


def _pointer(db, chapter_id="c1") -> str:
    with db.get_session() as session:
        return session.query(DBChapter).filter_by(chapter_id=chapter_id).first().file_path


def _content(db, chapter_id="c1") -> str:
    return ChapterStore.read_text(_pointer(db, chapter_id))


def _newest_version(db, chapter_id="c1"):
    from app.db.models import ChapterVersion

    with db.get_session() as session:
        rows = (
            session.query(ChapterVersion)
            .filter_by(chapter_id=chapter_id)
            .order_by(ChapterVersion.version_number.desc())
            .all()
        )
        return (rows[0].version_number, rows[0].content or "") if rows else (None, "")


async def test_stale_base_write_is_rejected_not_silently_applied(workdir):
    """B 基于旧基准写入、A 先提交 → B 必须报冲突，指针保持 A 的结果。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        _add_chapter(db, "c1", 1, title="第 1 章")
        await gen.update_chapter("c1", "第一版正文")
        base_path = _pointer(db, "c1")

        # B 先读基准（此时指针 = base_path），但不提交
        session_b = db.get_session_direct()
        try:
            chapter_b = session_b.query(DBChapter).filter_by(chapter_id="c1").first()
            assert chapter_b.file_path == base_path

            # A 基于同一基准写入并提交
            await gen.update_chapter("c1", "A 的第二版正文")
            a_path = _pointer(db, "c1")
            assert a_path != base_path

            # B 现在才提交自己的结果 —— 必须被拒绝
            with pytest.raises(ConcurrentWriteConflict):
                ChapterStore.write(session_b, chapter_b, "# 第 1 章\n\nB 的第二版正文")
        finally:
            session_b.rollback()
            session_b.close()

        assert _pointer(db, "c1") == a_path, "旧结果覆盖了 A 已提交的指针"
        assert _content(db, "c1") == "# 第 1 章\n\nA 的第二版正文"
        number, content = _newest_version(db, "c1")
        assert content == _content(db, "c1"), "当前正文与最新版本不一致"
    finally:
        db.close()


async def test_fresh_base_write_still_succeeds(workdir):
    """读到最新状态再写（正常串行）不受影响。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        _add_chapter(db, "c1", 1, title="第 1 章")
        await gen.update_chapter("c1", "第一版")
        await gen.update_chapter("c1", "第二版")
        assert _content(db, "c1") == "# 第 1 章\n\n第二版"
        assert _newest_version(db, "c1")[1] == _content(db, "c1")
    finally:
        db.close()


@pytest.mark.parametrize("outline", [None, "旧章纲", {"goal": "旧目标"}])
async def test_outline_compare_and_swap_rejects_concurrent_update(workdir, monkeypatch, outline):
    from app.core.read_budget import outline_revision
    from app.services import chapter_generator as module
    db = _db(workdir)
    try:
        gen = _generator(db)
        _add_chapter(db)
        with db.get_session() as s:
            s.query(DBChapter).filter_by(chapter_id="c1").first().chapter_outline = outline
        base = outline_revision(outline)
        changed = False

        def interleave(value):
            nonlocal changed
            revision = outline_revision(value)
            if not changed:
                changed = True
                with db.get_session() as other:
                    other.query(DBChapter).filter_by(chapter_id="c1").first().chapter_outline = "并发新章纲"
            return revision

        monkeypatch.setattr(module, "outline_revision", interleave)
        with pytest.raises(ConcurrentWriteConflict):
            await gen.update_chapter("c1", "", chapter_outline="迟到的旧章纲修改", expected_outline_revision=base)
        with db.get_session() as s:
            assert s.query(DBChapter).filter_by(chapter_id="c1").first().chapter_outline == "并发新章纲"
    finally:
        db.close()


async def test_conflict_reports_current_pointer(workdir):
    """冲突信息要能告诉调用方"现在是谁"，否则用户无从判断该不该重做。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        _add_chapter(db, "c1", 1, title="第 1 章")
        await gen.update_chapter("c1", "第一版正文")

        session_b = db.get_session_direct()
        try:
            chapter_b = session_b.query(DBChapter).filter_by(chapter_id="c1").first()
            await gen.update_chapter("c1", "别人写的新正文")
            with pytest.raises(ConcurrentWriteConflict) as exc:
                ChapterStore.write(session_b, chapter_b, "# 第 1 章\n\n过期的写入")
            message = str(exc.value)
            assert "已被" in message or "冲突" in message
            assert exc.value.expected_path and exc.value.current_path
            assert exc.value.expected_path != exc.value.current_path
        finally:
            session_b.rollback()
            session_b.close()
    finally:
        db.close()
