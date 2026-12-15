""""用户看不到改动"这条线上反馈的回归（2026-09 用户实测）。

复现的完整链路（会话 conv_1ab8ba32 / proj_e4650a35）：
```
用户: 帮我修改第一章正文的背景      → AI 谈第 1 章（正常）
用户: 只调氛围描写                  → AI 说"第 1 章的氛围描写已经处理完了"
用户: 重写这一章                    → 意图被判成 request_analysis；规划器只生成一步
                                      get_project_status，description 写成
                                      "请你确认：想查看/修改的是哪一章、哪一处内容？"
                                      → 这一步被当任务跑完，汇报"任务已完成 ✅"
用户: 没看到修改                    → 用户困惑；页面在看第 6 章，AI 一直在谈第 1/2 章
```
三个根因各自一条回归：
1. `重写这一章` 是明确的写作指令，不能被判成"分析"；
2. 模型把"反问"写进计划步骤时，必须识别为**待用户确认**（不能当任务执行完）；
3. 计划里**没有任何成功写入**时，汇报里不许出现"已完成/已生成"——用确定性文案盖住。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import agent_metrics, plan_execute
from app.core.plan_execute import (
    INTENT_REQUEST_GENERATION,
    aggregate_response_node,
    classify_intent_node,
    validate_plan_node,
)


@pytest.fixture(autouse=True)
def _clean_metrics():
    agent_metrics.reset()
    yield
    agent_metrics.reset()


@pytest.fixture(autouse=True)
def _no_llm(monkeypatch):
    """意图分类走强关键词路径；万一走到 LLM 就报错，避免测试依赖网络。"""
    monkeypatch.setattr(plan_execute, "_get_llm", lambda: (_ for _ in ()).throw(RuntimeError("测试不应调用 LLM")))


async def test_rewrite_this_chapter_is_a_write_intent():
    """"重写这一章"必须落到写作意图上，而不是 request_analysis。"""
    result = await classify_intent_node({"user_message": "重写这一章"})
    assert result["intent"] == INTENT_REQUEST_GENERATION


async def test_caller_intent_is_corrected_at_the_source():
    """调用方（LLM 分类器）把"重写这一章"判成 request_analysis 时要在**源头**纠正。

    线上就是这条路径：ConversationAgent 先分类一次并把结果塞进 state.intent，
    图里优先级 0 直接采用 → 只读意图 → 计划里没有写操作 → 汇报"已完成"。
    纠正放在 ConversationAgent 而不是图里：图里改会让"展示的意图 ≠ 执行的意图"
    （那是 tests/test_agent_decisions_and_intent.py 明确保护的不变量）。
    """
    from app.agents.conversation import ConversationAgent

    correct = ConversationAgent._correct_read_only_intent
    assert correct("重写这一章", "request_analysis") == "request_generation"
    assert correct("改写这一段", "discuss") == "request_generation"
    assert correct("帮我修改第 3 章的设定", "request_analysis") == "modify_setting"

    # 反向保护：真实的只读请求不会被改坏，写作意图也不会被降级
    assert correct("帮我审查一下第 3 章的质量", "request_analysis") == "request_analysis"
    assert correct("主角接下来该怎么写", "discuss") == "discuss"
    assert correct("重写这一章", "request_generation") == "request_generation"


@pytest.mark.parametrize("message", ["改写这一段", "续写下一章", "帮我润色一下", "扩写这个场景"])
async def test_other_write_phrasings_also_route_to_generation(message):
    result = await classify_intent_node({"user_message": message})
    assert result["intent"] == INTENT_REQUEST_GENERATION


async def test_model_written_question_is_treated_as_clarification():
    """规划器把反问写成步骤时，validate 必须置 clarification_needed。"""
    plan = [{
        "step": 1,
        "tool": "get_project_status",
        "args": {"project_id": "p"},
        "description": "请你确认：想查看/修改的是哪一章、哪一处内容？我先核对一下项目当前状态。",
        "permission_level": 1,
    }]
    result = await validate_plan_node({
        "plan": plan,
        "project_id": "p",
        "user_message": "重写这一章",
        "current_chapter": 6,
        "plan_retry_count": 0,
    })
    assert result.get("clarification_needed") is True, f"模型自己写的反问没被识别: {result}"


async def test_plain_read_step_without_question_is_not_clarification():
    """普通只读步骤（不是提问）不受影响。"""
    plan = [{
        "step": 1,
        "tool": "get_chapter_detail",
        "args": {"project_id": "p", "chapter_number": 3},
        "description": "读取第 3 章正文",
        "permission_level": 1,
    }]
    result = await validate_plan_node({
        "plan": plan,
        "project_id": "p",
        "user_message": "看看第 3 章",
        "current_chapter": 3,
        "plan_retry_count": 0,
    })
    assert not result.get("clarification_needed"), f"只读步骤被误判成反问: {result}"


async def test_no_write_turn_never_reports_completion(monkeypatch):
    """没有任何写操作时，汇报里必须出现"没有改动任何内容"，不许出现"已完成/已生成"。"""
    class FakeLLM:
        lc_model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
            content="好的，任务已完成 ✅ 第 1 章已生成，字数 3517。"
        )))

    import types
    monkey = types.SimpleNamespace()
    # 直接替换模块级函数（与 test_conflict_resolver_gate 同样的写法）
    original = plan_execute._get_llm
    plan_execute._get_llm = lambda: FakeLLM()
    try:
        result = await aggregate_response_node({
            "plan": [{"step": 1, "tool": "get_project_status", "status": "completed",
                      "description": "请你确认：想查看/修改的是哪一章、哪一处内容？",
                      "result": "{'project_id': 'proj_x'}"}],
            "current_chapter": 6,
        })
    finally:
        plan_execute._get_llm = original

    summary = result["final_response"]
    assert "没有改动任何内容" in summary
    assert "你现在看的是第 6 章" in summary
    # 模型自己那句"任务已完成 ✅ 第 1 章已生成"还留在正文里（没有做文本手术）：
    # 靠"确定性提示置顶 + 汇总提示词禁止 + 指标计数"三件事兜住，指标必须记到账。
    assert agent_metrics.snapshot()["false_completions"] == 1


async def test_write_turn_still_reports_normally(monkeypatch):
    """真的写了东西的轮次不受新规则影响。"""
    class FakeLLM:
        lc_model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(
            content="第 3 章已更新。"
        )))

    original = plan_execute._get_llm
    plan_execute._get_llm = lambda: FakeLLM()
    try:
        result = await aggregate_response_node({
            "plan": [{"step": 1, "tool": "update_chapter_content", "status": "completed",
                      "description": "更新第 3 章正文", "result": "第 3 章已保存"}],
            "current_chapter": 3,
        })
    finally:
        plan_execute._get_llm = original

    summary = result["final_response"]
    assert "没有改动任何内容" not in summary
    assert "第 3 章已更新" in summary
