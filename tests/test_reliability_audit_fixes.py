from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_sqlite_characters_available_without_index_and_isolated(monkeypatch):
    from contextlib import contextmanager
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.models import Base, Entity, Alias
    import app.rag.engine as module

    database = create_engine("sqlite://")
    Base.metadata.create_all(database)
    @contextmanager
    def get_session():
        with Session(database) as session:
            yield session
    with get_session() as session:
        for ident, project, kind, name in [
            ("a", "p", "character", "林砚"), ("b", "p", "character", "墨青"),
            ("c", "q", "character", "外部角色"), ("d", "p", "location", "城门"),
        ]:
            session.add(Entity(entity_id=ident, project_id=project,
                               entity_type=kind, name=name, description="最新角色描述"))
        session.add(Alias(alias_id="alias", entity_id="b", alias="小青"))
        session.commit()
    engine = module.RAGEngine.__new__(module.RAGEngine)
    engine.db = SimpleNamespace(get_session=get_session)
    engine._get_embedding = AsyncMock(side_effect=RuntimeError("向量不可用"))
    def unavailable(*args):
        raise RuntimeError("排序不可用")
    monkeypatch.setattr(module, "embed_texts", unavailable)
    try:
        result = await engine.retrieve_characters("p", "小青下一章怎么办", top_k=1)
        assert result[0]["metadata"]["entity_id"] == "b"
        assert result[0]["distance"] is None
        assert len(await engine.retrieve_characters("p", "", top_k=10)) == 2
        assert await engine.retrieve_characters("q-missing", "", top_k=10) == []
        assert await engine.retrieve_characters("p", "", top_k=0) == []
        context = await engine.retrieve_project_context("p", "小青", include_outline=False)
        assert len(context["characters"]) == 2
        assert context["characters"][0]["metadata"]["entity_id"] == "b"
        context = await engine.retrieve_project_context(
            "p", "小青", include_outline=False, include_characters=False)
        assert context["characters"] == []
        with get_session() as session:
            session.query(Entity).filter_by(entity_id="b").update({"description": "修改后的描述"})
            session.commit()
        assert "修改后的描述" in (await engine.retrieve_characters("p", "小青"))[0]["content"]
        monkeypatch.setattr(module, "embed_texts", lambda texts: [[1., 0.], [0., 1.], [1., 0.]])
        assert (await engine.retrieve_characters("p", "找个勇敢的人", 1))[0]["metadata"]["entity_id"] == "b"
    finally:
        database.dispose()


@pytest.mark.asyncio
async def test_outline_reads_latest_sqlite_even_without_vectors():
    from contextlib import contextmanager
    from datetime import datetime
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.models import Base, Outline
    from app.rag.engine import RAGEngine

    database = create_engine("sqlite://")
    Base.metadata.create_all(database)
    @contextmanager
    def get_session():
        with Session(database) as session:
            yield session
    with get_session() as session:
        for ident, project, year, content in [
            ("old", "p", 2020, "旧总纲"),
            ("new", "p", 2021, "编辑器最新总纲"),
            ("other", "q", 2022, "别的项目"),
        ]:
            session.add(Outline(outline_id=ident, project_id=project, title=ident,
                                content=content, created_at=datetime(year, 1, 1)))
        session.commit()
    engine = RAGEngine.__new__(RAGEngine)
    engine.db = SimpleNamespace(get_session=get_session)
    engine._get_embedding = AsyncMock(side_effect=RuntimeError("向量服务不可用"))
    try:
        result = await engine.retrieve_project_context("p", "剧情")
        assert len(result["outline"]) == 1
        assert "编辑器最新总纲" in result["outline"][0]["content"]
        assert result["outline"][0]["metadata"]["outline_id"] == "new"
        assert not (await engine.retrieve_project_context("missing", "剧情"))["outline"]
        assert not (await engine.retrieve_project_context("p", "剧情", include_outline=False))["outline"]
        from unittest.mock import Mock
        collection = Mock()
        engine._get_collection = Mock(return_value=collection)
        engine._get_embedding = AsyncMock(return_value=[0.6, 0.8])
        assert await engine.sync_outline_index("p")
        assert await engine.sync_outline_index("p")
        assert not await engine.sync_outline_index("missing")
        assert collection.upsert.call_count == 2
        args = collection.upsert.call_args.kwargs
        assert args["ids"] == ["new"]
        assert "编辑器最新总纲" in args["documents"][0]
        assert args["embeddings"] == [[0.6, 0.8]]
    finally:
        database.dispose()


@pytest.mark.asyncio
async def test_outline_index_uses_shared_embedding_and_upsert():
    from unittest.mock import Mock
    from app.services.project_manager import ProjectManager
    manager = ProjectManager.__new__(ProjectManager)
    collection = Mock()
    manager.rag_engine = SimpleNamespace(
        _get_embedding=AsyncMock(return_value=[0.6, 0.8]),
        chroma_client=SimpleNamespace(get_or_create_collection=Mock(return_value=collection)),
    )
    outline = SimpleNamespace(outline_id="o", title="总纲", theme="代价",
                              core_conflict="守城", sections=[])
    await manager._index_outline("p", outline)
    manager.rag_engine._get_embedding.assert_awaited_once()
    assert collection.upsert.call_args.kwargs["embeddings"] == [[0.6, 0.8]]


class _Collection:
    def __init__(self, kind, calls):
        self.kind = kind
        self.calls = calls

    def query(self, **kwargs):
        self.calls.append((self.kind, kwargs.get("where")))
        if self.kind == "characters":
            return {"documents": [["角色卡"]], "metadatas": [[{"type": "character"}]]}
        if self.kind == "config":
            return {"documents": [["项目配置"]], "metadatas": [[{"type": "config"}]]}
        if (kwargs.get("where") or {}).get("type") == "outline":
            return {"documents": [["总纲"]], "metadatas": [[{"type": "outline"}]]}
        return {"documents": [["章节摘要"]], "metadatas": [[{"type": "summary"}]]}


@pytest.mark.asyncio
async def test_project_context_reads_the_collections_that_indexers_write():
    from app.rag.engine import RAGEngine

    calls = []
    engine = RAGEngine.__new__(RAGEngine)
    engine._get_embedding = AsyncMock(return_value=[0.1])

    def get_collection(name):
        calls.append(("name", name))
        if name.endswith("_characters"):
            return _Collection("characters", calls)
        if name.endswith("_config"):
            return _Collection("config", calls)
        if name.endswith("_content"):
            return _Collection("content", calls)
        raise AssertionError(f"读取了不存在的集合: {name}")

    engine._get_collection = get_collection
    result = await engine.retrieve_project_context("p", "墨笑", top_k=2)

    names = [value for kind, value in calls if kind == "name"]
    assert names == ["project_p_characters", "project_p_content", "project_p_config"]
    assert result["characters"] and result["outline"] and result["chapters"] and result["settings"]


@pytest.mark.asyncio
async def test_existing_database_preconditions_do_not_need_regeneration_in_same_plan():
    import app.tools.execute_tools  # 注册工具
    from app.core.plan_execute import validate_plan_node

    result = await validate_plan_node({
        "plan": [{
            "step": 1, "tool": "generate_chapter_outline",
            "args": {"project_id": "p", "chapter_number": 6}, "permission_level": 2,
        }],
        "plan_retry_count": 0,
    })

    assert result["plan_valid"] is True


class _ChapterSession:
    def __init__(self, row):
        self.row = row
        self.result = row

    def query(self, model, *args):
        self.result = self.row if getattr(model, "__name__", "") == "Chapter" else None
        return self

    def filter_by(self, **kwargs):
        return self

    def join(self, *args):
        return self

    def filter(self, *args):
        return self

    def first(self):
        return self.result

    def expunge_all(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.mark.asyncio
async def test_conversation_generation_rejects_placeholder_outline():
    from app.tools.execute_tools import generate_chapter_content
    from app.tools.query_tools import set_services

    markdown = "## 本章目标\n\n第6章核心剧情推进\n\n## 核心冲突\n\n主角面临挑战\n\n## 关键场景\n\n1. 第6章关键场景"
    context_agent = SimpleNamespace(generate_writing_brief=AsyncMock(return_value={
        "task_brief": {"core_mission": {"goal": "占位目标"}}, "formatted_output": "任务书",
    }))
    set_services({
        "db": SimpleNamespace(get_session=lambda: _ChapterSession(SimpleNamespace(chapter_outline=markdown))),
        "chapter_generator": SimpleNamespace(context_agent=context_agent, upsert_chapter=AsyncMock()),
        "llm_client": SimpleNamespace(generate=AsyncMock(return_value="正文")),
    })
    try:
        result = await generate_chapter_content.ainvoke({"project_id": "p", "chapter_number": 6})
    finally:
        set_services({})

    assert "章纲无效" in result
    context_agent.generate_writing_brief.assert_not_awaited()


@pytest.mark.asyncio
async def test_conversation_generation_passes_parsed_outline_to_brief():
    from app.tools.execute_tools import generate_chapter_content
    from app.tools.query_tools import set_services

    outline = {
        "goal": "夺回粮车", "conflict": "粮车是诱饵", "key_scenes": ["查名单", "诱敌", "守城"],
        "pov_character": "林砚", "locations": ["城门"], "word_budget": 3500,
        "pacing_label": "quest",
    }
    context_agent = SimpleNamespace(generate_writing_brief=AsyncMock(return_value={
        "task_brief": {"core_mission": {"goal": "夺回粮车"}}, "formatted_output": "任务书",
    }))
    chapter_gen = SimpleNamespace(context_agent=context_agent, upsert_chapter=AsyncMock())
    llm = SimpleNamespace(generate=AsyncMock(return_value="正文"))
    set_services({
        "db": SimpleNamespace(get_session=lambda: _ChapterSession(SimpleNamespace(chapter_outline=outline))),
        "chapter_generator": chapter_gen, "llm_client": llm,
    })
    try:
        result = await generate_chapter_content.ainvoke({"project_id": "p", "chapter_number": 6})
    finally:
        set_services({})

    assert "生成完成" in result
    assert context_agent.generate_writing_brief.await_args.kwargs["chapter_outline"] == outline
