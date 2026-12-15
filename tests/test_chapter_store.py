"""正文存储层（ChapterStore）的不变量测试：真 SQLite + 真文件。

被替换掉的旧模型：正文就是一个 `chapter_NNNN.md`，谁都能 `open(path, "w")` 覆盖；
写一半崩了是半截正文，提交失败则磁盘与数据库不一致。

新模型的不变量（本文件逐条验收）：
1. **写一次落一份不可变版本文件** `versions/<chapter_id>/vNNNNNN.md`，
   `Chapter.file_path` 是"当前正文"的指针；
2. **已存在的版本文件永不被覆盖**（孤立文件只会让编号往后跳）；
3. **提交失败/写入失败时，当前正文一字不变**（快照测试文件里另有覆盖）；
4. 指针文件内容、最新版本记录、`word_count` 三者始终一致；
5. 正文只写在 `./projects/<pid>/chapters/` 下（曾经有兜底路径写进
   `data/projects/...`，那里没有任何读取入口，等于丢稿）。
"""
import os
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.word_count import count_words
from app.db import DatabaseManager
from app.db.models import Chapter as DBChapter, ChapterVersion, Project
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_store import ChapterStore
from app.tools.results import parse_receipt


@pytest.fixture
def workdir(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_store_", dir=base))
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


def _add_chapter(db, chapter_id="c1", number=1, *, file_path="", title=None, word_count=0):
    with db.get_session() as session:
        session.add(DBChapter(
            chapter_id=chapter_id, project_id="p", chapter_number=number,
            title=title or f"第{number}章", status="writing",
            word_count=word_count, file_path=file_path,
        ))


def _pointer(db, chapter_id="c1") -> str:
    with db.get_session() as session:
        return session.query(DBChapter).filter_by(chapter_id=chapter_id).first().file_path


def _meta(db, chapter_id="c1") -> SimpleNamespace:
    with db.get_session() as session:
        row = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
        return SimpleNamespace(word_count=row.word_count, file_path=row.file_path,
                              status=row.status, chapter_number=row.chapter_number)


def _versions(db, chapter_id="c1") -> list[tuple[int, str]]:
    with db.get_session() as session:
        return [
            (v.version_number, v.content or "")
            for v in session.query(ChapterVersion)
            .filter_by(chapter_id=chapter_id)
            .order_by(ChapterVersion.version_number)
            .all()
        ]


def _write(db, chapter_id: str, text: str, **kwargs) -> object:
    """在真实事务里写一次正文（提交由会话上下文负责）。"""
    with db.get_session() as session:
        chapter = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
        return ChapterStore.write(session, chapter, text, **kwargs)


def _assert_consistent(db, chapter_id="c1"):
    """核心不变量：指针文件、最新版本记录、word_count 三者一致。"""
    meta = _meta(db, chapter_id)
    pointer = Path(meta.file_path)
    assert pointer.exists(), f"指针指向的文件不存在: {pointer}"
    text = pointer.read_text(encoding="utf-8")
    versions = _versions(db, chapter_id)
    assert versions, "每次写入都必须留下版本记录"
    assert versions[-1][1] == text, "最新版本记录与指针文件内容不一致"
    assert meta.word_count == count_words(text), "字数与指针文件内容不一致"
    return text


def _generator(db):
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    gen._resolve_volume_id = AsyncMock(return_value=None)
    return gen


# ── 1. 一次写入 = 一份不可变版本文件 ──


async def test_first_write_creates_version_file_and_points_to_it(workdir):
    db = _db(workdir)
    try:
        _add_chapter(db, "c1", 1, title="第 1 章")
        outcome = _write(db, "c1", "# 第 1 章\n\n正文")

        assert outcome.version_number == 1
        expected = workdir / "projects" / "p" / "chapters" / "versions" / "c1" / "v000001.md"
        assert expected.exists(), f"版本文件没落在预期位置: {expected}"
        assert expected.read_text(encoding="utf-8") == "# 第 1 章\n\n正文"
        assert Path(_pointer(db, "c1")).resolve() == expected.resolve()
        assert _meta(db, "c1").word_count == count_words("正文")
        _assert_consistent(db, "c1")
    finally:
        db.close()


async def test_existing_version_file_is_never_overwritten(workdir):
    """孤立版本文件（上次提交失败留下的）只让编号往后跳，内容一个字节都不动。"""
    db = _db(workdir)
    try:
        _add_chapter(db, "c1", 1, title="第 1 章")
        version_dir = workdir / "projects" / "p" / "chapters" / "versions" / "c1"
        version_dir.mkdir(parents=True)
        orphan = version_dir / "v000001.md"
        orphan.write_text("孤儿版本：不属于任何记录", encoding="utf-8")

        outcome = _write(db, "c1", "# 第 1 章\n\n正文")

        assert outcome.version_number == 2, "占用的版本号必须跳过"
        assert orphan.read_text(encoding="utf-8") == "孤儿版本：不属于任何记录"
        assert not any(number == 1 for number, _c in _versions(db, "c1"))
        _assert_consistent(db, "c1")
    finally:
        db.close()


async def test_create_new_file_refuses_existing_target(workdir):
    """独占创建是"绝不覆盖"的底座：目标存在就必须失败。"""
    db = _db(workdir)
    try:
        target = workdir / "projects" / "p" / "chapters" / "versions" / "c1" / "v000001.md"
        ChapterStore._create_new_file(target, "第一份")
        with pytest.raises(FileExistsError):
            ChapterStore._create_new_file(target, "第二份")
        assert target.read_text(encoding="utf-8") == "第一份"
    finally:
        db.close()


# ── 迁移：旧布局 ──


async def test_legacy_file_is_copied_not_moved(workdir):
    db = _db(workdir)
    try:
        legacy_dir = workdir / "projects" / "p" / "chapters"
        legacy_dir.mkdir(parents=True)
        legacy = legacy_dir / "chapter_0002.md"
        legacy.write_text("旧布局正文", encoding="utf-8")
        _add_chapter(db, "c1", 2, title="第 2 章", file_path=str(legacy),
                     word_count=count_words("旧布局正文"))

        _write(db, "c1", "# 第 2 章\n\n新正文")

        assert legacy.exists() and legacy.read_text(encoding="utf-8") == "旧布局正文"
        assert [c for _n, c in _versions(db, "c1")] == ["旧布局正文", "# 第 2 章\n\n新正文"]
        _assert_consistent(db, "c1")
    finally:
        db.close()


async def test_legacy_missing_file_does_not_block_write(workdir):
    """旧布局文件已丢失（记录里本来也没正文）：直接写新版本，不假装迁移。"""
    db = _db(workdir)
    try:
        missing = workdir / "projects" / "p" / "chapters" / "chapter_0003.md"
        _add_chapter(db, "c1", 3, title="第 3 章", file_path=str(missing))

        outcome = _write(db, "c1", "# 第 3 章\n\n正文")

        assert outcome.migrated is False
        assert [c for _n, c in _versions(db, "c1")] == ["# 第 3 章\n\n正文"]
        assert not missing.exists(), "不该凭空在旧布局路径上创建文件"
        _assert_consistent(db, "c1")
    finally:
        db.close()


# ── 路径安全 ──


@pytest.mark.parametrize("bad", ["../evil", "a/b", "a\\b", "..", ""])
def test_unsafe_ids_are_rejected(bad):
    with pytest.raises(ValueError):
        ChapterStore.version_dir("p", bad)


# ── 4. 全链路一致性（生成器 → 指针 → 版本 → 字数）──


async def test_generator_flow_keeps_store_consistent(workdir):
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        _assert_consistent(db, "c1" if False else _chapter_id(db, 1))

        chapter_id = _chapter_id(db, 1)
        await gen.update_chapter(chapter_id, "第二版正文")
        assert _assert_consistent(db, chapter_id) == "# 第 1 章\n\n第二版正文"

        await gen.rollback_chapter("p", 1, reason="测试", version_number=1)
        assert _assert_consistent(db, chapter_id) == "# 第 1 章\n\n第一版正文"

        # 章号变了（重排）以后指针仍然有效：版本路径与章号无关
        await gen.reorder_chapters("p", [5])
        assert _assert_consistent(db, chapter_id) == "# 第 1 章\n\n第一版正文"
        assert _meta(db, chapter_id).chapter_number == 5
    finally:
        db.close()


def _chapter_id(db, number: int) -> str:
    with db.get_session() as session:
        return (
            session.query(DBChapter)
            .filter_by(project_id="p", chapter_number=number)
            .first()
            .chapter_id
        )


# ── 诊断链路：出场扫描必须走指针，且不能出会话后读 ORM 属性 ──


async def test_diagnostics_appearance_lookup_uses_pointer(workdir):
    """角色出场扫描（真实会话管理器）。

    旧实现在 `with get_session()` 之外遍历 ORM 对象读 `file_path`：会话出口提交后
    属性全部过期，于是抛 `DetachedInstanceError`，被上层 except 吞掉 → 整段诊断漏报。
    """
    from app.agents.diagnostics import StoryDiagnosticsAgent

    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "小明登场")
        await gen.upsert_chapter("p", 2, "第 2 章", "小红登场")
        await gen.upsert_chapter("p", 3, "第 3 章", "小明再次出现")

        agent = StoryDiagnosticsAgent(db_manager=db)
        assert agent._find_last_appearance("p", "小明", 1, 3) == 3
        assert agent._find_last_appearance("p", "小红", 1, 3) == 2
        # 从未出场：保持 first_ch（调用方据此判断"孤立角色"）
        assert agent._find_last_appearance("p", "没出现过的人", 1, 3) == 1
        # 只扫 first_ch..total_chapters 范围：第 1 章之后不再出现
        assert agent._find_last_appearance("p", "小明", 3, 3) == 3
    finally:
        db.close()


# ── 5. 正文只写在 ./projects 下 ──


async def test_save_chapter_tool_writes_under_projects_root(workdir):
    from app.tools.execute_tools import save_chapter
    from app.tools.query_tools import set_services

    db = _db(workdir)
    try:
        set_services({"chapter_generator": _generator(db)})
        text = await save_chapter.ainvoke({
            "project_id": "p", "chapter_number": 2, "title": "第 2 章", "content": "工具保存的正文",
        })
        assert "已保存" in text, text
        assert "失败" not in text, text
        assert (workdir / "projects" / "p" / "chapters" / "versions").exists()
        assert not (workdir / "data" / "projects").exists(), "写到了无人读取的 data/projects"
        assert _assert_consistent(db, _chapter_id(db, 2)) == "# 第 2 章\n\n工具保存的正文"
    finally:
        set_services({})
        db.close()


async def test_save_chapter_tool_without_generator_refuses_to_write(workdir):
    """没有生成器就不再"兜底写文件"：宁可直接失败，也不写到没人读的路径。"""
    from app.tools.execute_tools import save_chapter
    from app.tools.query_tools import set_services

    db = _db(workdir)
    try:
        set_services({})
        text = await save_chapter.ainvoke({
            "project_id": "p", "chapter_number": 9, "title": "第 9 章", "content": "不该被写",
        })
        receipt = parse_receipt(text)
        assert receipt is not None and receipt.status == "error", text
        assert not (workdir / "projects").exists()
        assert not (workdir / "data").exists()
    finally:
        db.close()


# ── 删除：记录与指针文件删除，版本历史保留（删错可找回）──


async def test_delete_keeps_version_history_for_recovery(workdir):
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "要删掉的正文")
        chapter_id = _chapter_id(db, 1)
        version_dir = workdir / "projects" / "p" / "chapters" / "versions" / chapter_id
        assert version_dir.exists()

        assert await gen.delete_chapter(chapter_id) is True

        # 章节记录与"当前正文"文件被删
        with db.get_session() as session:
            assert session.query(DBChapter).filter_by(chapter_id=chapter_id).first() is None
        # 版本历史仍在：这是"删错了还能找回"的唯一凭据（按 chapter_id 归档）
        assert [c for _n, c in _versions(db, chapter_id)] == ["# 第 1 章\n\n要删掉的正文"]
        assert version_dir.exists()
    finally:
        db.close()


async def test_delete_keeps_version_files_intact(workdir):
    """删除只删记录：版本文件（含"当前正文"那一份）必须完整留在磁盘上。

    Codex 2026-09 评审 P2：新布局下 `file_path` 就是一份版本文件，旧实现仍然
    `unlink()`，于是"最新版本"被删，和"版本历史保留、删错可找回"自相矛盾。
    """
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        chapter_id = _chapter_id(db, 1)
        await gen.update_chapter(chapter_id, "第二版正文")

        version_dir = workdir / "projects" / "p" / "chapters" / "versions" / chapter_id
        before = {p.name: p.read_text(encoding="utf-8") for p in version_dir.iterdir()}
        assert len(before) == 2, f"应有两份版本文件: {before}"

        assert await gen.delete_chapter(chapter_id) is True

        after = {p.name: p.read_text(encoding="utf-8") for p in version_dir.iterdir()}
        assert after == before, "删除章节不能动版本文件"
        assert "# 第 1 章\n\n第二版正文" in after.values()
        assert [(n, c) for n, c in _versions(db, chapter_id)] == [
            (1, "# 第 1 章\n\n第一版正文"), (2, "# 第 1 章\n\n第二版正文"),
        ], "版本记录也应保留（删错可从版本找回）"
    finally:
        db.close()


async def test_deleted_chapter_versions_are_not_mistaken_by_new_chapter(workdir):
    """同号新章节不能读到已删章节的版本（版本查询按 chapter_id，不按章号）。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "已删章节的正文")
        old_id = _chapter_id(db, 1)
        assert await gen.delete_chapter(old_id) is True

        await gen.upsert_chapter("p", 1, "第 1 章", "新章节的正文")
        new_id = _chapter_id(db, 1)
        assert new_id != old_id

        listed = await gen.list_versions("p", 1)
        assert [v["chars"] for v in listed] == [len("# 第 1 章\n\n新章节的正文")], \
            "list_versions 读到了已删章节的版本"
        versions = [c for _n, c in _versions(db, new_id)]
        assert versions == ["# 第 1 章\n\n新章节的正文"], "新章节读到了已删章节的版本"
        assert all("已删章节" not in c for c in versions)
    finally:
        db.close()
