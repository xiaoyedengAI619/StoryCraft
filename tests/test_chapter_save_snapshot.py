"""章节保存的事务与快照回归测试（审计 M11）。

**批次 2 起全部用真实 SQLite + 真实文件**：旧版本这组用例跑在假 session 上，
假 `commit()` 不校验约束、假 `rollback()` 不让属性过期，正好掩盖了"提交失败后
指针与文件不一致"这类真实缺陷。

存储模型（本次改造）：每次保存落一份**不可变版本文件**
（`projects/<pid>/chapters/versions/<chapter_id>/vNNNNNN.md`），`Chapter.file_path`
是"当前正文"的指针，指针切换与版本记录在**同一次数据库提交**里完成。于是：

- 覆盖保存不会丢旧正文：旧布局的 `chapter_NNNN.md` 先被复制成一份版本（原文件保留为备份），
  新正文再落成下一个版本；
- 提交失败：指针不变，当前正文一个字不变（新版本文件成为无害的孤立文件）；
- 相同内容不重复落版本；
- 正文写入不再有任何截断写路径。
"""
import os
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

# 必须在 chdir 之前导入：AIConfig 在导入时按 cwd 读 .env，切目录后会找不到
from app.core.word_count import count_words
from app.db import DatabaseManager
from app.db.models import Chapter as DBChapter, ChapterVersion, Project
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_store import ChapterStore


@pytest.fixture
def workdir(monkeypatch):
    """本机 pytest 默认临时根目录（%TEMP%\\pytest-of-*）有历史权限残留，
    因此把工作目录建在仓库内（data/ 已被 .gitignore 忽略）并逐用例清理。"""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_snapshot_", dir=base))
    try:
        yield path
    finally:
        # 用例把 CWD 切进了临时目录，而 monkeypatch 的回退发生在依赖它的本 fixture 之后；
        # Windows 删不掉仍被当作 CWD 的目录。所以先自己切走。
        os.chdir(base.parent)
        shutil.rmtree(path, ignore_errors=True)


def _make_env(workdir):
    """真库 + 真文件；正文根目录是 CWD 相对的 `./projects`（与生产一致）。"""
    os.chdir(workdir)
    db = DatabaseManager(str(workdir / "storycraft.db"))
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    # 卷归属不属于本用例关注点，直接短路（真实实现依赖 volume_manager）
    gen._resolve_volume_id = AsyncMock(return_value=None)
    return db, gen


def _add_chapter(db, chapter_id="chapter_v", number=1, *, title=None, status="writing",
                 file_path="", word_count=0):
    with db.get_session() as session:
        session.add(DBChapter(
            chapter_id=chapter_id, project_id="p", chapter_number=number,
            title=title or f"第{number}章", status=status, word_count=word_count,
            file_path=file_path,
        ))


def _add_version(db, number: int, content: str, *, chapter_id="chapter_v", chapter_number=1):
    with db.get_session() as session:
        session.add(ChapterVersion(
            version_id=f"ver_{number}", chapter_id=chapter_id, project_id="p",
            chapter_number=chapter_number, version_number=number, content=content,
            word_count=count_words(content), change_summary="测试预置",
        ))


def _snapshot(db, chapter_id="chapter_v"):
    """在会话内取出需要的字段：会话一关，ORM 对象就 detached，读属性会抛错。"""
    with db.get_session() as session:
        row = session.query(DBChapter).filter_by(chapter_id=chapter_id).first()
        if row is None:
            return None
        return SimpleNamespace(
            file_path=row.file_path, word_count=row.word_count,
            status=row.status, chapter_number=row.chapter_number,
        )


def _current(db, chapter_id="chapter_v") -> str:
    """读"当前正文"——只能通过数据库里的指针，不能按章号猜文件名。"""
    snap = _snapshot(db, chapter_id)
    return ChapterStore.read_text(snap.file_path) if snap else ""


def _versions(db, chapter_id="chapter_v") -> list[tuple[int, str]]:
    """(版本号, 内容) 列表，按版本号升序。"""
    with db.get_session() as session:
        return [
            (v.version_number, v.content or "")
            for v in session.query(ChapterVersion)
            .filter_by(chapter_id=chapter_id)
            .order_by(ChapterVersion.version_number)
            .all()
        ]


def _legacy(workdir, number: int, content: str) -> Path:
    """旧布局文件：projects/p/chapters/chapter_NNNN.md"""
    chapters_dir = workdir / "projects" / "p" / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    path = chapters_dir / f"chapter_{number:04d}.md"
    path.write_text(content, encoding="utf-8")
    return path


class _FailingSession:
    """代理真会话，只在 `commit` 上注入失败。

    为什么不直接给会话打补丁：提交动作发生在 `db.get_session()` 上下文管理器的
    出口（`__exit__` → `session.commit()`），那是一次**新创建**的会话，
    所以要在会话工厂这一层替换，才能真的让提交失败、让 rollback 真的执行。
    """

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def commit(self):
        raise RuntimeError("database is locked")


# ── 版本冲突（编辑器与 AI 抢同一章）──


async def test_stale_revision_does_not_overwrite_editor_save(workdir):
    from app.core.read_budget import chapter_revision

    db, gen = _make_env(workdir)
    try:
        _add_chapter(db, "chapter_revision", 1, title="第 1 章")
        await gen.update_chapter("chapter_revision", "原来的正文")
        old_revision = chapter_revision(_current(db, "chapter_revision"))

        await gen.update_chapter("chapter_revision", "用户后来保存的正文")
        with pytest.raises(ValueError, match="章节已被修改"):
            await gen.update_chapter(
                "chapter_revision", "基于旧稿的补丁", expected_revision=old_revision
            )
        assert "用户后来保存的正文" in _current(db, "chapter_revision")

        fresh_revision = chapter_revision(_current(db, "chapter_revision"))
        await gen.update_chapter(
            "chapter_revision", "基于新稿的补丁", expected_revision=fresh_revision
        )
        assert "基于新稿的补丁" in _current(db, "chapter_revision")
    finally:
        db.close()


# ── 覆盖保存必须留下旧正文 ──


async def test_overwrite_keeps_previous_content_as_version(workdir):
    db, gen = _make_env(workdir)
    try:
        legacy = _legacy(workdir, 3, "# 旧标题\n\n旧正文内容")
        _add_chapter(db, "chapter_old", 3, title="旧标题", file_path=str(legacy),
                     word_count=count_words("旧正文内容"))

        await gen.upsert_chapter(
            project_id="p", chapter_number=3, title="新标题", content="新正文内容"
        )

        assert [content for _n, content in _versions(db, "chapter_old")] == [
            "# 旧标题\n\n旧正文内容",   # 旧布局正文被复制成一份版本
            "# 新标题\n\n新正文内容",   # 这次写入的内容
        ]
        assert _current(db, "chapter_old") == "# 新标题\n\n新正文内容"
        # 旧布局文件是**复制**而不是搬走：它留在原地当备份，指针已经指向新版本文件
        assert legacy.exists() and "旧正文内容" in legacy.read_text(encoding="utf-8")
        assert Path(_snapshot(db, "chapter_old").file_path).parent.name == "chapter_old"
        assert not list((workdir / "projects").rglob("*.tmp"))
    finally:
        db.close()


async def test_same_content_does_not_spam_versions(workdir):
    db, gen = _make_env(workdir)
    try:
        legacy = _legacy(workdir, 4, "# 标题\n\n同样的正文")
        _add_chapter(db, "chapter_same", 4, title="标题", file_path=str(legacy))

        await gen.upsert_chapter(project_id="p", chapter_number=4, title="标题", content="同样的正文")

        assert _versions(db, "chapter_same") == [], "同样的内容不该重复落版本"
        assert _current(db, "chapter_same") == "# 标题\n\n同样的正文"
    finally:
        db.close()


async def test_version_write_failure_leaves_current_content_untouched(workdir, monkeypatch):
    """写版本文件失败（磁盘错误）→ 保存整体失败，当前正文一字不变。

    旧模型里"快照是尽力而为、失败不阻断保存"；新模型下快照就是新正文的归宿，
    写不进去就必须失败——但**旧正文仍在原处**，不会出现"报错却已覆盖"。
    """
    db, gen = _make_env(workdir)
    try:
        legacy = _legacy(workdir, 5, "# 第 5 章\n\n旧正文")
        _add_chapter(db, "chapter_boom", 5, title="第 5 章", file_path=str(legacy),
                     word_count=count_words("旧正文"))

        def _boom(path, text):
            raise OSError("No space left on device")

        monkeypatch.setattr(ChapterStore, "_create_new_file", staticmethod(_boom))
        with pytest.raises(OSError):
            await gen.update_chapter("chapter_boom", "新正文")

        monkeypatch.undo()
        assert _current(db, "chapter_boom") == "# 第 5 章\n\n旧正文"
        assert _versions(db, "chapter_boom") == []
        assert legacy.read_text(encoding="utf-8") == "# 第 5 章\n\n旧正文"
    finally:
        db.close()


async def test_commit_failure_keeps_pointer_and_content(workdir, monkeypatch):
    """提交失败：指针与当前正文都不变（新版本文件成为无害的孤立文件）。"""
    db, gen = _make_env(workdir)
    try:
        legacy = _legacy(workdir, 6, "第一版正文")
        _add_chapter(db, "chapter_commit", 6, title="第 6 章", file_path=str(legacy),
                     word_count=count_words("第一版正文"))
        await gen.update_chapter("chapter_commit", "第二版正文")
        before_path = _snapshot(db, "chapter_commit").file_path
        before_text = _current(db, "chapter_commit")

        real_session_factory = db.SessionLocal
        monkeypatch.setattr(
            db, "SessionLocal", lambda: _FailingSession(real_session_factory())
        )
        with pytest.raises(RuntimeError):
            await gen.update_chapter("chapter_commit", "第三版正文")
        monkeypatch.undo()

        assert _snapshot(db, "chapter_commit").file_path == before_path, "指针被改动"
        assert _current(db, "chapter_commit") == before_text, "当前正文被改动"
        assert not any(
            content == "# 第 6 章\n\n第三版正文" for _n, content in _versions(db, "chapter_commit")
        )
    finally:
        db.close()


async def test_editor_update_uses_version_files_not_temp_files(workdir):
    db, gen = _make_env(workdir)
    try:
        legacy = _legacy(workdir, 7, "旧正文")
        _add_chapter(db, "chapter_editor", 7, title="第 7 章", file_path=str(legacy))

        await gen.update_chapter("chapter_editor", "新正文")

        assert _current(db, "chapter_editor") == "# 第 7 章\n\n新正文"
        assert [content for _n, content in _versions(db, "chapter_editor")] == [
            "旧正文", "# 第 7 章\n\n新正文",
        ]
        assert not list((workdir / "projects").rglob("*.tmp"))
    finally:
        db.close()


async def test_editor_and_generator_keep_identical_file_format(workdir):
    db, gen = _make_env(workdir)
    try:
        _add_chapter(db, "chapter_format", 8, title="统一标题")
        await gen.upsert_chapter("p", 8, "统一标题", "正文")
        await gen.update_chapter("chapter_format", "修改正文")
        assert _current(db, "chapter_format") == "# 统一标题\n\n修改正文"

        versions = len(_versions(db, "chapter_format"))
        await gen.update_chapter("chapter_format", _current(db, "chapter_format"))
        assert _snapshot(db, "chapter_format").word_count == count_words("修改正文")
        assert len(_versions(db, "chapter_format")) == versions, "内容没变不该落新版本"

        await gen.upsert_chapter("p", 8, "统一标题", _current(db, "chapter_format"))
        assert _current(db, "chapter_format") == "# 统一标题\n\n修改正文"

        await gen.update_chapter("chapter_format", _current(db, "chapter_format"), title="新标题")
        assert _current(db, "chapter_format") == "# 新标题\n\n修改正文"
    finally:
        db.close()


# ── 回退 ──


def _rollback_fixture(workdir, current: str, versions: list[tuple[int, str]]):
    db, gen = _make_env(workdir)
    legacy = _legacy(workdir, 1, current)
    _add_chapter(db, "chapter_v", 1, title="第 1 章", status="completed",
                 file_path=str(legacy), word_count=count_words(current))
    for number, content in versions:
        _add_version(db, number, content)
    return db, gen, legacy


async def test_rollback_restores_named_version(workdir):
    """默认回退只在"内容不同的版本"之间走；找回原文必须能指定版本号。"""
    original = "# 第 1 章\n\n" + "原文" * 100
    truncated = "# 第 1 章\n\n" + "截断稿" * 20
    db, gen, _legacy_file = _rollback_fixture(workdir, truncated, [(1, original), (2, truncated)])
    try:
        result = await gen.rollback_chapter("p", 1, reason="找回被截断的正文", version_number=1)

        assert result["rollback_to_version"] == 1
        assert result["word_count"] == count_words(original)
        assert _current(db, "chapter_v") == original
        assert _snapshot(db, "chapter_v").word_count == count_words(original)
        # 找回内容不是在标记"这章要重写"：状态保持不变
        assert _snapshot(db, "chapter_v").status == "completed"
        # 回退前的正文仍在版本里，回退本身也可回退
        backup = [
            content for number, content in _versions(db)
            if number == result["backup_version"]
        ]
        assert backup and backup[0] == truncated
    finally:
        db.close()


async def test_default_rollback_undoes_last_save_not_rewrites_current(workdir):
    """默认回退 = 撤销上一次保存（回到内容不同的上一版），而不是把当前正文再写一遍。

    事故里第 1 章被截断后，"最新版本"恰恰是截断稿，照最新版本回退只会白写一次。
    """
    original = "# 第 1 章\n\n原稿正文"
    truncated = "# 第 1 章\n\n截断稿正文"
    db, gen, _legacy_file = _rollback_fixture(workdir, truncated, [(1, original), (2, truncated)])
    try:
        result = await gen.rollback_chapter("p", 1, reason="回退")

        assert result["rollback_to_version"] == 1
        assert _current(db, "chapter_v") == original
        assert _snapshot(db, "chapter_v").status == "draft"
    finally:
        db.close()


async def test_rollback_without_history_refuses_instead_of_clearing(workdir):
    """没有任何历史版本时**拒绝**回退；旧实现会把正文清空（不可逆）。"""
    db, gen, _legacy_file = _rollback_fixture(workdir, "唯一正文", [])
    try:
        with pytest.raises(ValueError, match="没有可回退的历史版本"):
            await gen.rollback_chapter("p", 1, reason="回退")
        assert _current(db, "chapter_v") == "唯一正文"
    finally:
        db.close()


async def test_rollback_unknown_version_lists_available(workdir):
    db, gen, _legacy_file = _rollback_fixture(
        workdir, "当前正文", [(1, "原稿"), (2, "第二版")],
    )
    try:
        with pytest.raises(ValueError) as exc:
            await gen.rollback_chapter("p", 1, reason="回退", version_number=9)

        message = str(exc.value)
        assert "没有 v9 版本" in message
        assert "v1(2字)" in message and "v2(3字)" in message
        # 报错时不能改动正文
        assert _current(db, "chapter_v") == "当前正文"
    finally:
        db.close()


async def test_rollback_tool_passes_version_number(workdir):
    from app.tools.manage_tools import rollback_chapter as rollback_tool
    from app.tools.query_tools import set_services

    original = "# 第 1 章\n\n" + "原文" * 50
    db, gen, _legacy_file = _rollback_fixture(workdir, "截断稿", [(1, original), (2, "截断稿")])
    set_services({"chapter_generator": gen})
    try:
        text = await rollback_tool.ainvoke({
            "project_id": "p", "chapter_number": 1, "reason": "找回正文", "version_number": 1,
        })
        assert "回退到版本: v1" in text
        assert f"当前字数: {count_words(original)}" in text
        # 回退前的正文（截断稿）本来就是 v2，不必再造一份一模一样的备份
        assert "已备份为 v2" in text
        assert _current(db, "chapter_v") == original
    finally:
        set_services({})
        db.close()
