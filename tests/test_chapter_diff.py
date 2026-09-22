"""正文改动前后对比（diff）与版本对比接口的回归测试。

用户需求：AI 改完正文后要能像审代码一样看到"改了哪里"，
而不是只收到一句"已更新，字数 3658 → 5571"。
"""
import difflib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.core.text_diff import diff_report, diff_summary
from app.core import plan_view


OLD = """# 第 1 章

行刑室的水泥墙面上有一道裂缝，从天花板一直延伸到墨笑脚边。

他盯着那道裂缝看了三秒，觉得它像一张笑歪的嘴。
"""

NEW = """# 第 1 章

行刑室的水泥墙上有一道裂缝，从天花板一路蜿蜒到墨笑脚边。

裂缝里积着陈年的水渍，泛出病态的黄褐色。

他盯着那道裂缝看了三秒，觉得它像一张笑歪的嘴。
"""


# ── diff 引擎 ──


def test_diff_report_counts_added_and_removed():
    report = diff_report(OLD, NEW)
    assert report["before_chars"] == len(OLD) and report["after_chars"] == len(NEW)
    assert report["added_lines"] >= 2 and report["removed_lines"] >= 1
    assert report["added_chars"] > 0 and report["removed_chars"] > 0
    assert report["unchanged"] is False
    added = "\n".join(line["text"] for line in report["lines"] if line["op"] == "+")
    removed = "\n".join(line["text"] for line in report["lines"] if line["op"] == "-")
    # 具体改动要出现在正确的方向上：改后的措辞在"新增"，改前的措辞在"删除"
    assert "蜿蜒" in added and "延伸" in removed
    assert "水渍" in added  # 新插入的段落


def test_diff_report_marks_unchanged():
    report = diff_report(OLD, OLD)
    assert report["unchanged"] is True
    assert diff_summary(report) == "正文没有变化"


def test_diff_report_gives_intraline_segments():
    """中文是长段落：行级 diff 会把整段标成删+加，看不出段内改了哪几个字。"""
    report = diff_report(OLD, NEW)
    pairs = report["pairs"]
    assert pairs, "替换行必须给出行内对照"
    segments = pairs[0]["segments"]
    assert {s["op"] for s in segments} & {"-", "+"}
    # 相同片段也要保留，否则用户看不出"哪部分没动"
    assert len(segments) >= 2


def test_diff_report_truncates_long_output():
    old = "\n".join(f"旧第{i}段" + "甲" * 200 for i in range(60))
    new = "\n".join(f"新第{i}段" + "乙" * 200 for i in range(60))
    report = diff_report(old, new, max_unified_chars=500)
    assert report["truncated"] is True
    assert "已截断" in report["unified"]
    assert len(report["unified"]) < 700


def test_diff_summary_is_readable():
    summary = diff_summary(diff_report(OLD, NEW))
    assert "改动：" in summary and "字" in summary


# ── 视图层：对比能进轨迹/接口 ──


def test_trace_view_exposes_diff():
    view = plan_view.trace_view([{
        "tool": "apply_chapter_patch", "args": {"chapter_number": 1},
        "result": "已保存", "status": "done",
        "data": {"diff": diff_report(OLD, NEW)},
    }])
    diff = view[0]["diff"]
    assert diff["added_lines"] >= 2
    assert any(line["op"] == "+" for line in diff["lines"])
    assert diff["truncated"] is False


def test_diff_view_skips_unchanged_and_bounds_size():
    assert plan_view.diff_view(None) is None
    assert plan_view.diff_view({"unchanged": True, "lines": []}) is None

    big = diff_report("\n".join("旧" * 100 for _ in range(200)),
                      "\n".join("新" * 100 for _ in range(200)))
    view = plan_view.diff_view(big)
    total = sum(len(line["text"]) for line in view["lines"])
    assert total <= plan_view.DIFF_MAX_CHARS
    assert view["truncated"] is True


# ── 工具回执里带对比 ──


async def test_patch_tool_returns_diff(monkeypatch):
    from app.tools import patch_tools
    from app.tools.patch_tools import apply_chapter_patch

    before = "第一段原文。\n\n第二段原文。"
    chapter_gen = SimpleNamespace(
        get_chapter_by_number=AsyncMock(return_value={
            "chapter_id": "c1", "chapter_number": 1, "content": before, "word_count": len(before),
        }),
        update_chapter=AsyncMock(return_value={"word_count": len(before) + 6}),
    )
    monkeypatch.setattr(patch_tools, "_svc", lambda: {"chapter_generator": chapter_gen})

    edits = "<<<<<<< SEARCH\n第二段原文。\n=======\n第二段改好了，还加了一句。\n>>>>>>> REPLACE"
    raw = await apply_chapter_patch.ainvoke({
        "project_id": "p", "chapter_number": 1, "edits": edits,
        "expected_revision": "rev1",
    })

    from app.tools.results import display_text, parse_receipt
    receipt = parse_receipt(raw)
    assert receipt is not None and receipt.status == "success"
    assert receipt.data["diff"]["added_lines"] >= 1
    assert "改动：" in display_text(raw)


async def test_update_content_tool_returns_diff(monkeypatch):
    from app.tools import execute_tools
    from app.tools.execute_tools import update_chapter_content

    before = "旧的整章正文。"
    chapter_gen = SimpleNamespace(
        get_chapter_by_number=AsyncMock(return_value={
            "chapter_id": "c1", "chapter_number": 2, "content": before, "word_count": len(before),
        }),
        update_chapter=AsyncMock(return_value={"word_count": 12}),
    )
    monkeypatch.setattr(execute_tools, "_services", lambda: {"chapter_generator": chapter_gen})

    raw = await update_chapter_content.ainvoke({
        "project_id": "p", "chapter_number": 2, "content": "新的整章正文，写得更长一些。",
        "expected_revision": "rev1",
    })
    from app.tools.results import parse_receipt
    receipt = parse_receipt(raw)
    assert receipt.status == "success"
    assert receipt.data["diff"]["before_chars"] == len(before)


# ── 版本对比接口 ──


async def test_versions_endpoint_lists_history():
    from app.api import chapter_routes

    generator = SimpleNamespace(list_versions=AsyncMock(return_value=[
        {"version_number": 2, "word_count": 5571, "change_summary": "覆盖保存前的自动快照"},
    ]))
    result = await chapter_routes.list_chapter_versions("p", 1, generator=generator)
    assert result["data"]["versions"][0]["word_count"] == 5571


async def test_versions_diff_endpoint_reports_changes():
    from app.api import chapter_routes

    generator = SimpleNamespace(
        get_version_content=AsyncMock(return_value=OLD),
        get_chapter_by_number=AsyncMock(return_value={"content": NEW}),
    )
    result = await chapter_routes.diff_chapter_versions("p", 1, from_version=3, generator=generator)
    data = result["data"]
    assert data["before"] == "v3" and data["after"] == "当前正文"
    assert data["diff"]["added_lines"] >= 2
    assert "改动：" in data["summary"]


async def test_versions_diff_requires_from_version():
    from app.api import chapter_routes

    with pytest.raises(HTTPException) as exc:
        await chapter_routes.diff_chapter_versions("p", 1, from_version=0, generator=SimpleNamespace())
    assert exc.value.status_code == 400


async def test_versions_diff_unknown_version_is_404():
    from app.api import chapter_routes

    generator = SimpleNamespace(
        get_version_content=AsyncMock(side_effect=ValueError("第 1 章没有 v9 版本")),
    )
    with pytest.raises(HTTPException) as exc:
        await chapter_routes.diff_chapter_versions("p", 1, from_version=9, generator=generator)
    assert exc.value.status_code == 404
    assert "v9" in exc.value.detail


def test_stored_version_can_be_diffed_against_current_real_sqlite():
    """用真 SQLite 复核一遍：存进去的版本内容能和当前正文对比出改动。

    工作目录建在仓库内（data/ 已被 .gitignore 忽略）——系统临时根目录
    （%TEMP%\\pytest-of-*）在本机有历史权限残留，用不了（见 test_chapter_save_snapshot.py）。
    """
    import shutil
    import tempfile
    from pathlib import Path

    from app.db import DatabaseManager
    from app.db.models import Chapter as DBChapter, ChapterVersion, Project

    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="sc_diff_", dir=base))

    db = DatabaseManager(str(workdir / "diff.db"))
    try:
        with db.get_session() as session:
            session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
            session.add(DBChapter(
                chapter_id="c1", project_id="p", chapter_number=1, title="第1章",
                status="completed", word_count=len(OLD), file_path="",
            ))
            session.add(ChapterVersion(
                version_id="ver_1", chapter_id="c1", project_id="p", chapter_number=1,
                version_number=1, content=OLD, word_count=len(OLD),
                change_summary="覆盖保存前的自动快照",
            ))
        with db.get_session() as session:
            # 内容必须在会话内取出：会话关闭后 ORM 实例会 detached，再访问属性会抛异常
            stored = session.query(ChapterVersion).filter_by(version_id="ver_1").first()
            stored_content = stored.content or ""
        report = diff_report(stored_content, NEW)
        assert report["added_lines"] >= 2
        assert difflib.SequenceMatcher(None, stored_content, NEW).ratio() > 0.8
    finally:
        db.close()
        shutil.rmtree(workdir, ignore_errors=True)
