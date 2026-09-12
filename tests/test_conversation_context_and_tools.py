"""对话 Agent 的上下文裁剪与工具回执回归测试。

背景（真实故障）：用户让对话 Agent 新增角色，Agent 回复「已完成角色新增」，
但同时又向用户索要"角色卡"、并说"你大纲里的核心冲突结尾被截断了（一旦失败世……）"。
两个根因都在这里被钉住：
  1. 上下文被 [:300] 硬切在句子中间，模型误判成"用户的内容坏了"；
  2. 写入类工具的回执只说改了哪些字段、不说改成了什么，模型无法复述自己刚写的内容。
  另外当时根本没有"新增实体"的工具（只有 update_character 改已有角色）。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.tools import BaseTool

from app.core.text_budget import fit_text


# ── 文本裁剪：按语义边界切并标注省略 ──

def test_fit_text_keeps_sentence_boundary_and_marks_omission():
    text = "核心冲突: 墨笑必须在契约限制下保护森林入口，一旦失败世界将陷入永夜。" + "后续剧情" * 200
    out = fit_text(text, 60, "大纲")

    assert "一旦失败世界将陷入永夜。" in out or out.rstrip("…").endswith("。")
    assert "【系统" in out and "省略" in out
    assert "原文完整" in out                     # 让模型知道该去查询，而不是找用户要
    assert len(out) <= 60
    body = out.split("…【系统")[0]
    assert body[-1] in "。！？；\n" or body


def test_fit_text_leaves_short_text_untouched():
    assert fit_text("短文本", 100) == "短文本"
    assert fit_text("", 10) == ""
    assert fit_text(None, 10) == ""
    assert fit_text("任意", 0) == "任意"          # limit<=0 视为不裁剪


def test_fit_text_handles_text_without_sentence_marks():
    out = fit_text("a" * 500, 100, "内容")
    assert out.startswith("a")
    assert "省略" in out
    assert len(out) <= 100


# ── 对话上下文：长大纲不再被切成半句话 ──

async def test_chat_reply_keeps_outline_sentence_intact(monkeypatch):
    from app.core import plan_execute, react_executor

    monkeypatch.setattr(react_executor, "get_react_executor", lambda: None)
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="回答"))))
    monkeypatch.setattr(plan_execute, "_plan_llm", llm)

    outline = "主题: 契约与代价\n核心冲突: 墨笑必须在契约限制下保护森林入口，一旦失败世界将陷入永夜。"
    await plan_execute.chat_reply_node({
        "project_id": "p",
        "user_message": "帮我看看设定",
        "messages": [],
        "novel_context": {"outline_summary": outline},
    })
    system_prompt = llm.lc_model.ainvoke.call_args.args[0][0][1]

    assert "一旦失败世界将陷入永夜。" in system_prompt   # 整句都在，不再是"一旦失败世……"
    assert "【系统" not in system_prompt                  # 未超长时不应出现省略标记


async def test_chat_reply_marks_truncation_for_very_long_outline(monkeypatch):
    from app.core import plan_execute, react_executor

    monkeypatch.setattr(react_executor, "get_react_executor", lambda: None)
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="回答"))))
    monkeypatch.setattr(plan_execute, "_plan_llm", llm)

    long_outline = "核心冲突: " + "分卷剧情推进。" * 400       # 远超 2000 字
    await plan_execute.chat_reply_node({
        "project_id": "p", "user_message": "继续", "messages": [],
        "novel_context": {"outline_summary": long_outline},
    })
    system_prompt = llm.lc_model.ainvoke.call_args.args[0][0][1]

    assert "【系统" in system_prompt and "原文完整" in system_prompt
    assert "分卷剧情推进。" in system_prompt               # 边界处是完整句子


# ── 工具回执：必须能复述"写进去了什么" ──

@pytest.fixture
def fake_services():
    from app.tools.query_tools import set_services

    entity_mgr = SimpleNamespace(
        create_entity=AsyncMock(return_value="ent_new_1"),
        find_entity_by_name=AsyncMock(return_value=None),
        update_entity=AsyncMock(return_value=None),
    )
    set_services({"entity_manager": entity_mgr})
    yield entity_mgr
    set_services({})


async def test_create_entity_registers_and_echoes_content(fake_services):
    """新增角色要真的写进实体图谱，并在回执里带上写进去的内容。"""
    from app.tools.manage_tools import create_entity

    result = await create_entity.ainvoke({
        "project_id": "p",
        "entity_type": "character",
        "name": "墨青",
        "description": "森林守护者的弟弟，性格怯懦但重诺",
        "attributes": {"境界": "炼气二层"},
    })

    fake_services.create_entity.assert_awaited_once()
    kwargs = fake_services.create_entity.await_args.kwargs
    assert kwargs["name"] == "墨青" and kwargs["entity_type"] == "character"
    assert "已新增character '墨青'" in result
    assert "性格怯懦但重诺" in result          # 回执带内容，模型才能复述
    assert "炼气二层" in result


async def test_create_entity_does_not_duplicate(fake_services):
    from app.tools.manage_tools import create_entity

    fake_services.find_entity_by_name.return_value = {"entity_id": "ent_1", "name": "墨笑"}
    result = await create_entity.ainvoke({"project_id": "p", "entity_type": "character", "name": "墨笑"})

    fake_services.create_entity.assert_not_awaited()
    assert "已存在" in result and "ent_1" in result


async def test_create_entity_without_manager_reports_error():
    from app.tools.manage_tools import create_entity
    from app.tools.query_tools import set_services

    set_services({})
    try:
        result = await create_entity.ainvoke({"project_id": "p", "entity_type": "character", "name": "X"})
    finally:
        set_services({})
    assert "error" in result.lower() or "未注入" in result


async def test_update_character_echoes_written_values(fake_services):
    from app.tools.manage_tools import update_character

    fake_services.find_entity_by_name.return_value = {"entity_id": "ent_1", "name": "墨笑"}
    result = await update_character.ainvoke({
        "project_id": "p",
        "character_name": "墨笑",
        "description": "契约者，右臂有契约纹路",
        "status": "契约反噬中",
    })

    assert "契约者，右臂有契约纹路" in result      # 不再是"已更新（description, status）"
    assert "契约反噬中" in result


async def test_tool_registry_has_entity_creation():
    """新增实体曾是缺失能力，导致模型只能借 update_project_config 硬写。"""
    from app.tools.registry import TOOL_REGISTRY

    assert "create_entity" in TOOL_REGISTRY
    assert TOOL_REGISTRY["create_entity"]["level"] == 2      # 写操作需要确认


def test_manage_tools_are_langchain_tools():
    from app.tools.manage_tools import create_entity, update_character

    assert isinstance(create_entity, BaseTool)
    assert isinstance(update_character, BaseTool)
