"""新实体注册闭环（定律③）与三层记忆接线的回归测试。

对应审计发现：
  - 对话路径生成/保存正文后不做实体抽取 → "新实体必须注册"形同虚设；
  - extract_entities 要求把整章正文当参数传，planner 拿不到，实际只能传空；
  - 三层记忆对对话全断：只取最近 10 条，更早的无声消失，40 轮后失忆。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.plan_execute import _ensure_entity_extraction


# ── 定律③：写正文的计划必须包含实体注册 ──

def test_plan_gains_extract_entities_after_saving_chapter():
    plan = [
        {"step": 1, "tool": "query_previous_chapters", "args": {"chapter_number": 3}, "permission_level": 1},
        {"step": 2, "tool": "generate_chapter_content", "args": {"chapter_number": 3}, "permission_level": 2},
    ]
    new_plan, appended = _ensure_entity_extraction(plan)

    assert appended is True
    tools = [s["tool"] for s in new_plan]
    assert tools == ["query_previous_chapters", "generate_chapter_content", "extract_entities"]
    assert new_plan[-1]["args"]["chapter_number"] == 3
    assert "project_id" not in new_plan[-1]["args"]
    assert new_plan[-1]["permission_level"] == 2      # 注册实体属写操作，需用户确认


async def test_executor_replaces_empty_project_id(monkeypatch):
    """规划器留下空 project_id 时也必须注入当前项目。"""
    from app.core import react_executor as mod

    fake_tool = SimpleNamespace(ainvoke=AsyncMock(return_value="新实体: 1 个"))
    monkeypatch.setattr(mod, "get_tool", lambda name: fake_tool)
    monkeypatch.setattr(mod, "get_level", lambda name: 2)
    executor = mod.ReActExecutor.__new__(mod.ReActExecutor)

    result = await executor._execute_single_tool(
        "project-real",
        {"tool": "extract_entities", "permission_level": 2,
         "args": {"project_id": "", "chapter_number": 3}},
    )

    assert result["status"] == "completed"
    assert fake_tool.ainvoke.await_args.args[0]["project_id"] == "project-real"


def test_plan_without_chapter_number_is_left_alone():
    plan = [{"step": 1, "tool": "save_chapter", "args": {}, "permission_level": 2}]
    new_plan, appended = _ensure_entity_extraction(plan)
    assert appended is False and new_plan == plan


def test_readonly_plan_is_untouched():
    plan = [{"step": 1, "tool": "get_outline", "args": {"chapter_number": 1}, "permission_level": 1}]
    new_plan, appended = _ensure_entity_extraction(plan)
    assert appended is False and new_plan == plan


def test_existing_extract_entities_is_not_duplicated():
    plan = [
        {"step": 1, "tool": "save_chapter", "args": {"chapter_number": 2}, "permission_level": 2},
        {"step": 2, "tool": "extract_entities", "args": {"chapter_number": 2}, "permission_level": 2},
    ]
    new_plan, appended = _ensure_entity_extraction(plan)
    assert appended is False
    assert [s["tool"] for s in new_plan].count("extract_entities") == 1


async def test_extract_entities_reads_chapter_from_db():
    """正文不传时按 chapter_number 从库里读，而不是让 planner 提供整章正文。"""
    from app.tools.execute_tools import extract_entities
    from app.tools.query_tools import set_services

    data_agent = SimpleNamespace(process_chapter=AsyncMock(return_value={
        "entities": 3, "foreshadowing_planted": 1, "foreshadowing_resolved": 0,
        "strand": "quest", "hook": {"type": "危机钩"}, "warnings": [],
    }))
    chapter_gen = SimpleNamespace(get_chapter_by_number=AsyncMock(
        return_value={"content": "墨笑走进森林，遇见守林人。"}
    ))
    set_services({"data_agent": data_agent, "chapter_generator": chapter_gen})
    try:
        result = await extract_entities.ainvoke({"project_id": "p", "chapter_number": 3})
    finally:
        set_services({})

    kwargs = data_agent.process_chapter.await_args.kwargs
    assert kwargs["chapter_content"] == "墨笑走进森林，遇见守林人。"
    assert "新实体: 3 个" in result          # 以前字段取错，恒为 0
    assert "危机钩" in result


async def test_extract_entities_without_any_content_is_an_error():
    from app.tools.execute_tools import extract_entities
    from app.tools.query_tools import set_services

    data_agent = SimpleNamespace(process_chapter=AsyncMock())
    chapter_gen = SimpleNamespace(get_chapter_by_number=AsyncMock(return_value={"content": ""}))
    set_services({"data_agent": data_agent, "chapter_generator": chapter_gen})
    try:
        result = await extract_entities.ainvoke({"project_id": "p", "chapter_number": 9})
    finally:
        set_services({})
    assert "错误" in result
    data_agent.process_chapter.assert_not_awaited()


async def test_save_chapter_reminds_entity_registration():
    from app.tools.execute_tools import save_chapter
    from app.tools.query_tools import set_services

    # get_chapter_by_number：save_chapter 现在先查这一章有没有正文（决定要不要版本基准）
    chapter_gen = SimpleNamespace(
        get_chapter_by_number=AsyncMock(return_value=None),   # 全新章节 → 不需要基准
        upsert_chapter=AsyncMock(return_value="c3"),
    )
    set_services({"chapter_generator": chapter_gen})
    try:
        result = await save_chapter.ainvoke({
            "project_id": "p", "chapter_number": 3, "content": "正文内容",
        })
    finally:
        set_services({})
    assert "已保存" in result
    assert "extract_entities" in result       # 回执必须点明下一步，否则模型以为完事了
    assert "新实体必须注册" in result


# ── 三层记忆：滚动摘要 + 最近窗口 + 显式省略声明 ──

def _session(messages):
    from app.pydantic_models.conversation_models import ConversationSession, Message

    s = ConversationSession(session_id="s1", project_id="p1", title="t")
    s.messages = [Message(role=r, content=c) for r, c in messages]
    return s


async def test_short_session_passes_all_messages_through():
    from app.api.conversation_routes import build_model_history

    agent = SimpleNamespace(llm_client=None)
    session = _session([("user", "第一句"), ("agent", "回答一")])
    history = await build_model_history(agent, session)
    assert history == [("user", "第一句"), ("assistant", "回答一")]


async def test_long_session_gets_summary_and_recent_window():
    from app.api.conversation_routes import HISTORY_WINDOW, build_model_history

    llm = SimpleNamespace(chat=AsyncMock(return_value="用户要求：主角不能升级；已决定放弃森林入口。"))
    agent = SimpleNamespace(llm_client=llm)
    session = _session([("user", f"第{i}轮") for i in range(1, 41)])

    history = await build_model_history(agent, session)

    assert history[0][0] == "system"
    assert "[会话历史摘要]" in history[0][1]
    assert "不能升级" in history[0][1]
    assert len(history) == 1 + HISTORY_WINDOW
    # 最后一条是"本轮用户消息"（真实流程里路由已 append），不进摘要也不进窗口
    assert session.novel_context["history_summarized_count"] == 39 - HISTORY_WINDOW
    assert llm.chat.await_count == 1

    # 再来一轮（没有新的"旧消息"）不应重复摘要，避免摘要漂移
    llm.chat.reset_mock()
    await build_model_history(agent, session)
    llm.chat.assert_not_awaited()


async def test_chat_reply_keeps_system_summary_outside_recent_window(monkeypatch):
    from app.core import plan_execute, react_executor

    monkeypatch.setattr(react_executor, "get_react_executor", lambda: None)
    llm = SimpleNamespace(lc_model=SimpleNamespace(
        ainvoke=AsyncMock(return_value=SimpleNamespace(content="回答"))))
    monkeypatch.setattr(plan_execute, "_plan_llm", llm)
    history = [("system", "[会话历史摘要] 主角不能升级")] + [
        ("user", f"第{i}轮") for i in range(10)
    ]

    await plan_execute.chat_reply_node({
        "project_id": "p", "user_message": "继续讨论",
        "messages": history, "novel_context": {},
    })

    sent = llm.lc_model.ainvoke.await_args.args[0]
    assert ("system", "[会话历史摘要] 主角不能升级") in sent


async def test_summary_failure_still_declares_omission():
    from app.api.conversation_routes import build_model_history

    llm = SimpleNamespace(chat=AsyncMock(side_effect=RuntimeError("模型不可用")))
    agent = SimpleNamespace(llm_client=llm)
    session = _session([("user", f"第{i}轮") for i in range(1, 41)])

    history = await build_model_history(agent, session)

    assert "省略" in history[0][1]      # 不能让模型以为"对话就这么点"
    assert "未生成摘要" in history[0][1]


async def test_long_term_memory_is_attached_with_source():
    from app.api.conversation_routes import attach_long_term_memory
    import app.core.memory as memory_mod

    manager = SimpleNamespace(search_semantic=AsyncMock(return_value=[
        {"content": "墨笑与契约绑定，不能离开界石三丈", "memory_type": "project_chapters", "score": 0.82},
    ]))
    original = memory_mod.get_memory_manager
    memory_mod.get_memory_manager = lambda: manager
    try:
        session = _session([("user", "墨笑能走多远？")])
        await attach_long_term_memory(session, "墨笑能走多远？")
    finally:
        memory_mod.get_memory_manager = original

    block = session.novel_context["long_term_memory"]
    assert "界石三丈" in block
    assert "来源: project_chapters" in block


async def test_chat_reply_includes_long_term_memory_block(monkeypatch):
    from app.core import plan_execute, react_executor

    monkeypatch.setattr(react_executor, "get_react_executor", lambda: None)
    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="回答"))))
    monkeypatch.setattr(plan_execute, "_plan_llm", llm)

    await plan_execute.chat_reply_node({
        "project_id": "p",
        "user_message": "他能离开吗",
        "messages": [],
        "novel_context": {"long_term_memory": "- 墨笑被契约限制在界石三丈内（来源: project_chapters）"},
    })
    system_prompt = llm.lc_model.ainvoke.call_args.args[0][0][1]
    assert '<memory source="long_term">' in system_prompt
    assert "界石三丈" in system_prompt
