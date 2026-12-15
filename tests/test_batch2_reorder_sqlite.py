"""批次 2：章节重排的**真实 SQLite + 真实文件**集成测试。

为什么必须用真库：上一版用假 session 写测试，假 `commit()` 不校验唯一约束、
假 `rollback()` 也不让 ORM 属性过期，正好掩盖了两个真实缺陷：
- 两阶段改号没有 flush → 最终只提交目标号，`[1,2] → [2,1]` 仍然撞唯一约束；
- 回退时读 `chapter.file_path`（rollback 后已过期）→ 去搬错文件，两章正文互换。

验收不变量：**提交失败后，每个 chapter_id 对应的正文内容完全不变。**
"""
import shutil
import tempfile
from pathlib import Path

import pytest

from app.db import DatabaseManager
from app.db.models import Chapter as DBChapter, ChapterVersion, Project
from app.services.chapter_generator import ChapterGenerator


@pytest.fixture
def workdir():
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_reorder_it_", dir=base))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _make_project(workdir, contents: dict[int, str]):
    """真库 + 真文件：返回 (db, generator, {chapter_id: (number, file_path, content)})"""
    db = DatabaseManager(str(workdir / "storycraft.db"))
    chapters_dir = workdir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    rows = {}
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
        for number, content in contents.items():
            cid = f"c{number}"
            path = chapters_dir / f"chapter_{number:04d}.md"
            path.write_text(content, encoding="utf-8")
            session.add(DBChapter(
                chapter_id=cid, project_id="p", chapter_number=number,
                title=f"第 {number} 章", status="completed", word_count=len(content),
                file_path=str(path),
            ))
            session.add(ChapterVersion(
                version_id=f"ver_{cid}", chapter_id=cid, project_id="p",
                chapter_number=number, version_number=1, content=content,
                word_count=len(content), change_summary="快照",
            ))
            rows[cid] = (number, path, content)
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    return db, gen, rows


def _content_by_chapter_id(db, rows) -> dict[str, str | None]:
    """按 chapter_id 读出"当前指针指向的正文"，验证内容与身份是否仍然一致。"""
    out = {}
    with db.get_session() as session:
        for cid in rows:
            row = session.query(DBChapter).filter_by(chapter_id=cid).first()
            if row is None:
                out[cid] = None
                continue
            path = Path(row.file_path)
            out[cid] = path.read_text(encoding="utf-8") if path.exists() else None
    return out


async def test_index_failure_recovers_after_restart_without_reordering(workdir):
    from types import SimpleNamespace
    from unittest.mock import Mock
    db, gen, rows = _make_project(workdir, {1: "甲", 2: "乙"})
    rag = Mock()
    rag.remap_chapters.side_effect = [RuntimeError("索引暂不可用"), None]
    gen.data_agent = SimpleNamespace(rag_engine=rag)
    try:
        assert await gen.reorder_chapters("p", [2, 1]) is False
        restarted = ChapterGenerator.__new__(ChapterGenerator)
        restarted.db = db
        restarted.data_agent = gen.data_agent
        restarted.recover_pending_indexes()
        restarted.recover_pending_indexes()
        assert rag.remap_chapters.call_count == 2
        assert rag.remap_chapters.call_args_list[0] == rag.remap_chapters.call_args_list[1]
        with db.get_session() as session:
            assert session.get(DBChapter, "c1").chapter_number == 2
        assert _content_by_chapter_id(db, rows) == {"c1": "甲", "c2": "乙"}
    finally:
        db.engine.dispose()


async def test_swap_succeeds_with_real_sqlite(workdir):
    """[1,2] → [2,1]：真库下不再撞唯一约束，且每章正文跟着自己的 id 走。"""
    db, gen, rows = _make_project(workdir, {1: "# 第 1 章\n\n甲正文。", 2: "# 第 2 章\n\n乙正文。"})
    try:
        await gen.reorder_chapters("p", [2, 1])

        with db.get_session() as session:
            numbers = {c.chapter_id: c.chapter_number
                       for c in session.query(DBChapter).filter_by(project_id="p").all()}
            versions = {v.chapter_id: v.chapter_number
                        for v in session.query(ChapterVersion).filter_by(project_id="p").all()}

        assert numbers == {"c1": 2, "c2": 1}
        assert versions == {"c1": 2, "c2": 1}, "版本归属没跟着章节号走"
        # 关键：内容仍与 chapter_id 对应（没有串章）
        current = _content_by_chapter_id(db, rows)
        assert current["c1"] == "# 第 1 章\n\n甲正文。"
        assert current["c2"] == "# 第 2 章\n\n乙正文。"
        assert not list((workdir / "chapters").glob("*.reorder-tmp"))
        assert not list((workdir / "chapters").glob("*.rollback-tmp"))
    finally:
        db.close()


async def test_commit_failure_keeps_content_per_chapter(workdir, monkeypatch):
    """提交失败（真 rollback + 真文件）：每个 chapter_id 的正文必须一字不变。"""
    db, gen, rows = _make_project(workdir, {1: "# 第 1 章\n\n甲正文。", 2: "# 第 2 章\n\n乙正文。"})
    try:
        real_get_session = db.get_session

        class _FailCommitSession:
            """真会话 + 只在 commit 上注入失败：rollback/属性过期都是真实行为。

            `db.get_session()` 返回的是上下文管理器（不是会话本身），
            所以必须先在 __enter__ 里真正进入它，再代理属性。
            """

            def __init__(self, ctx):
                self._ctx = ctx

            def __enter__(self):
                self._session = self._ctx.__enter__()
                return self

            def __exit__(self, *exc):
                return self._ctx.__exit__(*exc)

            def __getattr__(self, name):
                return getattr(self._session, name)

            def commit(self):
                raise RuntimeError("database is locked")

        monkeypatch.setattr(db, "get_session", lambda: _FailCommitSession(real_get_session()))

        with pytest.raises(RuntimeError):
            await gen.reorder_chapters("p", [2, 1])

        monkeypatch.undo()
        # 数据库未变
        with db.get_session() as session:
            numbers = {c.chapter_id: c.chapter_number
                       for c in session.query(DBChapter).filter_by(project_id="p").all()}
        assert numbers == {"c1": 1, "c2": 2}
        # 正文也必须一字不变（旧实现在这里会把两章正文互换）
        current = _content_by_chapter_id(db, rows)
        assert current["c1"] == "# 第 1 章\n\n甲正文。", f"第 1 章正文被搬到了别处: {current}"
        assert current["c2"] == "# 第 2 章\n\n乙正文。"
        chapter_dir = workdir / "chapters"
        assert not list(chapter_dir.glob("*.reorder-tmp")), "留下临时文件"
        assert not list(chapter_dir.glob("*.rollback-tmp")), "留下回退临时文件"
    finally:
        db.close()


async def test_missing_file_with_content_refuses_whole_reorder(workdir):
    """记录里有正文但文件缺失 → 拒绝整次重排，且什么都不改。

    静默跳过会留下旧指针：A 的 0001 缺失、B 的 0002 存在，互换后两章都指向 0001，
    A、B 读到同一份正文（B 的），之后改 A 会覆盖 B、删 A 会删掉 B 的正文。
    """
    db, gen, rows = _make_project(workdir, {1: "甲正文", 2: "乙正文"})
    try:
        # 让第 1 章的文件"丢失"（记录里仍有 word_count=3）
        Path(rows["c1"][1]).unlink()

        with pytest.raises(ValueError, match="文件不存在|拒绝重排"):
            await gen.reorder_chapters("p", [2, 1])

        with db.get_session() as session:
            numbers = {c.chapter_id: c.chapter_number
                       for c in session.query(DBChapter).filter_by(project_id="p").all()}
            paths = {c.chapter_id: c.file_path
                     for c in session.query(DBChapter).filter_by(project_id="p").all()}
        assert numbers == {"c1": 1, "c2": 2}, "拒绝后章节号不应改变"
        assert paths["c2"].endswith("chapter_0002.md")
        # 第 2 章正文必须原样
        assert Path(paths["c2"]).read_text(encoding="utf-8") == "乙正文"
        chapter_dir = workdir / "chapters"
        assert not list(chapter_dir.glob("*.reorder-tmp"))
        assert not list(chapter_dir.glob("*.rollback-tmp"))
    finally:
        db.close()


async def test_empty_placeholder_without_file_is_renumbered_safely(workdir):
    """空占位章（从未写过正文、word_count=0）没有正文可迁：允许重排。

    重点是**不能出现两章指向同一文件**，也不能凭空造出文件。
    """
    db = DatabaseManager(str(workdir / "storycraft.db"))
    chapters_dir = workdir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
        # 第 1 章有正文；第 2 章是空占位（file_path 指向不存在的文件，word_count=0）
        real = chapters_dir / "chapter_0001.md"
        real.write_text("有正文的第一章", encoding="utf-8")
        session.add(DBChapter(chapter_id="c1", project_id="p", chapter_number=1,
                              title="第 1 章", status="completed", word_count=6,
                              file_path=str(real)))
        session.add(DBChapter(chapter_id="c2", project_id="p", chapter_number=2,
                              title="第 2 章", status="draft", word_count=0,
                              file_path=str(chapters_dir / "chapter_0002.md")))
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    try:
        await gen.reorder_chapters("p", [2, 1])

        with db.get_session() as session:
            rows = {c.chapter_id: (c.chapter_number, c.file_path)
                    for c in session.query(DBChapter).filter_by(project_id="p").all()}
        assert rows["c1"][0] == 2 and rows["c2"][0] == 1
        # 有正文那一章被迁进稳定 ID 目录（文件名与章号无关）
        assert "versions" in rows["c1"][1].replace("\\", "/")
        assert Path(rows["c1"][1]).read_text(encoding="utf-8") == "有正文的第一章"
        # 空占位章：指针清空（没有正文就没有指针），不会指向任何人的文件
        assert rows["c2"][1] == "", f"空占位章不该留下指向不存在文件的旧路径: {rows['c2'][1]}"
        assert not list(chapters_dir.glob("*.reorder-tmp"))
        assert not list(chapters_dir.glob("*.rollback-tmp"))
    finally:
        db.close()


async def test_stray_file_is_neither_overwritten_nor_adopted(workdir):
    """无人认领的陌生文件：重排不能覆盖它，也不能把它认成某一章的正文。

    迁移式重排根本不需要按章号命名文件，所以这类"目标名被占用"的情况不再需要拒绝，
    只要保证（1）文件内容一字不动（2）没有任何 chapter.file_path 指向它。
    """
    db, gen, rows = _make_project(workdir, {1: "甲正文", 2: "乙正文"})
    stray = workdir / "chapters" / "chapter_0003.md"
    stray.write_text("遗留文件：不该被覆盖", encoding="utf-8")
    try:
        await gen.reorder_chapters("p", [3, 2])

        assert stray.read_text(encoding="utf-8") == "遗留文件：不该被覆盖"
        with db.get_session() as session:
            paths = [c.file_path for c in session.query(DBChapter).filter_by(project_id="p").all()]
        assert str(stray) not in paths, "有人认领了陌生文件"
        current = _content_by_chapter_id(db, rows)
        assert current["c1"] == "甲正文" and current["c2"] == "乙正文"
        chapter_dir = workdir / "chapters"
        assert not list(chapter_dir.glob("*.reorder-tmp"))
        assert not list(chapter_dir.glob("*.rollback-tmp"))
    finally:
        db.close()


async def test_placeholder_never_adopts_stray_file(workdir):
    """空占位章的目标名上放着陌生文件：重排后占位章也不能变成"有正文"。

    这条是真实缺陷的回归：旧实现按新章号改指针，空占位章（word_count=0、文件不存在）
    会把陌生文件认成自己的正文——之后改这一章就覆盖掉那份稿子、删这一章就把它删了，
    而账上记的是"这一章是空的"，没人会去核对。
    """
    db = DatabaseManager(str(workdir / "storycraft.db"))
    chapters_dir = workdir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    stray = chapters_dir / "chapter_0003.md"
    stray.write_text("陌生稿子：不属于本次重排的任何一章", encoding="utf-8")
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
        # 第 1 章是空占位（文件不存在、word_count=0）
        session.add(DBChapter(chapter_id="c1", project_id="p", chapter_number=1,
                              title="第 1 章", status="draft", word_count=0,
                              file_path=str(chapters_dir / "chapter_0001.md")))
        # 第 2 章有真正文
        real = chapters_dir / "chapter_0002.md"
        real.write_text("乙正文", encoding="utf-8")
        session.add(DBChapter(chapter_id="c2", project_id="p", chapter_number=2,
                              title="第 2 章", status="completed", word_count=3,
                              file_path=str(real)))
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    try:
        await gen.reorder_chapters("p", [3, 2])

        with db.get_session() as session:
            rows = {c.chapter_id: (c.chapter_number, c.file_path, c.word_count)
                    for c in session.query(DBChapter).filter_by(project_id="p").all()}
        assert rows["c1"][0] == 3, "章号应当照常改变"
        assert rows["c1"][1] == "", "空占位章不该被指派任何文件"
        assert rows["c1"][2] == 0, "空占位章的字数没变（也没有被陌生文件撑起来）"
        # 陌生文件一个字都没被动过，也没被认领
        assert stray.read_text(encoding="utf-8") == "陌生稿子：不属于本次重排的任何一章"
        assert Path(rows["c2"][1]).read_text(encoding="utf-8") == "乙正文"
        assert not list(chapters_dir.glob("*.reorder-tmp"))
        assert not list(chapters_dir.glob("*.rollback-tmp"))
    finally:
        db.close()


async def test_mixed_layout_swap_succeeds(workdir):
    """混合布局（A 已迁移并保留旧备份、B 仍是旧布局）互换也必须成功。

    Codex 2026-09 评审 P2 的复现：A 迁移后按设计保留 `chapter_0001.md` 备份，
    B 还是 `chapter_0002.md`；互换时若按新章号重命名文件，B 要落到 `chapter_0001.md`，
    正好被 A 的迁移备份挡住 → 正常迁移产生的备份阻断了正常重排。
    迁移式重排不改文件名，这个冲突从根上不存在。
    """
    db, gen, rows = _make_project(workdir, {1: "A 的原始正文", 2: "B 的正文"})
    try:
        # A 走一次保存 → 正文迁进 versions/c1/，chapter_0001.md 作为备份留在原地
        await gen.update_chapter("c1", "A 改过的正文")
        with db.get_session() as session:
            c1_path = session.query(DBChapter).filter_by(chapter_id="c1").first().file_path
        assert "versions" in c1_path.replace("\\", "/")
        legacy_a = rows["c1"][1]
        assert legacy_a.exists(), "迁移备份应当保留"

        await gen.reorder_chapters("p", [2, 1])

        with db.get_session() as session:
            after = {c.chapter_id: (c.chapter_number, c.file_path)
                     for c in session.query(DBChapter).filter_by(project_id="p").all()}
        assert after["c1"][0] == 2 and after["c2"][0] == 1
        # A：指针不动（文件名与章号无关），内容仍是改过的那一版
        assert after["c1"][1] == c1_path
        assert Path(after["c1"][1]).read_text(encoding="utf-8") == "# 第 1 章\n\nA 改过的正文"
        # B：被迁进自己的稳定 ID 目录，内容一字不差
        assert "versions" in after["c2"][1].replace("\\", "/")
        assert Path(after["c2"][1]).read_text(encoding="utf-8") == "B 的正文"
        # 两章的迁移备份都原地未动
        assert legacy_a.read_text(encoding="utf-8") == "A 的原始正文"
        assert rows["c2"][1].read_text(encoding="utf-8") == "B 的正文"
        assert not list((workdir / "chapters").glob("*.reorder-tmp"))
        assert not list((workdir / "chapters").glob("*.rollback-tmp"))
    finally:
        db.close()


async def test_duplicate_targets_rejected_by_real_db(workdir):
    db, gen, rows = _make_project(workdir, {1: "甲", 2: "乙"})
    try:
        with pytest.raises(ValueError, match="重复"):
            await gen.reorder_chapters("p", [1, 1])
        current = _content_by_chapter_id(db, rows)
        assert current["c1"] == "甲" and current["c2"] == "乙"
    finally:
        db.close()
