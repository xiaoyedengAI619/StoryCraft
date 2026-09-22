"""正文修改的执行前拦截和回执回归测试，使用真实 LangGraph，不调用远端模型。"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

from app.core.react_executor import ReActExecutor, _looks_like_tool_error, _guard_model_response
from app.tools.registry import TOOL_REGISTRY


class LocalModel(BaseChatModel):
    reply: AIMessage

    @property
    def _llm_type(self):
        return "local-test"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        reply = AIMessage(content="完成") if any(isinstance(m, ToolMessage) for m in messages) else self.reply
        return ChatResult(generations=[ChatGeneration(message=reply)])


@pytest.mark.parametrize("finish_reason", ["length", "tool_calls"])
async def test_tool_node_runs_only_complete_calls(monkeypatch, finish_reason):
    writes = []

    @tool
    async def test_write(project_id: str) -> str:
        """测试写入计数。"""
        writes.append(project_id)
        return "已保存"

    monkeypatch.setitem(TOOL_REGISTRY, "test_write", {"tool": test_write, "level": 2})
    message = AIMessage(content="", response_metadata={"finish_reason": finish_reason}, tool_calls=[
        {"name": "test_write", "args": {"project_id": "p"}, "id": "write"}
    ])
    executor = ReActExecutor(SimpleNamespace(lc_model=LocalModel(reply=message)))
    result = await executor._execute_with_react("p", {
        "tool": "test_write", "permission_level": 2, "description": "保存", "args": {}
    }, "")
    if finish_reason == "length":
        assert result["status"] == "error"
        assert "截断" in result["result"]
        assert writes == []
    else:
        assert result["status"] == "completed"
        assert writes == ["p"]


@pytest.mark.parametrize("text", ["已拒绝保存", "已拒绝应用补丁", "未解析到任何编辑块", "dry_run：未保存"])
def test_non_save_receipts_are_not_completion(text):
    assert _looks_like_tool_error("apply_chapter_patch", text)


async def test_patch_receipt_completes_whole_rewrite_plan():
    messages = [
        AIMessage(content="", tool_calls=[{"name": "apply_chapter_patch", "args": {}, "id": "patch"}]),
        ToolMessage(content="补丁已保存", tool_call_id="patch"),
        AIMessage(content="修改完成"),
    ]
    executor = ReActExecutor(None)
    executor._build_agent = lambda *args, **kwargs: SimpleNamespace(ainvoke=AsyncMock(return_value={"messages": messages}))
    result = await executor._execute_with_react("p", {"tool": "update_chapter_content", "permission_level": 2}, "")
    assert result["status"] == "completed"


@pytest.mark.parametrize("name,args,expected", [
    # 未授权的写工具 → 权限问题
    ("update_outline", {"project_id": "p"}, "权限不足"),
    # 跨项目 / 跨章节 → 参数问题（措辞要与权限问题区分开，便于排查）
    ("apply_chapter_patch", {"project_id": "other", "chapter_number": 1}, "参数不一致"),
    ("apply_chapter_patch", {"project_id": "p", "chapter_number": 2}, "参数不一致"),
])
def test_model_cannot_expand_step_scope(name, args, expected):
    message = AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": "write"}])
    with pytest.raises(ValueError, match=expected):
        _guard_model_response({"messages": [message]}, allowed_writes={"apply_chapter_patch"}, project_id="p", chapter_number=1)


@pytest.mark.parametrize("tool,args", [
    ("apply_chapter_patch", {"edits": "待应用的补丁", "chapter_number": 1}),
    ("update_chapter_content", {"content": "待保存的正文", "chapter_number": 1}),
])
async def test_missing_revision_triggers_read_before_write(tool, args):
    executor = ReActExecutor(None)
    executor._execute_with_react = AsyncMock(return_value={"status": "completed", "result": "已保存"})
    await executor.execute_step("p", {"tool": tool, "args": args, "permission_level": 2})
    executor._execute_with_react.assert_awaited_once()


@pytest.mark.parametrize("tool,receipt", [
    ("review_chapter_quality",
     "质量审查结果（第 1 章）：\n  总分: 81/100\n  问题: ['读者无法共情主角的动机']\n  建议: ['补充内心独白']"),
    ("review_genre_compliance",
     "题材合规审查（都市）：\n  合规度: 良好\n  风险: ['第 3 段的环境描写失败风险低']"),
    ("analyze_relationships", "关系分析完成：更新 3 条关系，发现 5 次互动"),
    ("extract_entities", "实体提取完成：新增 2 个角色、1 个地点"),
])
def test_success_receipts_with_negative_words_are_not_errors(tool, receipt):
    """审查/分析类成功回执里出现"无法/失败"等词，也不能判成失败。

    这些工具的成功回执包含模型自由文本（审查建议、风险描述），按关键词扫全篇
    会把成功误判成失败，进而污染失败步骤计数。判定必须只看状态前缀。
    """
    assert not _looks_like_tool_error(tool, receipt)


@pytest.mark.parametrize("tool,receipt", [
    ("review_chapter_quality", "审查失败: 模型不可用"),
    ("analyze_relationships", "分析失败: db down"),
    ("generate_chapter_content", "无法生成第 1 章：该章还没有章纲（大纲即法律）。"),
    ("update_chapter_content", "未找到第 1 章"),
    ("update_chapter_content", "已拒绝保存：请先读取 get_chapter_detail，再携带 expected_revision 保存。"),
    # 补丁类：先给改动摘要，保存结果在末尾几行
    ("apply_chapter_patch",
     "第 1 章补丁应用结果（1 处编辑）\n字数: 100 -> 120（+20）\n- 第 1 块：20 字 -> 40 字\n保存失败: db down"),
    ("apply_chapter_patch",
     "第 1 章补丁应用结果（1 处编辑）\n字数: 100 -> 120（+20）\n- 第 1 块：20 字 -> 40 字\n（dry_run：未保存。确认无误后去掉 dry_run 重新调用即可落地。）"),
    ("query_world_setting", "错误：setting_manager 未注入"),
])
def test_failure_receipts_are_still_detected(tool, receipt):
    """收紧判定后，真正的失败（含系统级异常）仍必须识别出来。"""
    assert _looks_like_tool_error(tool, receipt)


def test_query_tool_not_found_is_not_an_error():
    """查询工具的"未找到"是正常空结果，不能算失败。"""
    assert not _looks_like_tool_error("query_world_setting", "未找到世界观设定（项目: p，查询: 掌门）")


FAILED_RECEIPTS = [
    ("create_project", "创建失败: db down"),
    ("create_entity", "新增实体失败: db down"),
    ("apply_chapter_patch", "读取章节失败: disk error"),
    ("extract_entities", "提取失败: timeout"),
    ("generate_chapter_outline", "章纲（第 1 章） ⚠️ 未保存：\n  目标: 调查"),
    ("update_outline", "LLM 返回格式错误，无法解析: invalid"),
    ("update_outline", "LLM 返回的 JSON 格式有误: {"),
    ("update_outline", "项目 p 还没有总纲，请先生成"),
    ("generate_overall_outline", "项目不存在: p"),
    ("upload_reference_material", "上传失败: disk error"),
    ("manage_references", "操作失败: db down"),
    ("manage_references", "不支持的操作: bad。支持: list/delete/info"),
    ("delete_chapter", "删除第 1 章失败"),
]


@pytest.mark.parametrize("name,receipt", FAILED_RECEIPTS)
async def test_existing_failure_receipts_fail_direct_execution(monkeypatch, name, receipt):
    executor = ReActExecutor(None)
    fake_tool = SimpleNamespace(ainvoke=AsyncMock(return_value=receipt))
    monkeypatch.setattr("app.core.react_executor.get_tool", lambda name: fake_tool)
    result = await executor.execute_step("p", {
        "tool": name, "permission_level": 3,
        "args": {"chapter_number": 1, "edits": "补丁", "expected_revision": "版本"},
    })
    assert result["status"] == "error"


@pytest.mark.parametrize("name,receipt", FAILED_RECEIPTS)
async def test_existing_failure_receipts_fail_react_execution(name, receipt):
    messages = [
        AIMessage(content="", tool_calls=[{"name": name, "args": {}, "id": "call"}]),
        ToolMessage(content=receipt, tool_call_id="call"),
        AIMessage(content="已完成"),
    ]
    executor = ReActExecutor(None)
    executor._build_agent = lambda *args, **kwargs: SimpleNamespace(ainvoke=AsyncMock(return_value={"messages": messages}))
    result = await executor._execute_with_react("p", {"tool": name, "permission_level": 3}, "")
    assert result["status"] == "error"


@pytest.mark.parametrize("line", ["保存失败是主角失去证据的原因。", "dry_run 是故事中的程序名称。", "（dry_run 是角色的代号）"])
@pytest.mark.parametrize("name", ["review_chapter_quality", "review_genre_compliance"])
def test_review_body_is_not_a_patch_receipt(name, line):
    assert not _looks_like_tool_error(name, "审查结果：\n摘要：\n" + line)


def test_patch_only_checks_final_status_line():
    assert not _looks_like_tool_error("apply_chapter_patch", "补丁应用结果\n保存失败的案例说明\n已保存，当前字数: 100")
    assert _looks_like_tool_error("apply_chapter_patch", "补丁应用结果\n保存失败: db down\n\n")


def test_saved_outline_can_contain_negative_plot_description():
    assert not _looks_like_tool_error("generate_chapter_outline", "章纲（第 1 章） ✅ 已保存：\n目标: 主角发现证据未保存")
    assert not _looks_like_tool_error("update_outline", "大纲已更新：\n保存失败是故事的转折点")


def test_setting_content_is_not_a_system_error():
    assert not _looks_like_tool_error("update_world_setting", "世界观设定已更新：角色因权限不足无法进入数据库")
