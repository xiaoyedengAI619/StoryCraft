"""章节保存的事务与快照回归测试（审计 M11）。

Chapter 表没有 content 列——正文只存在 .md 文件里。原实现直接覆盖文件且不留快照，
于是"改一次旧稿永久消失"；写入中途崩溃还会留下半截章节。
"""
import os
import shutil
import tempfile
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

# 必须在 chdir 之前导入：AIConfig 在导入时按 cwd 读 .env，切目录后会找不到
from app.core.word_count import count_words
from app.services.chapter_generator import ChapterGenerator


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
        # 用例通过 monkeypatch.chdir 把 CWD 切进了临时目录，而 monkeypatch 的回退发生在
        # 依赖它的本 fixture 之后；Windows 删不掉仍被当作 CWD 的目录，rmtree 会静默失败，
        # 于是每跑一次就漏一个 sc_snapshot_*（实测曾累计 44 个）。所以先自己切走。
        os.chdir(base.parent)
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            warnings.warn(f"临时目录未能清理，请手动删除: {path}", RuntimeWarning, stacklevel=2)


class _FakeQuery:
    def __init__(self, items):
        self._items = list(items)

    def filter_by(self, **kwargs):
        self._items = [
            item for item in self._items
            if all(getattr(item, key, None) == value for key, value in kwargs.items())
        ]
        return self

    def order_by(self, *args, **kwargs):
        self._items.sort(key=lambda item: getattr(item, "version_number", 0), reverse=True)
        return self

    def first(self):
        return self._items[0] if self._items else None

    def all(self):
        return list(self._items)


class _FakeSession:
    def __init__(self, store):
        self.store = store

    def query(self, model, *args, **kwargs):
        rows = [row for row in self.store.setdefault("rows", []) if type(row).__name__ == model.__name__]
        return _FakeQuery(rows)

    def add(self, obj):
        self.store.setdefault("rows", []).append(obj)

    def commit(self):
        self.store["commits"] = self.store.get("commits", 0) + 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeDB:
    def __init__(self, store):
        self.store = store

    def get_session(self):
        return _FakeSession(self.store)


class Chapter:
    """类名必须与真实 ORM 模型同名——假 session 按类名过滤。"""

    def __init__(self, chapter_id: str, project_id: str, chapter_number: int):
        self.chapter_id = chapter_id
        self.project_id = project_id
        self.chapter_number = chapter_number
        self.title = "旧标题"
        self.status = "draft"
        self.word_count = 5
        self.file_path = ""
        self.volume_id = None
        self.chapter_outline = None


def _chapter_row(chapter_id: str, project_id: str, chapter_number: int):
    return Chapter(chapter_id, project_id, chapter_number)


class ChapterVersion:
    """类名必须与真实 ORM 模型同名（见上）。"""

    def __init__(self, version_id: str, chapter_id: str, project_id: str,
                 chapter_number: int, version_number: int, content: str):
        self.version_id = version_id
        self.chapter_id = chapter_id
        self.project_id = project_id
        self.chapter_number = chapter_number
        self.version_number = version_number
        self.content = content
        self.word_count = len(content)
        self.change_summary = ""
        self.created_at = None


def _version_row(number: int, content: str, chapter_id: str = "chapter_v") -> ChapterVersion:
    return ChapterVersion(f"ver_{number}", chapter_id, "p", 1, number, content)


def _generator(store: dict):
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = _FakeDB(store)
    # 卷归属不属于本用例关注点，直接短路（真实实现依赖 volume_manager）
    gen._resolve_volume_id = AsyncMock(return_value=None)
    return gen


async def test_stale_revision_does_not_overwrite_editor_save(workdir, monkeypatch):
    from app.core.read_budget import chapter_revision

    monkeypatch.chdir(workdir)
    row = _chapter_row("chapter_revision", "p", 1)
    store = {"rows": [row]}
    gen = _generator(store)
    await gen.update_chapter(row.chapter_id, "原来的正文")
    path = Path(row.file_path)
    old_revision = chapter_revision(path.read_text(encoding="utf-8"))
    await gen.update_chapter(row.chapter_id, "用户后来保存的正文")
    with pytest.raises(ValueError, match="章节已被修改"):
        await gen.update_chapter(row.chapter_id, "基于旧稿的补丁", expected_revision=old_revision)
    assert "用户后来保存的正文" in path.read_text(encoding="utf-8")
    fresh_revision = chapter_revision(path.read_text(encoding="utf-8"))
    await gen.update_chapter(row.chapter_id, "基于新稿的补丁", expected_revision=fresh_revision)
    assert "基于新稿的补丁" in path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_overwrite_creates_version_snapshot(workdir, monkeypatch):
    monkeypatch.chdir(workdir)
    store: dict = {"rows": []}
    gen = _generator(store)
    store["rows"].append(_chapter_row("chapter_old", "p", 3))

    chapters_dir = workdir / "projects" / "p" / "chapters"
    chapters_dir.mkdir(parents=True)
    chapter_file = chapters_dir / "chapter_0003.md"
    chapter_file.write_text("# 旧标题\n\n旧正文内容", encoding="utf-8")

    await gen.upsert_chapter(project_id="p", chapter_number=3, title="新标题", content="新正文内容")

    versions = [row for row in store["rows"] if type(row).__name__ == "ChapterVersion"]
    assert len(versions) == 1, "覆盖保存前必须留存旧正文"
    assert "旧正文内容" in versions[0].content
    assert versions[0].version_number == 1
    assert "新正文内容" in chapter_file.read_text(encoding="utf-8")
    assert not list(chapters_dir.glob("*.tmp")), "临时文件必须被原子替换掉"


@pytest.mark.asyncio
async def test_same_content_does_not_spam_versions(workdir, monkeypatch):
    monkeypatch.chdir(workdir)
    store: dict = {"rows": []}
    gen = _generator(store)
    store["rows"].append(_chapter_row("chapter_old", "p", 4))

    chapters_dir = workdir / "projects" / "p" / "chapters"
    chapters_dir.mkdir(parents=True)
    (chapters_dir / "chapter_0004.md").write_text("# 标题\n\n同样的正文", encoding="utf-8")

    await gen.upsert_chapter(project_id="p", chapter_number=4, title="标题", content="同样的正文")

    versions = [row for row in store["rows"] if type(row).__name__ == "ChapterVersion"]
    assert versions == []


@pytest.mark.asyncio
async def test_snapshot_failure_does_not_block_saving(workdir, monkeypatch):
    """数据库不可用时，快照自己吞掉异常，保存流程仍应完成文件写入。"""
    monkeypatch.chdir(workdir)
    store: dict = {"rows": []}
    gen = _generator(store)
    store["rows"].append(_chapter_row("chapter_old", "p", 5))

    chapters_dir = workdir / "projects" / "p" / "chapters"
    chapters_dir.mkdir(parents=True)
    (chapters_dir / "chapter_0005.md").write_text("# 旧\n\n旧正文", encoding="utf-8")

    class _BoomDB:
        def get_session(self):
            raise RuntimeError("db down")

    gen.db = _BoomDB()
    gen._snapshot_previous_content("p", 5, "旧正文")   # 不应抛异常

    gen = _generator(store)
    await gen.upsert_chapter(project_id="p", chapter_number=5, title="新", content="新正文")
    assert "新正文" in (chapters_dir / "chapter_0005.md").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_editor_update_also_creates_snapshot_and_uses_atomic_replace(workdir, monkeypatch):
    monkeypatch.chdir(workdir)
    store: dict = {"rows": []}
    gen = _generator(store)
    chapter = _chapter_row("chapter_old", "p", 6)
    chapters_dir = workdir / "projects" / "p" / "chapters"
    chapters_dir.mkdir(parents=True)
    chapter.file_path = str(chapters_dir / "chapter_0006.md")
    Path(chapter.file_path).write_text("旧正文", encoding="utf-8")
    store["rows"].append(chapter)

    await gen.update_chapter("chapter_old", "新正文")

    versions = [row for row in store["rows"] if type(row).__name__ == "ChapterVersion"]
    assert len(versions) == 1
    assert versions[0].content == "旧正文"
    assert Path(chapter.file_path).read_text(encoding="utf-8") == "# 旧标题\n\n新正文"
    assert not list(chapters_dir.glob("*.tmp"))


@pytest.mark.asyncio
async def test_editor_and_generator_keep_identical_file_format(workdir, monkeypatch):
    monkeypatch.chdir(workdir)
    row = _chapter_row("chapter_format", "p", 8)
    store = {"rows": [row]}
    gen = _generator(store)
    await gen.upsert_chapter("p", 8, "统一标题", "正文")
    await gen.update_chapter(row.chapter_id, "修改正文")
    path = Path(row.file_path)
    assert path.read_text(encoding="utf-8") == "# 统一标题\n\n修改正文"
    versions = len([v for v in store["rows"] if type(v).__name__ == "ChapterVersion"])
    await gen.update_chapter(row.chapter_id, path.read_text(encoding="utf-8"))
    assert row.word_count == len("修改正文")
    assert len([v for v in store["rows"] if type(v).__name__ == "ChapterVersion"]) == versions
    await gen.upsert_chapter("p", 8, "统一标题", path.read_text(encoding="utf-8"))
    assert path.read_text(encoding="utf-8") == "# 统一标题\n\n修改正文"
    await gen.update_chapter(row.chapter_id, path.read_text(encoding="utf-8"), title="新标题")
    assert path.read_text(encoding="utf-8") == "# 新标题\n\n修改正文"


@pytest.mark.asyncio
async def test_editor_snapshot_is_persisted_with_real_sqlite(workdir):
    """外层读取会话与快照写会话并存时，SQLite 也必须真正留下版本。"""
    from app.db import DatabaseManager
    from app.db.models import Chapter as DBChapter, ChapterVersion, Project

    db = DatabaseManager(str(workdir / "storycraft.db"))
    chapter_file = workdir / "chapter_0007.md"
    chapter_file.write_text("旧正文", encoding="utf-8")
    with db.get_session() as session:
        session.add(Project(
            project_id="p", user_id="u", title="测试", status="active", config={},
        ))
        session.add(DBChapter(
            chapter_id="chapter_real", project_id="p", chapter_number=7,
            title="第7章", status="writing", word_count=3,
            file_path=str(chapter_file),
        ))

    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    try:
        await gen.update_chapter("chapter_real", "新正文")
        with db.get_session() as session:
            version = session.query(ChapterVersion).filter_by(
                chapter_id="chapter_real"
            ).first()
            assert version is not None
            assert version.content == "旧正文"
    finally:
        db.close()


# ── 回退到指定版本（找回被误覆盖的正文）──


def _rollback_fixture(workdir, monkeypatch, current: str, versions: list[ChapterVersion]):
    monkeypatch.chdir(workdir)
    chapters_dir = workdir / "projects" / "p" / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    chapter_file = chapters_dir / "chapter_0001.md"
    chapter_file.write_text(current, encoding="utf-8")

    chapter = _chapter_row("chapter_v", "p", 1)
    chapter.file_path = str(chapter_file)
    chapter.status = "completed"
    store = {"rows": [chapter, *versions]}
    return _generator(store), chapter, chapter_file, store


@pytest.mark.asyncio
async def test_rollback_restores_named_version(workdir, monkeypatch):
    """默认回退只会把"最新版本"写回去——事故里最新版本恰恰是截断稿，
    所以要找回原文必须能指定版本号。"""
    original = "# 第 1 章\n\n" + "原文" * 100
    truncated = "# 第 1 章\n\n" + "截断稿" * 20
    gen, chapter, chapter_file, store = _rollback_fixture(
        workdir, monkeypatch, truncated,
        [_version_row(1, original), _version_row(2, truncated)],
    )

    result = await gen.rollback_chapter("p", 1, reason="找回被截断的正文", version_number=1)

    assert result["rollback_to_version"] == 1
    # 字数走全站统一口径（正文字符数，不含 `# 标题` 行）：回退后再存文件长度会让
    # 这一处显示的"字数"比其他入口多出一行标题
    assert result["word_count"] == count_words(original)
    assert chapter_file.read_text(encoding="utf-8") == original
    assert chapter.word_count == count_words(original)
    # 找回内容不是在标记"这章要重写"：状态保持不变
    assert chapter.status == "completed"
    # 回退前的正文必须留档，回退本身也可回退
    backup = [v for v in store["rows"] if type(v).__name__ == "ChapterVersion"
              and v.version_number == result["backup_version"]]
    assert backup and backup[0].content == truncated


@pytest.mark.asyncio
async def test_rollback_without_version_keeps_legacy_behavior(workdir, monkeypatch):
    original = "原稿正文"
    truncated = "截断稿正文"
    gen, chapter, chapter_file, _store = _rollback_fixture(
        workdir, monkeypatch, truncated,
        [_version_row(1, original), _version_row(2, truncated)],
    )

    result = await gen.rollback_chapter("p", 1, reason="回退")

    assert result["rollback_to_version"] == 2  # 最新版本
    assert chapter_file.read_text(encoding="utf-8") == truncated
    assert chapter.status == "draft"


@pytest.mark.asyncio
async def test_rollback_unknown_version_lists_available(workdir, monkeypatch):
    gen, _chapter, chapter_file, _store = _rollback_fixture(
        workdir, monkeypatch, "当前正文", [_version_row(1, "原稿"), _version_row(2, "第二版")],
    )

    with pytest.raises(ValueError) as exc:
        await gen.rollback_chapter("p", 1, reason="回退", version_number=9)

    message = str(exc.value)
    assert "没有 v9 版本" in message
    assert "v1(2字)" in message and "v2(3字)" in message
    # 报错时不能改动正文
    assert chapter_file.read_text(encoding="utf-8") == "当前正文"


@pytest.mark.asyncio
async def test_rollback_tool_passes_version_number(workdir, monkeypatch):
    from app.tools.manage_tools import rollback_chapter as rollback_tool
    from app.tools.query_tools import set_services

    original = "# 第 1 章\n\n" + "原文" * 50
    gen, _chapter, chapter_file, _store = _rollback_fixture(
        workdir, monkeypatch, "截断稿",
        [_version_row(1, original), _version_row(2, "截断稿")],
    )
    set_services({"chapter_generator": gen})
    try:
        text = await rollback_tool.ainvoke({
            "project_id": "p", "chapter_number": 1, "reason": "找回正文", "version_number": 1,
        })
    finally:
        set_services({})

    assert "回退到版本: v1" in text
    assert f"当前字数: {count_words(original)}" in text
    assert "已备份为 v3" in text
    assert chapter_file.read_text(encoding="utf-8") == original
