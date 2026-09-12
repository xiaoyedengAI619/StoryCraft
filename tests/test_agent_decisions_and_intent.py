"""确认/拒绝判定、意图单一来源、记忆隔离键的回归测试（审计 S1/S2/S8）。

三个都是"看起来能用、实际会误判"的问题：
  - 拒绝用子串匹配 → "不要取消，继续" 会被当成取消并真的取消计划；
  - 确认要求完全相等 → "好的，执行吧" 不算确认；
  - 意图被分类两次（路由给用户看一次、图里再判一次）→ 展示与执行可以不一致；
  - user_profile 的隔离校验用了 project_id，隔离键是错的。
"""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agents.conversation import ConversationAgent


def _agent():
    return ConversationAgent.__new__(ConversationAgent)


# ── S1：确认/拒绝判定 ──

@pytest.mark.parametrize("message", ["确认", "好的", "开始吧", "ok", "yes", "执行"])
def test_confirm_words_are_recognised(message):
    assert _agent().classify_decision(message) == ConversationAgent.DECISION_CONFIRM


@pytest.mark.parametrize("message", ["取消", "算了", "不要", "不行", "no"])
def test_reject_words_are_recognised(message):
    assert _agent().classify_decision(message) == ConversationAgent.DECISION_REJECT


@pytest.mark.parametrize("message", [
    "不要取消，继续",           # 含"取消"但其实是确认继续
    "别取消这个计划",
    "先不要执行，我再想想",      # 长句，不该被当成短句拒绝
    "这个计划会不会有问题？",
])
def test_long_or_mixed_messages_are_not_treated_as_rejection(message):
    assert _agent().classify_decision(message) == ConversationAgent.DECISION_AMBIGUOUS


def test_decision_ignores_trailing_punctuation_and_case():
    agent = _agent()
    assert agent.classify_decision("确认。") == ConversationAgent.DECISION_CONFIRM
    assert agent.classify_decision("OK!") == ConversationAgent.DECISION_CONFIRM
    assert agent.classify_decision("  ") == ConversationAgent.DECISION_AMBIGUOUS


@pytest.mark.parametrize("message", ["好的别执行", "可以先等等", "确认一下？"])
def test_conditional_negative_or_question_is_not_confirmation(message):
    """含否定、等待或疑问语气时不得恢复写操作。"""
    assert _agent().classify_decision(message) == ConversationAgent.DECISION_AMBIGUOUS


async def test_ambiguous_reply_does_not_execute_or_cancel():
    agent = ConversationAgent(None)
    graph = SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(
            tasks=[SimpleNamespace(interrupts=[object()])],
            values={"plan": [{"description": "写正文"}]},
        )),
        ainvoke=AsyncMock(return_value={"final_response": "已处理"}),
    )
    agent.set_graph(graph)

    await agent.chat_via_graph("p", "不要取消，继续", novel_context={"title": "书名"}, session_id="s")
    graph.ainvoke.assert_not_awaited()          # 既不执行、也不取消


async def test_reject_reply_cancels_through_the_same_rule():
    agent = ConversationAgent(None)
    graph = SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[SimpleNamespace(interrupts=[object()])])),
        ainvoke=AsyncMock(return_value={"final_response": "已取消", "plan": []}),
    )
    agent.set_graph(graph)
    await agent.chat_via_graph("p", "取消", novel_context={"title": "书名"}, session_id="s")
    command, _ = graph.ainvoke.call_args.args
    assert command.resume == {"approved": False}


# ── S2：意图只分类一次，展示与执行必须一致 ──

async def test_classify_intent_node_reuses_provided_intent():
    from app.core import plan_execute

    result = await plan_execute.classify_intent_node({
        "user_message": "帮我写第 3 章", "intent": "discuss",
    })
    assert result["intent"] == "discuss"          # 不再被关键词覆盖成别的意图


async def test_classify_intent_node_falls_back_when_missing(monkeypatch):
    from app.core import plan_execute

    monkeypatch.setattr(plan_execute, "_get_llm", lambda: (_ for _ in ()).throw(RuntimeError("no llm")))
    result = await plan_execute.classify_intent_node({"user_message": "你好"})
    assert result.get("intent")                  # 没有提供时仍能给出意图


async def test_chat_via_graph_puts_intent_into_graph_input():
    agent = ConversationAgent(None)
    graph = SimpleNamespace(
        aget_state=AsyncMock(return_value=SimpleNamespace(tasks=[], values={})),
        ainvoke=AsyncMock(return_value={"final_response": "好的", "plan": []}),
    )
    agent.set_graph(graph)
    await agent.chat_via_graph("p", "主角接下来该怎么写", novel_context={"title": "书名"}, session_id="s")

    graph_input, _ = graph.ainvoke.call_args.args
    assert graph_input.get("intent"), "图输入必须带上意图，避免图内再判一次"


# ── S8：user_profile 的隔离键 ──

def test_user_profile_requires_user_id_not_project_id():
    """user_profile 的隔离键是 user_id；用 project_id 校验等于没有隔离。"""
    from app.core.memory import MemoryManager

    manager = MemoryManager.__new__(MemoryManager)
    manager.user_id = ""
    manager.chroma = object()                      # 非 None 即可走到隔离校验
    manager._collection_for = lambda memory_type: "user_profile"

    with pytest.raises(ValueError, match="user_id"):
        asyncio.run(manager.search_semantic(query="偏好", memory_type="user_profile", project_id="p"))


def test_isolation_guard_error_is_not_swallowed():
    """隔离校验失败必须抛给调用方，而不是被 except 吞成"返回空列表"。"""
    import inspect

    from app.core.memory import MemoryManager

    source = inspect.getsource(MemoryManager.search_semantic)
    assert "except ValueError" in source, "隔离校验的 ValueError 必须单独重抛"
