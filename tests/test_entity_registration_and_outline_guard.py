"""防幻觉定律③的硬约束与大纲写入保护（审计 S4/S5）。

S4 定律③"新实体必须注册"过去只靠提示词运气：
  - 模型可以把新角色写进 update_outline / update_project_config 的文本里交差；
  - 实体类型没有白名单，写成"角色""Character"照样落库，但全项目都是按
    "character" 精确过滤的（角色名单、关系分析、故事诊断、审查）→ 永远查不到它。
S5 update_outline 是整体重写且无版本校验：基于旧内容生成的改写会覆盖别处的修改。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.entity_manager import ENTITY_TYPES, normalize_entity_type


# ── S4：实体类型白名单 + 归一 ──

@pytest.mark.parametrize("raw,expected", [
    ("角色", "character"),
    ("人物", "character"),
    ("Character", "character"),
    ("character", "character"),
    ("地点", "location"),
    ("场景", "location"),
    ("物品", "item"),
    ("道具", "item"),
    ("势力", "faction"),
    ("组织", "organization"),
    ("设定", "concept"),
    ("剧情", "event"),
])
def test_entity_types_are_normalised(raw, expected):
    normalised, known = normalize_entity_type(raw)
    assert normalised == expected and known is True


def test_unknown_entity_type_is_reported_as_unknown():
    normalised, known = normalize_entity_type("玄学分类")
    assert known is False and normalised == "玄学分类"


def test_entity_manager_normalises_type_on_create():
    """即便绕过工具层（脚本/路由）创建，也要归一，否则按类型过滤查不到。"""
    import asyncio

    from app.services.entity_manager import EntityManager

    manager = EntityManager.__new__(EntityManager)
    captured = {}

    class FakeSession:
        def add(self, obj):
            captured["entity_type"] = obj.entity_type

        def query(self, *args, **kwargs):
            # create_entity 现在会先按 (项目, 类型, 名字) 查重（幂等）；这里模拟"没查到"
            return SimpleNamespace(
                filter_by=lambda **kw: SimpleNamespace(first=lambda: None)
            )

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    manager.db = SimpleNamespace(get_session=lambda: FakeSession())
    entity_id = asyncio.run(manager.create_entity("p", "角色", "墨青"))

    assert captured["entity_type"] == "character"
    assert entity_id.startswith("char_")


async def test_create_entity_tool_rejects_unknown_type():
    from app.tools.manage_tools import create_entity
    from app.tools.query_tools import set_services

    entity_mgr = SimpleNamespace(create_entity=AsyncMock(), find_entity_by_name=AsyncMock(return_value=None))
    set_services({"entity_manager": entity_mgr})
    try:
        result = await create_entity.ainvoke({
            "project_id": "p", "entity_type": "玄学分类", "name": "墨青",
        })
    finally:
        set_services({})
    assert "错误" in result
    assert "character" in result          # 报错要给出合法取值，方便模型自我纠正
    entity_mgr.create_entity.assert_not_awaited()


async def test_create_entity_tool_normalises_chinese_type():
    from app.tools.manage_tools import create_entity
    from app.tools.query_tools import set_services

    entity_mgr = SimpleNamespace(
        create_entity=AsyncMock(return_value="char_1"),
        find_entity_by_name=AsyncMock(return_value=None),
    )
    set_services({"entity_manager": entity_mgr})
    try:
        await create_entity.ainvoke({"project_id": "p", "entity_type": "角色", "name": "墨青"})
    finally:
        set_services({})
    assert entity_mgr.create_entity.await_args.kwargs["entity_type"] == "character"


def test_planner_prompt_contains_entity_registration_rules():
    """规划提示词必须写明三条定律，尤其是"禁止用其它工具硬写新实体"。"""
    import inspect

    from app.core import plan_execute

    source = inspect.getsource(plan_execute.make_plan_node)
    assert "新实体必须注册" in source
    assert "create_entity" in source
    assert "禁止" in source and "update_outline" in source


# ── S5：大纲写入的 read-before-write ──

def test_outline_revision_changes_with_content():
    from app.tools.execute_tools import _outline_revision

    base = {"title": "契约者", "theme": "成长", "core_conflict": "守护", "sections": []}
    changed = {**base, "theme": "成长与牺牲"}
    assert _outline_revision(base) == _outline_revision(dict(base))
    assert _outline_revision(base) != _outline_revision(changed)


async def test_update_outline_refuses_stale_revision():
    from app.tools import execute_tools as et
    from app.tools.execute_tools import update_outline
    from app.tools.query_tools import set_services

    class FakeQuery:
        def filter_by(self, **kwargs):
            return self
        def order_by(self, *args):
            return self
        def first(self):
            return SimpleNamespace(
                outline_id="o", content="", title="契约者", theme="成长", core_conflict="守护", sections=[],
            )

    class FakeSession:
        def query(self, *args):
            return FakeQuery()
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    llm_client = SimpleNamespace(chat=AsyncMock(side_effect=AssertionError("陈旧指纹时不应调用模型")))
    set_services({
        "db": SimpleNamespace(get_session=lambda: FakeSession()),
        "llm_client": llm_client,
    })
    try:
        result = await update_outline.ainvoke({
            "project_id": "p",
            "user_request": "把主题改成成长与牺牲",
            "expected_revision": "deadbeef0000",
        })
    finally:
        set_services({})
    assert "已被改动" in result
    llm_client.chat.assert_not_awaited()


def test_get_outline_receipt_includes_revision():
    """读大纲时必须带上指纹，模型才能在后续改写时传回 expected_revision。"""
    import inspect

    from app.tools import query_tools

    source = inspect.getsource(query_tools)
    assert "版本指纹" in source


@pytest.mark.parametrize("index_fails", [False, True])
async def test_update_outline_syncs_index_after_commit(index_fails):
    from unittest.mock import Mock
    from app.tools.execute_tools import update_outline
    from app.tools.query_tools import set_services
    row = SimpleNamespace(outline_id="o", content="", title="总纲", theme="旧主题", core_conflict="守城", sections=[])
    session = Mock()
    session.query.return_value.filter_by.return_value.order_by.return_value.first.return_value = row
    from contextlib import contextmanager
    @contextmanager
    def get_session():
        yield session
    async def sync(project_id):
        assert project_id == "p"
        assert row.theme == "新主题"
        session.commit.assert_called_once()
        if index_fails:
            raise RuntimeError("索引离线")
        return True
    rag = SimpleNamespace(sync_outline_index=AsyncMock(side_effect=sync))
    set_services({
        "db": SimpleNamespace(get_session=get_session),
        "rag_engine": rag,
        "llm_client": SimpleNamespace(generate=AsyncMock(return_value='{"theme":"新主题"}')),
    })
    try:
        result = await update_outline.ainvoke({"project_id": "p", "user_request": "改主题"})
        assert "大纲已更新" in result
        assert ("向量索引同步失败" in result) == index_fails
        rag.sync_outline_index.assert_awaited_once_with("p")
    finally:
        set_services({})
