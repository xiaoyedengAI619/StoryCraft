"""`upsert_chapter` 的落库基准：生成过程中别人写了新稿 → 拒绝落库（Codex 2026-09 P1）。

流式生成的时间窗口很长（几分钟）。旧实现只在**流开始之前**校验一次 `expected_revision`，
等到正文生成完、`upsert_chapter` 落库时，编辑器或 AI 完全可能已经写进新内容——
于是"校验通过"的那一版把新稿整章盖掉。这条窗口靠"写前检查一次"挡不住，
检查必须放在**落库那一刻、同一个事务里、正文落盘之前**。

本文件的不变量：
1. 期间被改过 → `StaleRevisionError`，**一个字节都不写**（当前正文、版本数、字数都不变）；
2. 期间被删除 → 同样拒绝（删了又建出来的那一章不是调用方读的那一章）；
3. 读到的是"还不存在"（`expect_new=True`）而落库时已存在 → 拒绝，不覆盖别人新建的正文；
4. 基准对得上时照常写入，并落成新的不可变版本。
"""
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock
from types import SimpleNamespace
import json

import pytest

from app.core.read_budget import chapter_revision
from app.db import DatabaseManager
from app.db.models import Chapter as DBChapter, ChapterVersion, Project
from app.services.chapter_generator import ChapterGenerator
from app.services.chapter_store import ChapterStore, StaleRevisionError


@pytest.fixture
def workdir(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_upsert_base_", dir=base))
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


def _generator(db) -> ChapterGenerator:
    gen = ChapterGenerator.__new__(ChapterGenerator)
    gen.db = db
    gen._resolve_volume_id = AsyncMock(return_value=None)
    return gen


def _chapter_id(db, number: int) -> str:
    with db.get_session() as session:
        return (
            session.query(DBChapter)
            .filter_by(project_id="p", chapter_number=number)
            .first()
            .chapter_id
        )


def _snapshot(db, number: int) -> tuple[str, str, int, int]:
    """当前正文（走指针）、指针路径、版本条数、字数"""
    with db.get_session() as session:
        row = (
            session.query(DBChapter)
            .filter_by(project_id="p", chapter_number=number)
            .first()
        )
        if row is None:
            return ("<无这一章>", "", 0, 0)
        content = ChapterStore.current_content(row)
        versions = (
            session.query(ChapterVersion).filter_by(chapter_id=row.chapter_id).count()
        )
        return (content, row.file_path, versions, row.word_count)


@pytest.mark.parametrize("phase", ["brief", "body"])
@pytest.mark.parametrize("replace_identity", [False, True])
async def test_generation_tool_keeps_base_from_before_llm(workdir, phase, replace_identity):
    """简报或正文生成期间的修改/同文重建，均不能被迟到生成稿覆盖。"""
    from app.tools.execute_tools import generate_chapter_content
    from app.tools.query_tools import set_services
    db = _db(workdir)
    try:
        gen = _generator(db)
        outline = {"goal": "夺回粮车", "conflict": "粮车是诱饵", "key_scenes": ["查名单", "诱敌", "守城"],
                   "pov_character": "林砚", "locations": ["城门"], "word_budget": 3500, "pacing_label": "quest"}
        old_id = await gen.upsert_chapter("p", 1, "第一章", "原稿", chapter_outline=json.dumps(outline))
        before = None

        async def change():
            nonlocal before
            if replace_identity:
                await gen.delete_chapter(old_id)
            await gen.upsert_chapter("p", 1, "第一章", "原稿" if replace_identity else "作者新稿")
            before = _snapshot(db, 1)

        async def brief(**kwargs):
            if phase == "brief":
                await change()
            return {"task_brief": {"core_mission": {"goal": "夺回粮车"}}, "formatted_output": "任务书"}

        async def body(prompt):
            if phase == "body":
                await change()
            return "迟到的生成稿"

        gen.context_agent = SimpleNamespace(generate_writing_brief=brief)
        set_services({"db": db, "chapter_generator": gen, "llm_client": SimpleNamespace(generate=body)})
        result = await generate_chapter_content.ainvoke({"project_id": "p", "chapter_number": 1})
        assert _snapshot(db, 1) == before, result
        assert "生成失败" in result
    finally:
        set_services({})
        db.close()


@pytest.mark.parametrize("change_kind", ["edit", "recreate", "none"])
async def test_outline_stream_saves_against_its_starting_target(workdir, change_kind):
    from app.api.chapter_routes import generate_chapter_outline_sse, GenerateChapterOutlineRequest
    from app.services.chapter_outline_generator import ChapterOutlineGenerator
    db = _db(workdir)
    try:
        gen = _generator(db)
        old_id = await gen.upsert_chapter("p", 1, "第一章", "正文", chapter_outline="原章纲")
        base = await gen.get_chapter(old_id)
        outlines = ChapterOutlineGenerator.__new__(ChapterOutlineGenerator)
        outlines.db = db

        async def generate(**kwargs):
            if change_kind == "edit":
                await gen.update_chapter(old_id, "", chapter_outline="作者的新章纲")
            elif change_kind == "recreate":
                await gen.delete_chapter(old_id)
                await gen.upsert_chapter("p", 1, "第一章", "正文", chapter_outline="原章纲")
            return {"goal": "生成章纲"}

        outlines.generate = generate
        req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            chapter_generator=gen, chapter_outline_generator=outlines)))
        response = await generate_chapter_outline_sse("p", 1, GenerateChapterOutlineRequest(
            chapter_id=old_id, expected_outline_revision=base["outline_revision"]), req)
        events = []
        async for chunk in response.body_iterator:
            events.append(json.loads(chunk.removeprefix("data: ").strip()))
        current = await gen.get_chapter_by_number("p", 1)
        if change_kind == "none":
            assert events[-1]["type"] == "complete"
            assert events[-1]["data"]["chapter_id"] == old_id
            assert events[-1]["data"]["outline_revision"] == current["outline_revision"]
        else:
            assert events[-1]["type"] == "error"
            assert current["chapter_outline"] == ("作者的新章纲" if change_kind == "edit" else "原章纲")
    finally:
        db.close()


async def test_content_changed_during_generation_is_refused(workdir):
    """复现：读 v1 → 生成期间别人写 v2 → 生成结果不该落库。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        base = chapter_revision(_snapshot(db, 1)[0])          # 生成开始前读到的指纹

        # 生成期间：编辑器/AI 写入了新稿
        await gen.upsert_chapter("p", 1, "第 1 章", "别人刚写的新稿")
        before = _snapshot(db, 1)

        with pytest.raises(StaleRevisionError):
            await gen.upsert_chapter(
                "p", 1, "第 1 章", "生成出来的整章新内容", expected_revision=base
            )

        assert _snapshot(db, 1) == before, "基准过期却写进去了（新稿被整章覆盖）"
        assert _snapshot(db, 1)[0].endswith("别人刚写的新稿")
    finally:
        db.close()


async def test_matching_base_still_writes(workdir):
    """基准没变 → 正常落库，并新增一个版本。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        base = chapter_revision(_snapshot(db, 1)[0])

        await gen.upsert_chapter("p", 1, "第 1 章", "生成结果", expected_revision=base)

        content, _path, versions, _wc = _snapshot(db, 1)
        assert content.endswith("生成结果")
        assert versions == 2
    finally:
        db.close()


async def test_identity_change_with_same_content_is_refused(workdir):
    """复现（Codex 2026-09 P1）：删掉旧章 → 同章号、**相同正文**重建 →
    旧生成任务仍通过指纹校验，结果落进**新章节 ID**。

    指纹是内容哈希，重建章的内容一模一样，所以"只比指纹"挡不住换对象；
    必须在生成开始时记下 `chapter_id`，落库时同时核对身份与版本。
    """
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        base_id = _chapter_id(db, 1)
        base_rev = chapter_revision(_snapshot(db, 1)[0])

        # 生成期间：删除旧章，同章号、同内容重建（回收站恢复或别的会话重建）
        await gen.delete_chapter(base_id)
        new_id = await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        assert new_id != base_id, "前置条件：重建出来的是另一个 chapter_id"
        assert chapter_revision(_snapshot(db, 1)[0]) == base_rev, "前置条件：内容指纹相同"
        before = _snapshot(db, 1)

        with pytest.raises(StaleRevisionError):
            await gen.upsert_chapter(
                "p", 1, "第 1 章", "生成出来的整章新内容",
                expected_revision=base_rev, expected_chapter_id=base_id,
            )

        assert _snapshot(db, 1) == before, "生成结果被写进了重建出来的新章节"
    finally:
        db.close()


async def test_matching_identity_still_writes(workdir):
    """身份与版本都对得上 → 照常写入（保护不能把正常保存挡死）。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        base_id = _chapter_id(db, 1)
        base_rev = chapter_revision(_snapshot(db, 1)[0])

        await gen.upsert_chapter(
            "p", 1, "第 1 章", "生成结果",
            expected_revision=base_rev, expected_chapter_id=base_id,
        )

        assert _snapshot(db, 1)[0].endswith("生成结果")
    finally:
        db.close()


async def test_chapter_deleted_during_generation_is_refused(workdir):
    """期间被删除 → 拒绝写入（照旧写等于把章节以"新增"的方式重建，归属已变）。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 1, "第 1 章", "第一版正文")
        base = chapter_revision(_snapshot(db, 1)[0])

        await gen.delete_chapter(_chapter_id(db, 1))

        with pytest.raises(StaleRevisionError):
            await gen.upsert_chapter("p", 1, "第 1 章", "生成结果", expected_revision=base)

        assert _snapshot(db, 1)[0] == "<无这一章>", "已删章节被生成结果悄悄重建了"
    finally:
        db.close()


async def test_expect_new_refuses_when_chapter_appeared(workdir):
    """读到"这一章不存在"，落库时已存在 → 拒绝，不覆盖别人新建的正文。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 3, "第 3 章", "别人抢先写的正文")
        before = _snapshot(db, 3)

        with pytest.raises(StaleRevisionError):
            await gen.upsert_chapter("p", 3, "第 3 章", "生成结果", expect_new=True)

        assert _snapshot(db, 3) == before
    finally:
        db.close()


async def test_expect_new_writes_when_still_absent(workdir):
    """读到"不存在"且落库时仍不存在 → 正常新建。"""
    db = _db(workdir)
    try:
        gen = _generator(db)
        await gen.upsert_chapter("p", 4, "第 4 章", "生成结果", expect_new=True)

        content, _path, versions, _wc = _snapshot(db, 4)
        assert content.endswith("生成结果")
        assert versions == 1
    finally:
        db.close()
