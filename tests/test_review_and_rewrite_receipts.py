"""审查结构化分数与改写工具成功回执的回归测试。"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agents.quality import QualityAgent
from app.core.react_executor import ReActExecutor
from app.tools.execute_tools import review_chapter_quality
from app.tools.query_tools import set_services


async def test_review_formats_real_agent_dimension_shape():
    dimensions = {key: {"overall_score": 81, "issues": []} for key in (
        "high_point", "consistency", "pacing", "ooc", "continuity", "reader_pull"
    )}
    result = QualityAgent._parse_response(json.dumps({"overall_score": 81, "dimensions": dimensions}), 1)
    set_services({"quality_agent": SimpleNamespace(analyze=AsyncMock(return_value=result))})
    try:
        text = await review_chapter_quality.ainvoke({"project_id": "p", "chapter_number": 1, "chapter_content": "正文"})
        assert "总分: 81/100" in text
        assert "爽点: 81" in text and "追读力: 81" in text
        assert "失败" not in text
    finally:
        set_services({})


async def test_review_error_is_not_reported_as_zero_score_success():
    set_services({"quality_agent": SimpleNamespace(analyze=AsyncMock(return_value=QualityAgent._error_result("模型不可用")))})
    try:
        text = await review_chapter_quality.ainvoke({"project_id": "p", "chapter_number": 1, "chapter_content": "正文"})
        assert text == "审查失败: 模型不可用"
    finally:
        set_services({})


async def test_missing_rewrite_content_enters_composition_before_tool_call():
    executor = ReActExecutor(None)
    executor._execute_with_react = AsyncMock(return_value={"status": "completed"})
    step = {"tool": "update_chapter_content", "args": {"chapter_number": 1}, "permission_level": 2}
    await executor._execute_single_tool("p", step, "用户要求加强对话")
    executor._execute_with_react.assert_awaited_once_with("p", step, "用户要求加强对话")


@pytest.mark.parametrize("receipt,expected", [(None, "error"), ("更新章节失败: 保存不可用", "error"), ("第1章已更新", "completed")])
async def test_rewrite_requires_successful_save_receipt(receipt, expected):
    messages = []
    if receipt is not None:
        messages += [AIMessage(content="", tool_calls=[{"id": "save", "name": "update_chapter_content", "args": {}}]),
                     ToolMessage(content=receipt, tool_call_id="save")]
    messages.append(AIMessage(content="改写完成"))
    agent = SimpleNamespace(ainvoke=AsyncMock(return_value={"messages": messages}))
    executor = ReActExecutor(None)
    executor._build_agent = lambda level: agent
    result = await executor._execute_with_react("p", {
        "tool": "update_chapter_content", "args": {"chapter_number": 1},
        "description": "加强对话", "permission_level": 2,
    }, "")
    assert result["status"] == expected
