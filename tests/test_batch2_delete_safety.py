"""批次 2「保存基础」的第一步验收：删除章节不得先毁正文。

不变量：**数据库提交失败时，正文必须仍然可读**。
以前的实现是先 `unlink()` 删文件、再删数据库记录，提交失败（外键挡住）就会出现
"接口报删除失败、章节记录还在、正文文件没了"的不可逆丢稿。
"""
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.chapter_generator import ChapterGenerator


class _BoomOnCommitSession:
    """模拟数据库提交失败（例如 review_metrics 外键挡住删除）。"""

    def __init__(self, chapter):
        self._chapter = chapter

    def add(self, obj):
        pass

    def query(self, *a, **k):
        if a[0].__name__ == 'ChapterVersion':
            query = MagicMock()
            query.filter_by.return_value.order_by.return_value.first.return_value = None
            return query
        return SimpleNamespace(filter_by=lambda **kw: SimpleNamespace(first=lambda: self._chapter))

    def delete(self, obj):
        pass

    def commit(self):
        raise RuntimeError("FOREIGN KEY constraint failed")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def workdir():
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_delete_", dir=base))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


async def test_delete_keeps_file_when_db_commit_fails(workdir):
    chapter_file = workdir / "chapter_0001.md"
    chapter_file.write_text("# 第 1 章\n\n不能丢的正文。", encoding="utf-8")
    chapter = SimpleNamespace(chapter_id="c1", project_id="p", file_path=str(chapter_file),
                              chapter_number=1, title="标题", chapter_outline=None)

    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = SimpleNamespace(get_session=lambda: _BoomOnCommitSession(chapter))

    with pytest.raises(RuntimeError):
        await gen.delete_chapter("c1")

    assert chapter_file.exists(), "数据库删除失败，正文却被删了（不可逆丢稿）"
    assert "不能丢的正文" in chapter_file.read_text(encoding="utf-8")


async def test_delete_keeps_content_files_and_removes_only_record(workdir):
    """删除只删记录：正文文件（现在是**版本文件**）必须原地保留。

    旧行为是提交成功后 `unlink()` 掉 `file_path`。新存储模型下 `file_path` 指向的
    就是一份版本文件，删掉等于删掉最新版本，与"版本历史保留、删错可找回"自相矛盾。
    """
    chapter_file = workdir / "chapter_0002.md"
    chapter_file.write_text("# 第 2 章\n\n正文。", encoding="utf-8")
    chapter = SimpleNamespace(chapter_id="c2", project_id="p", file_path=str(chapter_file),
                              chapter_number=2, title="标题", chapter_outline=None)

    session = MagicMock()
    session.query.return_value.filter_by.return_value.first.return_value = chapter
    session.query.return_value.filter_by.return_value.order_by.return_value.first.return_value = None
    session.__enter__ = lambda self: self
    session.__exit__ = lambda self, *a: False
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = SimpleNamespace(get_session=lambda: session)

    assert await gen.delete_chapter("c2") is True
    session.commit.assert_called_once()
    session.delete.assert_called_once_with(chapter)
    assert chapter_file.exists(), "正文文件被删了——版本文件就是恢复凭据，不能删"
    assert chapter_file.read_text(encoding="utf-8") == "# 第 2 章\n\n正文。"


async def test_delete_reports_unknown_chapter(workdir):
    session = MagicMock()
    session.query.return_value.filter_by.return_value.first.return_value = None
    session.__enter__ = lambda self: self
    session.__exit__ = lambda self, *a: False
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = SimpleNamespace(get_session=lambda: session)
    assert await gen.delete_chapter("missing") is False
