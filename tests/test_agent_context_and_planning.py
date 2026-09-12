"""对话上下文的角色策略与"规划失败降级要可见"的回归测试。

对应审计发现：
  - M6：assemble_context 只取 15 个角色、再砍到 60%（≈9 个）、描述截 40 字；
        `_apply_budget` 只保留尾部，一旦触发会把书名/题材/世界观整段丢掉。
  - M9：make_plan 失败时静默返回默认计划且 plan_valid=True，
        用户看到"执行完成"，却不知道真正失败的是规划。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agents.conversation import ConversationAgent
from app.core import plan_execute


def _character(name: str, description: str = "描述", role: str = "配角") -> dict:
    return {"name": name, "role": role, "description": description}


def _agent():
    return ConversationAgent.__new__(ConversationAgent)


# ── M6：角色名单全列 + 相关角色给足详情 ──

def test_all_character_names_are_kept():
    chars = [_character(f"角色{i}") for i in range(30)]
    _, roster = _agent()._select_character_context(chars)
    assert len(roster) == 30
    assert "角色29" in roster          # 以前只取 15 个再砍到 9 个，尾部角色根本不存在


def test_detail_list_is_bounded_and_mentions_come_first():
    chars = [_character(f"角色{i}") for i in range(30)]
    chars[7] = _character("墨青", "森林守护者的弟弟")
    lines, _ = _agent()._select_character_context(chars, focus="墨青接下来会怎么做？")

    assert len(lines) == ConversationAgent.CHARACTER_DETAIL_LIMIT
    assert "墨青" in lines[0]
    assert "当前话题涉及" in lines[0]


def test_character_description_is_not_cut_to_40_chars():
    long_desc = "契约者，右臂有契约纹路；" * 20
    chars = [_character("墨笑", long_desc, role="主角")]
    lines, _ = _agent()._select_character_context(chars, focus="墨笑")
    detail = lines[0].split("：", 1)[-1]
    assert len(detail) > 40                     # 原实现固定 [:40]
    assert len(detail) <= ConversationAgent.CHARACTER_DETAIL_CHARS


def test_apply_budget_keeps_head_and_marks_omission():
    # 50% 预算 = 16384 tokens ≈ 32768 字符，这里给足 9 万字符确保一定触发裁剪
    text = "书名：契约与代价\n" + ("中间内容。" * 18000) + "\n结尾：墨笑守住入口。"
    out = _agent()._apply_budget(text, "project")

    assert out.startswith("书名：契约与代价")   # 以前只留尾部，开头会被丢掉
    assert "省略" in out and "原文完整" in out
    assert out.rstrip().endswith("结尾：墨笑守住入口。")


def test_apply_budget_leaves_short_text_untouched():
    agent = _agent()
    assert agent._apply_budget("短文本", "project") == "短文本"


def test_system_prompt_respects_project_budget_after_constraints_added():
    agent = _agent()
    agent._system_prompt = None
    prompt = agent._build_system_prompt({
        "title": "书名", "genre": "玄幻", "world_setting": "规则",
        "characters": [], "outline_summary": "大纲", "recent_chapters": [],
        "volumes": [], "other_entities": [], "project_constraints": "硬约束。" * 30000,
    })
    assert agent._estimate_tokens(prompt) <= agent._budget_tokens("project")
    assert "系统省略总纲/世界设定约束" in prompt


def test_long_ordinary_context_cannot_evict_constraints():
    agent = _agent()
    agent._system_prompt = None
    constraints = "设定开头。" + "约束内容。" * 2000 + "绝对禁止复活。"
    prompt = agent._build_system_prompt({
        "title": "书名", "genre": "玄幻", "world_setting": "普通上下文。" * 20000,
        "characters": [], "outline_summary": "大纲", "recent_chapters": [],
        "volumes": [], "other_entities": [], "project_constraints": constraints,
    })
    assert constraints in prompt
    assert len(prompt) <= agent._budget_tokens("project") * 2


async def test_assemble_context_keeps_loaded_characters():
    entity_manager = SimpleNamespace(list_entities=AsyncMock(return_value=[{
        "name": "墨笑", "description": "契约者", "entity_id": "c1",
        "attributes": {"role": "主角"},
    }]))
    agent = ConversationAgent(None, entity_manager=entity_manager)

    context = await agent.assemble_context("p")

    assert context["characters"] == [{
        "name": "墨笑", "role": "主角", "description": "契约者", "entity_id": "c1",
    }]


def test_system_prompt_contains_roster_and_details():
    agent = _agent()
    agent._system_prompt = None
    novel_context = {
        "title": "契约者",
        "genre": "玄幻",
        "world_setting": "契约不可撤销",
        "characters": [_character("墨笑", "契约者，右臂有契约纹路", "主角"), _character("墨青", "弟弟")],
        "outline_summary": "核心冲突：保护森林入口",
        "recent_chapters": [],
        "volumes": [],
        "other_entities": [],
        "project_constraints": "",
    }
    prompt = agent._build_system_prompt(novel_context, focus="墨青的动机是什么")
    assert "全部角色名单" in prompt
    assert "墨笑" in prompt and "墨青" in prompt
    assert "契约者，右臂有契约纹路" in prompt
    assert "当前话题涉及" in prompt


async def test_chat_reply_lists_roster_and_related_details(monkeypatch):
    from app.core import react_executor

    monkeypatch.setattr(react_executor, "get_react_executor", lambda: None)
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="回答"))))
    monkeypatch.setattr(plan_execute, "_plan_llm", llm)

    chars = [_character(f"角色{i}") for i in range(20)]
    chars[3] = _character("墨青", "森林守护者的弟弟，性格怯懦但重诺")
    await plan_execute.chat_reply_node({
        "project_id": "p",
        "user_message": "墨青的动机是什么",
        "messages": [],
        "novel_context": {"characters": chars},
    })
    system_prompt = llm.lc_model.ainvoke.call_args.args[0][0][1]

    assert "角色名单（全部）" in system_prompt
    assert "角色19" in system_prompt          # 以前只拼前 8 个名字
    assert "怯懦但重诺" in system_prompt


# ── M9：规划失败必须可见 ──

async def test_make_plan_failure_is_marked_degraded(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("模型不可用")

    monkeypatch.setattr(plan_execute, "_get_llm", boom)
    result = await plan_execute.make_plan_node({
        "intent": "generate_chapter", "user_message": "写第 3 章", "project_id": "p",
    })

    assert result["plan_degraded"] is True
    assert "计划生成失败" in result["plan_rejection_reason"]
    assert "降级为默认查询" in result["plan"][0]["description"]


async def test_aggregate_response_surfaces_degraded_plan(monkeypatch):
    captured = {}

    class FakeLLM:
        lc_model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="汇报")))

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: FakeLLM())
    await plan_execute.aggregate_response_node({
        "plan": [{"step": 1, "tool": "query_previous_chapters", "status": "completed", "description": "查询前文"}],
        "plan_degraded": True,
        "plan_rejection_reason": "计划生成失败（RuntimeError），已降级为默认查询步骤",
    })
    user_content = FakeLLM.lc_model.ainvoke.call_args.args[0][1][1]
    captured["text"] = user_content
    assert "计划生成失败" in user_content
    assert "降级" in user_content
