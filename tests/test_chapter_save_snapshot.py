"""章节保存的事务与快照回归测试（审计 M11）。

Chapter 表没有 content 列——正文只存在 .md 文件里。原实现直接覆盖文件且不留快照，
于是"改一次旧稿永久消失"；写入中途崩溃还会留下半截章节。
"""
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

# 必须在 chdir 之前导入：AIConfig 在导入时按 cwd 读 .env，切目录后会找不到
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
        shutil.rmtree(path, ignore_errors=True)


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


def _generator(store: dict):
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = _FakeDB(store)
    # 卷归属不属于本用例关注点，直接短路（真实实现依赖 volume_manager）
    gen._resolve_volume_id = AsyncMock(return_value=None)
    return gen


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
