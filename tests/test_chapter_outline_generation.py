"""章纲生成的错误传播、字段校验与上下文回归测试。"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, Project, Outline, Volume, Chapter
from app.services.chapter_outline_generator import ChapterOutlineGenerator
from app.api.chapter_routes import router


def valid_outline():
    return dict(goal="墨笑进入森林", conflict="契约限制技能使用", key_scenes=["接取森林任务", "识破入口陷阱", "击退伏击者"], pov_character="墨笑", locations=["失落森林"], word_budget=3500, pacing_label="quest")


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch):
    monkeypatch.setattr("app.services.chapter_outline_generator.asyncio.sleep", AsyncMock())


@pytest.fixture(autouse=True)
def reset_structured_state():
    """结构化输出路径有"端点不可用"的进程内记忆，逐用例复位，避免互相污染。"""
    from app.llm.llm_client import reset_structured_output_state

    reset_structured_output_state()
    yield
    reset_structured_output_state()


@pytest.mark.asyncio
async def test_outline_prefers_schema_constrained_output():
    """有结构化输出能力时优先走它：枚举由 schema 兜住，不经 chat 路径。"""
    llm = SimpleNamespace(
        structured_json=AsyncMock(return_value=valid_outline()),
        chat=AsyncMock(side_effect=AssertionError("不应回退到 json_object 路径")),
    )
    result = await ChapterOutlineGenerator(llm).generate("p", 2)
    assert result["pacing_label"] == "quest"
    assert llm.structured_json.call_args.kwargs["schema_name"] == "chapter_outline"
    schema = llm.structured_json.call_args.kwargs["schema"]
    assert schema["properties"]["pacing_label"]["enum"] == ["quest", "fire", "constellation"]
    assert "quest/fire/constellation" not in llm.structured_json.call_args.kwargs["user_input"]


@pytest.mark.asyncio
async def test_outline_falls_back_when_structured_unavailable():
    """账号没有 Responses API 时回退到 json_object 路径，并记住不再白试。"""
    from app.llm import llm_client
    from app.llm.llm_client import StructuredOutputUnavailable
    from app.services import chapter_outline_generator as mod

    llm = SimpleNamespace(
        structured_json=AsyncMock(side_effect=StructuredOutputUnavailable("该能力未开放")),
        chat=AsyncMock(return_value=json.dumps(valid_outline())),
    )
    result = await mod.ChapterOutlineGenerator(llm).generate("p", 2)

    assert result["pacing_label"] == "quest"
    llm.chat.assert_awaited()
    assert llm_client.structured_output_available() is False
    # 第二次调用不应再尝试结构化路径
    llm.structured_json.reset_mock()
    await mod.ChapterOutlineGenerator(llm).generate("p", 3)
    llm.structured_json.assert_not_awaited()


@pytest.mark.asyncio
async def test_schema_output_is_still_validated_locally():
    """即使服务端按 schema 输出，也仍然本地校验一遍（纵深防御，不信任单点）。"""
    llm = SimpleNamespace(
        structured_json=AsyncMock(return_value={**valid_outline(), "pacing_label": "quest/fire/constellation"}),
        chat=AsyncMock(return_value=json.dumps(valid_outline())),
    )
    result = await ChapterOutlineGenerator(llm).generate("p", 2)

    assert result["pacing_label"] == "quest"     # 来自回退路径，而不是被污染的结构化结果
    llm.chat.assert_awaited()


@pytest.mark.asyncio
async def test_structured_output_can_be_disabled(monkeypatch):
    """DEEPSEEK_STRUCTURED_OUTPUT=0 时完全不走结构化路径。"""
    monkeypatch.setenv("DEEPSEEK_STRUCTURED_OUTPUT", "0")
    llm = SimpleNamespace(
        structured_json=AsyncMock(side_effect=AssertionError("不应调用")),
        chat=AsyncMock(return_value=json.dumps(valid_outline())),
    )
    result = await ChapterOutlineGenerator(llm).generate("p", 2)
    assert result["pacing_label"] == "quest"
    llm.structured_json.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["", "[]", "{}", '{"goal":"空字段"}', json.dumps({**valid_outline(), "key_scenes": [" ", "场景", "场景"]})])
async def test_invalid_response_never_returns_fallback(raw):
    llm = SimpleNamespace(chat=AsyncMock(return_value=raw))
    with pytest.raises(RuntimeError, match="章纲生成失败"):
        await ChapterOutlineGenerator(llm).generate("p", 2)
    assert llm.chat.await_count == 3


@pytest.mark.asyncio
async def test_validation_error_identifies_invalid_fields():
    invalid = {**valid_outline(), "key_scenes": ["只有一个场景"]}
    llm = SimpleNamespace(chat=AsyncMock(return_value=json.dumps(invalid)))
    with pytest.raises(RuntimeError, match="key_scenes"):
        await ChapterOutlineGenerator(llm).generate("p", 2)


@pytest.mark.asyncio
async def test_prompt_contains_no_placeholder_examples():
    """prompt 示例里不能再出现占位符。

    实测回归：旧示例写 `"pacing_label": "quest/fire/constellation"`，
    deepseek-flash 会原样抄回来（连打 3 次 3 次都抄），而校验是 Literal 三选一 →
    三次重试全废 → 章纲生成必定失败、正文不再生成。
    """
    llm = SimpleNamespace(chat=AsyncMock(return_value=json.dumps(valid_outline())))
    await ChapterOutlineGenerator(llm).generate("p", 2)
    prompt = llm.chat.call_args.kwargs["messages"][1]["content"]
    for placeholder in ("quest/fire/constellation", "场景1", "地点1", "主视角角色", "本章目标（20字内）"):
        assert placeholder not in prompt
    assert '"pacing_label": "quest"' in prompt
    assert "quest（任务推进）" in prompt


@pytest.mark.parametrize(
    "override",
    [
        {"key_scenes": ["场景1", "场景2", "场景3"]},
        {"locations": ["地点1"]},
        {"goal": "本章目标（20字内）"},
        {"pov_character": "主视角角色"},
        {"conflict": "第2章核心剧情推进"},
    ],
)
def test_placeholder_values_are_rejected(override):
    """校验必须拦住 prompt 模板串与历史兜底文案，而不是只拦其中一种。"""
    from app.services.chapter_outline_generator import validate_chapter_outline

    with pytest.raises(ValueError, match="占位内容"):
        validate_chapter_outline({**valid_outline(), **override})


def test_enum_candidate_string_is_rejected():
    """候选值表整串（quest/fire/constellation）必须被拒，不能进正文。"""
    from app.services.chapter_outline_generator import validate_chapter_outline

    with pytest.raises(ValueError):
        validate_chapter_outline({**valid_outline(), "pacing_label": "quest/fire/constellation"})


def test_markdown_with_placeholder_scenes_is_not_accepted():
    """编辑器存档里若是占位场景，按“无有效章纲”处理（宁可重新生成，也不把占位当章纲）。"""
    from app.services.writing_context import read_chapter_outline

    markdown = "## 本章目标\n守住城门\n\n## 核心冲突\n援军未到\n\n## 关键场景\n1. 场景1\n2. 场景2\n"
    assert read_chapter_outline(markdown) is None


def test_placeholder_rules_allow_empty_optional_fields():
    """空字符串是合法值（伏笔等字段本来就允许为空），不能误判成占位。"""
    from app.services.writing_context import find_placeholder_fields, looks_like_placeholder

    assert looks_like_placeholder("") is False
    assert looks_like_placeholder("墨笑在城门口清点残粮") is False
    assert find_placeholder_fields({"goal": "守住城门", "foreshadowing_plant": ""}) == []


@pytest.mark.asyncio
async def test_retry_recovers_and_keeps_user_requirements():
    llm = SimpleNamespace(chat=AsyncMock(side_effect=["{}", json.dumps(valid_outline())]))
    result = await ChapterOutlineGenerator(llm).generate("p", 2, volume_structure={"core_task": "森林试炼"}, user_input="本章不要升级")
    assert result["word_budget"] == 3500
    prompt = llm.chat.call_args.kwargs["messages"][1]["content"]
    assert "本章不要升级" in prompt and "森林试炼" in prompt
    assert llm.chat.call_args.kwargs["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
@pytest.mark.parametrize("status,calls", [(401, 1), (429, 3), (503, 3)])
async def test_http_errors_are_classified(status, calls):
    error = httpx.HTTPStatusError("秘密响应", request=httpx.Request("POST", "https://example.test"), response=httpx.Response(status))
    llm = SimpleNamespace(chat=AsyncMock(side_effect=error))
    with pytest.raises(RuntimeError, match=f"HTTP {status}") as exc:
        await ChapterOutlineGenerator(llm).generate("p", 2)
    assert "秘密响应" not in str(exc.value)
    assert llm.chat.await_count == calls


@pytest.mark.asyncio
async def test_context_includes_markdown_previous_chapter_and_outline():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions.begin() as s:
        s.add(Project(project_id="p", user_id="u", title="小说", config={}, status="created"))
        s.add(Outline(outline_id="o", project_id="p", title="总纲", theme="救赎", content="禁止普通技能", sections=[{"story_arc": "先进入森林再去城堡"}]))
        s.add(Volume(volume_id="v", project_id="p", volume_number=1, title="森林卷", chapter_start=1, chapter_end=10))
        s.add(Chapter(chapter_id="c1", project_id="p", chapter_number=1, status="completed", title="契约", chapter_outline="## 本章目标\n墨笑签下契约", summary="墨笑抵达森林入口"))
        s.add(Chapter(chapter_id="c2", project_id="p", chapter_number=2, status="draft", title="失落森林通关"))
        s.add(Chapter(chapter_id="other", project_id="other", chapter_number=1, status="draft", title="隔离标记"))
    try:
        gen = ChapterOutlineGenerator(None, SimpleNamespace(get_session=sessions))
        text = await gen._build_context("p", 2, 1)
        for expected in ("禁止普通技能", "先进入森林再去城堡", "墨笑签下契约", "墨笑抵达森林入口", "失落森林通关"):
            assert expected in text
        assert "隔离标记" not in text
    finally:
        engine.dispose()


@pytest.mark.parametrize("failed_generation, saved", [(True, True), (False, False), (False, True)])
def test_sse_only_reports_complete_after_successful_save(failed_generation, saved):
    gen = SimpleNamespace(generate=AsyncMock(return_value=valid_outline(), side_effect=RuntimeError("模型请求超时") if failed_generation else None), save_chapter_outline=AsyncMock(return_value=saved))
    app = FastAPI()
    app.include_router(router, prefix="/projects/{project_id}/chapters")
    app.state.chapter_outline_generator = gen
    chapter_gen = SimpleNamespace(
        get_chapter_by_number=AsyncMock(return_value={"chapter_id": "c2", "outline_revision": "base"}),
        update_chapter=AsyncMock(return_value={"chapter_id": "c2", "outline_revision": "saved"} if saved else False),
    )
    app.state.chapter_generator = chapter_gen
    with TestClient(app) as client:
        response = client.post("/projects/p/chapters/2/outline/generate", json={"user_input": "承接契约"})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == ("complete" if saved and not failed_generation else "error")
    assert gen.generate.call_args.kwargs["user_input"] == "承接契约"
    if failed_generation:
        chapter_gen.update_chapter.assert_not_awaited()
