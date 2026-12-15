"""通过实际工具异常分支验证机器回执，避免只测手写的字符串样例。"""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.core.react_executor import ReActExecutor, _looks_like_tool_error, _guard_model_response
from app.tools import execute_tools, manage_tools, patch_tools, query_tools
from app.tools.execute_tools import generate_chapter_outline
from app.tools.manage_tools import update_character
from app.tools.results import display_text, parse_receipt, tool_receipt

#: 异常分支里出现这些词就是在表达失败，必须带机器状态；
#: "未找到" 不在其中——它是查询类工具的合法空结果。
_FAILURE_WORDS = ("失败", "错误", "无法", "已拒绝", "未解析到")


@pytest.fixture(autouse=True)
def isolate_services():
    previous = query_tools._services
    yield
    query_tools.set_services(previous)


@pytest.mark.parametrize("name,args", [
    ("query_previous_chapters", {"chapter_range": "latest"}),
    ("search_project_memory", {"query": "旧事"}),
    ("search_reference_knowledge", {"query": "资料"}),
    ("get_outline", {}),
    ("get_chapter_detail", {"chapter_number": 1}),
    ("get_volume_structure", {}),
])
async def test_query_infrastructure_errors_have_machine_status(name, args):
    query_tools.set_services({
        "chapter_generator": SimpleNamespace(list_chapters=AsyncMock(side_effect=RuntimeError("db locked")), get_chapter_by_number=AsyncMock(side_effect=RuntimeError("db locked"))),
        "rag_engine": SimpleNamespace(retrieve_knowledge=AsyncMock(side_effect=RuntimeError("chroma down"))),
        "reference_retriever": SimpleNamespace(search_with_isolation=AsyncMock(side_effect=RuntimeError("index missing"))),
        "project_manager": object(),
        "db": SimpleNamespace(get_session=Mock(side_effect=RuntimeError("db locked"))),
    })
    result = await getattr(query_tools, name).ainvoke({"project_id": "p", **args})
    assert parse_receipt(result).status == "error"
    assert _looks_like_tool_error(name, result)
    step = await ReActExecutor(None).execute_step("p", {"tool": name, "args": args, "permission_level": 1})
    assert step["status"] == "error"


async def test_query_no_matches_remains_normal():
    query_tools.set_services({"rag_engine": SimpleNamespace(retrieve_knowledge=AsyncMock(return_value=None))})
    result = await query_tools.search_project_memory.ainvoke({"project_id": "p", "query": "不存在"})
    assert not _looks_like_tool_error("search_project_memory", result)


@pytest.mark.parametrize("chapter_range", ["abc", "9-1-2"])
async def test_bad_chapter_range_is_a_machine_error(chapter_range):
    """参数写错属于失败（不是"未找到"那种合法空结果），必须带机器状态。"""
    query_tools.set_services({"chapter_generator": SimpleNamespace(list_chapters=AsyncMock(return_value=[]))})
    result = await query_tools.query_previous_chapters.ainvoke(
        {"project_id": "p", "chapter_range": chapter_range}
    )
    assert parse_receipt(result).status == "error"
    assert _looks_like_tool_error("query_previous_chapters", result)


@pytest.mark.parametrize("readback", [None, RuntimeError("db locked"), {"status": "旧状态"}, {"status": "新状态"}])
async def test_write_verification_is_distinct_from_write_failure(readback):
    manager = SimpleNamespace(
        find_entity_by_name=AsyncMock(side_effect=[{"entity_id": "e"}, readback]),
        update_entity=AsyncMock(),
    )
    query_tools.set_services({"entity_manager": manager})
    result = await update_character.ainvoke({"project_id": "p", "character_name": "主角", "status": "新状态"})
    receipt = parse_receipt(result)
    expected = "success" if readback == {"status": "新状态"} else "unverified"
    assert receipt.status == expected
    assert receipt.write_may_have_occurred
    assert _looks_like_tool_error("update_character", result) == (expected != "success")
    manager.update_entity.assert_awaited_once()


@pytest.mark.parametrize("saved", [True, False, RuntimeError("保存异常")])
async def test_outline_save_status_is_independent_of_display(saved):
    saver = AsyncMock(side_effect=saved) if isinstance(saved, Exception) else AsyncMock(return_value=saved)
    query_tools.set_services({"db": object(), "chapter_outline_generator": SimpleNamespace(
        generate=AsyncMock(return_value={"goal": "未保存的证据引发冲突"}), save_chapter_outline=saver, capture_base=lambda *_: ("c1", "r1"),
    )})
    result = await generate_chapter_outline.ainvoke({"project_id": "p", "chapter_number": 1})
    if saved is True:
        # 成功路径保持纯文本：这是模型接下来要读的章纲正文，不该被 JSON 转义包起来
        assert parse_receipt(result) is None
        assert "章纲（第 1 章）" in result and "✅ 已保存" in result
        assert not _looks_like_tool_error("generate_chapter_outline", result)
    else:
        receipt = parse_receipt(result)
        assert receipt.status == "error"
        assert "⚠️ 未保存" in receipt.message
        assert _looks_like_tool_error("generate_chapter_outline", result)
    assert not _looks_like_tool_error("generate_chapter_outline", tool_receipt("success", "全新排版：未保存是故事里的台词"))
    assert _looks_like_tool_error("generate_chapter_outline", tool_receipt("error", "换了标题和符号"))


async def test_unverified_step_blocks_replay_and_next_step(monkeypatch):
    from app.core import plan_execute

    executor = ReActExecutor(None)
    result = tool_receipt("unverified", "回读不到实体", write_may_have_occurred=True)
    monkeypatch.setattr("app.core.react_executor.get_tool", lambda name: SimpleNamespace(ainvoke=AsyncMock(return_value=result)))
    monkeypatch.setattr("app.core.react_executor.get_react_executor", lambda: executor)
    state = {"project_id": "p", "current_step": 0, "plan": [{"tool": "update_character", "permission_level": 2, "args": {}}]}
    updated = await plan_execute.execute_step_node(state)
    assert updated["plan"][0]["outcome_status"] == "unverified"
    assert plan_execute.route_next_step(updated) == "error"
    executor.execute_step = AsyncMock()
    await plan_execute.execute_step_node({**state, "plan": updated["plan"]})
    executor.execute_step.assert_not_awaited()


async def test_react_keeps_unverified_evidence_even_if_model_claims_success():
    messages = [
        AIMessage(content="", tool_calls=[{"id": "write", "name": "update_character", "args": {}}]),
        ToolMessage(content=tool_receipt("unverified", "字段不一致", write_may_have_occurred=True), tool_call_id="write"),
        AIMessage(content="全部完成"),
    ]
    executor = ReActExecutor(None)
    executor._build_agent = lambda *args, **kwargs: SimpleNamespace(ainvoke=AsyncMock(return_value={"messages": messages}))
    result = await executor._execute_with_react("p", {"tool": "update_character", "permission_level": 2}, "")
    assert result["outcome_status"] == "unverified"
    assert "字段不一致" in result["result"]


@pytest.mark.parametrize("module", [query_tools, execute_tools, manage_tools, patch_tools])
def test_exception_branches_cannot_return_untyped_failure_text(module):
    """已迁移模块的契约：异常分支必须用机器回执，不能返回裸字符串。

    用 AST 检查而不是靠人眼——新增失败分支漏用回执时，测试直接报出行号。
    （已用回执的分支是 Call 节点，不会被这里扫到。）
    """
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    bare_failures = []
    for handler in (node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler)):
        for node in ast.walk(handler):
            if isinstance(node, ast.Return) and isinstance(node.value, (ast.Constant, ast.JoinedStr)):
                literals = [part.value for part in ast.walk(node.value) if isinstance(part, ast.Constant) and isinstance(part.value, str)]
                if any(word in value for word in _FAILURE_WORDS for value in literals):
                    bare_failures.append(node.lineno)
    assert not bare_failures, f"{module.__name__} 异常回执缺少结构化状态，行号: {bare_failures}"


def test_display_text_unwraps_receipt_for_users():
    """给用户/前端看的文本不该是 JSON：回执要还原成 message。"""
    assert display_text(tool_receipt("unverified", "回读不到实体", write_may_have_occurred=True)) == "回读不到实体"
    assert display_text(tool_receipt("error", "章节范围格式错误: 9-1")) == "章节范围格式错误: 9-1"
    assert display_text("第 1 章已更新\n新字数: 3650") == "第 1 章已更新\n新字数: 3650"
    assert display_text(None) == ""


def test_human_excerpt_strips_machine_markers():
    """兜底文案里不能出现 expected_revision 这类机器标记。"""
    from app.tools.results import human_excerpt

    text = "第 11 章「第 11 章」\n状态: writing | 字数: 0\n版本指纹 expected_revision: abc123\n---\n"
    shown = human_excerpt(text)
    assert "第 11 章" in shown and "状态: writing" in shown
    assert "expected_revision" not in shown and "abc123" not in shown


def test_create_react_agent_still_supports_post_model_hook():
    """执行前的守卫挂在 post_model_hook 上；LangGraph V2 会移除这个 API。

    这条用例是**迁移预警**：它一旦失败，说明 create_react_agent 已经不接受
    post_model_hook，此时必须把 _guard_model_response 改写成
    langchain.agents.create_agent 的 middleware（新 API 没有 hook 参数），
    而不是简单替换 import。
    """
    import inspect
    from langgraph.prebuilt import create_react_agent

    assert "post_model_hook" in inspect.signature(create_react_agent).parameters


async def test_real_graph_does_not_repeat_unverified_write(monkeypatch):
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_core.tools import tool
    from app.tools.registry import TOOL_REGISTRY

    writes = []

    @tool
    async def guarded_write(project_id: str) -> str:
        """测试核验失败后的重复写入。"""
        writes.append(project_id)
        return tool_receipt("unverified", "核对字段不一致", write_may_have_occurred=True)

    class RetryModel(BaseChatModel):
        @property
        def _llm_type(self):
            return "local-retry-test"

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            # 故意忽略前一次核验异常，要求再次写入，守卫必须拦截。
            response = AIMessage(content="", tool_calls=[{"id": f"write-{len(messages)}", "name": "guarded_write", "args": {"project_id": "p"}}])
            return ChatResult(generations=[ChatGeneration(message=response)])

    monkeypatch.setitem(TOOL_REGISTRY, "guarded_write", {"tool": guarded_write, "level": 2})
    executor = ReActExecutor(SimpleNamespace(lc_model=RetryModel()))
    result = await executor._execute_with_react("p", {"tool": "guarded_write", "permission_level": 2}, "")
    assert result["outcome_status"] == "unverified"
    assert result["write_may_have_occurred"]
    assert writes == ["p"]


def test_same_batch_cannot_bypass_write_verification():
    message = AIMessage(content="", tool_calls=[
        {"id": str(i), "name": "update_character", "args": {"project_id": "p"}} for i in (1, 2)
    ])
    with pytest.raises(ValueError, match="一个写操作"):
        _guard_model_response({"messages": [message]}, allowed_writes={"update_character"}, project_id="p")


async def test_unverified_summary_does_not_claim_failure_or_suggest_rewrite(monkeypatch):
    from app.core import plan_execute

    llm = SimpleNamespace(lc_model=SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content="全部完成，请重试写入"))))
    monkeypatch.setattr(plan_execute, "_get_llm", lambda: llm)
    result = await plan_execute.aggregate_response_node({"plan": [{"tool": "update_character", "status": "error", "outcome_status": "unverified", "result": "写入可能已发生，回读字段不一致"}]})
    assert "核验未通过" in result["final_response"]
    assert "不要直接重复执行" in result["final_response"]
    assert "全部完成" not in result["final_response"]
