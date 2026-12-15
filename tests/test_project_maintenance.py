"""项目维护类不变量（Codex 2026-09 P2 #15 / #17）。

- **#17 删除项目要连关联记录一起清掉**：旧实现先把 Chapter 删掉、再 `query(Chapter.chapter_id)`
  取 ID 补删 ReviewMetric —— 那时章节已经没了，取到空列表，于是 reviews / scenes /
  关系事件 / 状态变更全成孤儿（探针里"删除成功，但 reviews、scenes 各残留一条"）。
- **#15 章纲落库失败必须能被上层看见**：`save_chapter_outline` 在"找不到这一章"或写库
  异常时返回 False；细纲 SSE 路由现在据此发 `warning` 事件、complete 里带
  `persisted: false`，不再显示"生成完成"却什么都没存。
"""
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from app.db import DatabaseManager
from app.db.models import (
    Alias, Chapter, Entity, Project, RelationshipEvent, ReviewMetric, Scene, StateChange,
)
from app.services.chapter_outline_generator import ChapterOutlineGenerator
from app.services.project_manager import ProjectManager


@pytest.fixture
def workdir(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    base = Path.cwd() / "data"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="sc_delete_project_", dir=base))
    try:
        yield path
    finally:
        os.chdir(base.parent)
        shutil.rmtree(path, ignore_errors=True)


def _seed(db):
    """一个项目 + 一章 + 场景 + 审查指标 + 关系事件 + 状态变更。"""
    with db.get_session() as session:
        session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
        session.add(Chapter(
            chapter_id="c1", project_id="p", chapter_number=1, title="第 1 章",
            status="completed", word_count=10, file_path="",
        ))
        session.add(Scene(scene_id="s1", chapter_id="c1", scene_number=1, description="开场"))
        session.add(ReviewMetric(metric_id="m1", chapter_id="c1", pacing_score=80.0))
        session.add(RelationshipEvent(event_id="e1", relationship_id="r1", chapter_id="c1",
                                      event_type="interaction"))
        session.add(Entity(entity_id="ent1", project_id="p", entity_type="character", name="小明"))
        session.add(StateChange(
            change_id="sc1", entity_id="ent1", chapter_id="c1",
            change_type="status", new_value="负伤",
        ))


def _counts(db) -> dict:
    with db.get_session() as session:
        return {
            "chapters": session.query(Chapter).count(),
            "scenes": session.query(Scene).count(),
            "metrics": session.query(ReviewMetric).count(),
            "events": session.query(RelationshipEvent).count(),
            "state_changes": session.query(StateChange).count(),
            "entities": session.query(Entity).count(),
            "projects": session.query(Project).count(),
        }


async def test_outline_generation_rejects_replacement(workdir):
    from unittest.mock import AsyncMock
    from app.tools.execute_tools import generate_chapter_outline
    from app.tools.query_tools import set_services
    db = DatabaseManager(str(workdir / "storycraft.db"))
    try:
        _seed(db)
        gen = ChapterOutlineGenerator(None, db)
        async def replace(**kwargs):
            with db.get_session() as s:
                s.query(Chapter).filter_by(chapter_id="c1").update({"chapter_id":"replacement", "chapter_outline":"新稿"})
            return {"goal":"旧稿"}
        gen.generate = AsyncMock(side_effect=replace)
        set_services({"chapter_outline_generator":gen, "db":db})
        await generate_chapter_outline.ainvoke({"project_id":"p", "chapter_number":1})
        with db.get_session() as s:
            assert s.get(Chapter, "replacement").chapter_outline == "新稿"
    finally:
        set_services({})
        db.close()


@pytest.mark.parametrize("concurrent", [True, False])
async def test_outline_commit_uses_actual_state(workdir, concurrent):
    from app.db.models import Outline
    from app.tools.execute_tools import update_outline, _outline_revision
    from app.tools.query_tools import set_services
    from types import SimpleNamespace
    db = DatabaseManager(str(workdir / "storycraft.db"))
    try:
        _seed(db)
        with db.get_session() as s:
            s.add(Outline(outline_id="o", project_id="p", title="标题", theme="旧", sections=[]))
        async def generate(*args, **kwargs):
            if concurrent:
                with db.get_session() as s:
                    s.get(Outline, "o").theme = "人工"
            return '{"theme":"新"}'
        set_services({"db":db, "llm_client":SimpleNamespace(generate=generate)})
        result = await update_outline.ainvoke({"project_id":"p", "user_request":"改主题"})
        with db.get_session() as s:
            assert s.get(Outline,"o").theme == ("人工" if concurrent else "新")
        if not concurrent:
            assert _outline_revision(dict(title="标题", theme="新", core_conflict="", sections=[], content="")) in result
    finally:
        set_services({})
        db.close()


async def test_delete_project_removes_related_rows(workdir):
    os.chdir(workdir)
    db = DatabaseManager(str(workdir / "storycraft.db"))
    try:
        _seed(db)
        with db.get_session() as s:
            s.add(Alias(alias_id="a", entity_id="ent1", alias="小名"))
        before = _counts(db)
        assert before["scenes"] == 1 and before["metrics"] == 1 and before["state_changes"] == 1

        manager = ProjectManager(db, rag_engine=None)
        assert await manager.delete_project("p") is True

        after = _counts(db)
        with db.get_session() as s:
            assert s.query(Alias).count() == 0
        assert after == {
            "chapters": 0, "scenes": 0, "metrics": 0,
            "events": 0, "state_changes": 0, "entities": 0, "projects": 0,
        }, f"删除项目后仍有残留关联记录: {after}"
    finally:
        db.close()


async def test_save_chapter_outline_reports_failure_for_missing_chapter(workdir):
    """章纲落库失败必须是**可判断的 False**（细纲 SSE 路由据此上报，而不是当成功）。"""
    os.chdir(workdir)
    db = DatabaseManager(str(workdir / "storycraft.db"))
    try:
        with db.get_session() as session:
            session.add(Project(project_id="p", user_id="u", title="测试", status="active", config={}))
            session.add(Chapter(
                chapter_id="c1", project_id="p", chapter_number=1, title="第 1 章",
                status="draft", word_count=0, file_path="",
            ))

        gen = ChapterOutlineGenerator.__new__(ChapterOutlineGenerator)
        gen.db = db
        outline = {"goal": "目标", "conflict": "冲突"}

        assert await gen.save_chapter_outline("p", 1, outline) is True
        # 章节不存在（例如大纲里写了第 99 章）→ 必须返回 False，而不是悄悄当成功
        assert await gen.save_chapter_outline("p", 99, outline) is False

        with db.get_session() as session:
            assert session.query(Chapter).filter_by(chapter_id="c1").first().chapter_outline == outline
    finally:
        db.close()
