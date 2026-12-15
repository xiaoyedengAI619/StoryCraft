"""正文生成前置条件和后处理状态回归测试。"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api.chapter_stream_routes import router, _run_post_processing
from app.core.chapter_analyzer import ChapterAnalyzer
from app.llm.llm_client import LLMClient


def _brief():
    return {
        "task_brief": {"core_mission": {"goal": "进入失落森林"}},
        "formatted_output": "写作简报",
    }


def _app_with_outline_generator(outline_generator):
    app = FastAPI()
    app.include_router(router, prefix="/projects/{project_id}/chapters")
    app.state.context_agent = SimpleNamespace(generate_writing_brief=AsyncMock(return_value=_brief()))
    app.state.data_agent = object()
    app.state.llm_client = SimpleNamespace(chat_stream=AsyncMock())
    app.state.chapter_generator = SimpleNamespace(upsert_chapter=AsyncMock())
    app.state.chapter_outline_generator = outline_generator
    return app


def _events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


async def test_disconnect_never_finishes_partial_output():
    from app.api.chapter_stream_routes import _stream_generate
    async def stream(**kwargs):
        yield "前半段"
        yield "后半段"
    req = SimpleNamespace(is_disconnected=AsyncMock(side_effect=[False, True]))
    chunks = _stream_generate(SimpleNamespace(chat_stream=stream), "生成", req)
    assert await anext(chunks) == "前半段"
    with pytest.raises(ConnectionAbortedError):
        await anext(chunks)


def test_outline_generation_failure_stops_before_building_brief():
    outline_generator = SimpleNamespace(
        generate=AsyncMock(side_effect=RuntimeError("章纲字段校验失败：key_scenes")),
        save_chapter_outline=AsyncMock(),
    )
    app = _app_with_outline_generator(outline_generator)
    with TestClient(app) as client:
        response = client.post(
            "/projects/p/chapters/generate/stream",
            json={"project_id": "p", "chapter_number": 6, "user_instruction": "不要升级"},
        )

    events = _events(response)
    assert events[-1]["type"] == "error"
    assert not any(event["type"] == "content" for event in events)
    app.state.context_agent.generate_writing_brief.assert_not_awaited()
    assert outline_generator.generate.call_args.kwargs["user_input"] == "不要升级"
    app.state.chapter_generator.upsert_chapter.assert_not_awaited()
    app.state.llm_client.chat_stream.assert_not_called()


def test_outline_save_failure_stops_chapter_generation():
    outline = {
        "goal": "进入森林", "conflict": "契约限制技能", "key_scenes": ["接任务", "遇伏击", "找到入口"],
        "pov_character": "墨笑", "locations": ["失落森林"], "word_budget": 3500, "pacing_label": "quest",
    }
    outline_generator = SimpleNamespace(
        generate=AsyncMock(return_value=outline),
        save_chapter_outline=AsyncMock(return_value=False),
    )
    app = _app_with_outline_generator(outline_generator)
    with TestClient(app) as client:
        response = client.post(
            "/projects/p/chapters/generate/stream",
            json={"project_id": "p", "chapter_number": 6},
        )

    assert _events(response)[-1]["type"] == "error"
    app.state.chapter_generator.upsert_chapter.assert_not_awaited()
    app.state.llm_client.chat_stream.assert_not_called()


def test_final_outline_drives_brief_body_and_review():
    from app.api.chapter_stream_routes import _build_generation_prompt
    outline = dict(goal="守住入口", conflict="敌人围攻", key_scenes=["发现敌人", "守住入口", "等待援军"], pov_character="墨笑", locations=["森林"], word_budget=3500, pacing_label="quest", foreshadowing_resolve="玉佩秘密", time_anchor="第三日夜晚")
    order = []
    async def generate(**kwargs):
        order.append("outline")
        return outline
    async def save(*args):
        order.append("save")
        return True
    async def brief(**kwargs):
        order.append("brief")
        assert all(kwargs["chapter_outline"][key] == value for key, value in outline.items())
        return {**_brief(), "task_brief": {"core_mission": {"goal": "守住入口"}, "world_constraints": {"hard_rules": ["不能学习普通技能"]}}, "formatted_output": "守住入口"}
    prompts = []
    async def stream(**kwargs):
        prompts.append(kwargs["messages"][0]["content"])
        yield "已保存正文"
    gen = SimpleNamespace(generate=AsyncMock(side_effect=generate), save_chapter_outline=AsyncMock(side_effect=save))
    app = _app_with_outline_generator(gen)
    app.state.context_agent.generate_writing_brief = AsyncMock(side_effect=brief)
    app.state.llm_client.chat_stream = stream
    app.state.chapter_generator.upsert_chapter.return_value = "c6"
    app.state.data_agent = SimpleNamespace(process_chapter=AsyncMock(return_value={}))
    quality = SimpleNamespace(analyze=AsyncMock(return_value={}))
    app.state.quality_agent = quality
    with TestClient(app) as client:
        response = client.post("/projects/p/chapters/generate/stream", json={"project_id": "p", "chapter_number": 6})
    assert _events(response)[-1]["type"] == "done"
    assert order == ["outline", "save", "brief"]
    assert "玉佩秘密" in prompts[0] and "第三日夜晚" in prompts[0]
    ctx = quality.analyze.call_args.kwargs["context"]
    assert "不能学习普通技能" in ctx["known_settings"]
    assert "玉佩秘密" in ctx["chapter_outline"]
    assert "末尾约束" in _build_generation_prompt(6, _brief(), "正文约束" * 1000 + "末尾约束")


def test_brief_formatter_keeps_world_constraints():
    from app.services.context_agent import ContextAgent
    agent = ContextAgent.__new__(ContextAgent)
    task = {"world_constraints": {"hard_rules": ["禁止普通技能"], "power_system_context": "契约不可撤销"}, "project_constraints": "总纲末尾：必须隐藏身份"}
    text = agent._format_with_template(task, {}, {}, 2)
    for rule in ("禁止普通技能", "契约不可撤销", "必须隐藏身份"):
        assert rule in text


@pytest.mark.asyncio
async def test_quality_agent_prefers_schema_constrained_output(monkeypatch):
    """质量审查优先走 schema 强约束：六个维度必须齐全，避免半截结果被当成审查完成。"""
    from app.agents.quality import QualityAgent
    from app.llm.llm_client import reset_structured_output_state

    monkeypatch.delenv("DEEPSEEK_STRUCTURED_OUTPUT", raising=False)
    reset_structured_output_state()
    payload = {
        "overall_score": 82,
        "dimensions": {
            name: {"overall_score": 80, "pass": True, "issues": [], "summary": "ok"}
            for name in ("high_point", "consistency", "pacing", "ooc", "continuity", "reader_pull")
        },
        "key_issues": ["时间线轻微跳跃"],
        "suggestions": ["补一句过渡"],
    }
    llm = SimpleNamespace(
        structured_json=AsyncMock(return_value=payload),
        generate=AsyncMock(side_effect=AssertionError("不应回退到 json_object")),
    )
    try:
        result = await QualityAgent(llm).analyze("正文", 3, {})
    finally:
        reset_structured_output_state()

    assert result["total_score"] == 82
    assert "error" not in result
    schema = llm.structured_json.call_args.kwargs["schema"]
    assert sorted(schema["properties"]["dimensions"]["required"]) == [
        "consistency", "continuity", "high_point", "ooc", "pacing", "reader_pull",
    ]
    llm.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_genre_agent_prefers_schema_constrained_output(monkeypatch):
    from app.agents.genre import GenreAgent
    from app.llm.llm_client import reset_structured_output_state

    monkeypatch.delenv("DEEPSEEK_STRUCTURED_OUTPUT", raising=False)
    reset_structured_output_state()
    llm = SimpleNamespace(
        structured_json=AsyncMock(return_value={
            "overall_score": 88, "genre_fit": 0.9, "pass": True,
            "issues": [], "summary": "符合玄幻的爽点节奏",
        }),
        generate=AsyncMock(side_effect=AssertionError("不应回退到 json_object")),
    )
    try:
        result = await GenreAgent(llm).analyze(chapter_content="正文", genre="玄幻", chapter_number=3)
    finally:
        reset_structured_output_state()

    assert result["genre_score"] == 88
    assert result["pass"] is True
    schema = llm.structured_json.call_args.kwargs["schema"]
    assert schema["properties"]["pass"]["type"] == "boolean"
    llm.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_quality_prompt_compares_outline():
    from app.agents.quality import QualityAgent
    llm = SimpleNamespace(generate=AsyncMock(return_value='{}'))
    agent = QualityAgent(llm)
    agent._system_prompt = "质量审查"
    await agent.analyze("正文", 6, {"chapter_outline": "必须回收玉佩伏笔", "known_settings": "禁止普通技能"})
    prompt = llm.generate.call_args.kwargs["prompt"]
    assert "必须回收玉佩伏笔" in prompt
    assert "禁止普通技能" in prompt


def test_saved_markdown_is_used_without_regenerating():
    markdown = "## 本章目标\n守住城门\n\n## 核心冲突\n援军未到\n\n## 关键场景\n1. 撤走平民\n2. 守住城门\n\n**伏笔回收**：铜钥匙秘密\n\n**时间锚点**：黎明前"
    gen = SimpleNamespace(generate=AsyncMock(), save_chapter_outline=AsyncMock())
    app = _app_with_outline_generator(gen)
    session = MagicMock()
    session.query.return_value.filter_by.return_value.first.return_value = SimpleNamespace(chapter_id="c6", chapter_outline=json.dumps(markdown))
    session.query.return_value.join.return_value.filter.return_value.first.return_value = None
    session.__enter__.return_value = session
    app.state.db = SimpleNamespace(get_session=lambda: session)
    seen = []
    async def stream(**kwargs):
        seen.append(kwargs["messages"][0]["content"])
        yield "正文"
    app.state.llm_client.chat_stream = stream
    app.state.data_agent = SimpleNamespace(process_chapter=AsyncMock(return_value={}))
    app.state.chapter_generator.upsert_chapter.return_value = "c6"
    with TestClient(app) as client:
        result = client.post("/projects/p/chapters/generate/stream", json={"project_id": "p", "chapter_number": 6})
    assert _events(result)[-1]["type"] == "done"
    gen.generate.assert_not_awaited()
    assert markdown in seen[0]
    used = app.state.context_agent.generate_writing_brief.call_args.kwargs["chapter_outline"]
    assert used["goal"] == "守住城门"
    assert used["time_anchor"] == "黎明前"
    assert used["foreshadowing_resolve"] == "铜钥匙秘密"


@pytest.mark.asyncio
async def test_shared_constraints_include_full_outline_settings_and_isolate_projects():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db.models import Base, Outline, WorldSetting, Chapter
    from app.services.writing_context import load_project_constraints
    from app.services.chapter_outline_generator import ChapterOutlineGenerator
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions.begin() as session:
        session.add(Outline(outline_id="o", project_id="p", title="总纲", content="大纲" * 13000 + "最终禁止使用火系"))
        session.add(WorldSetting(setting_id="s", project_id="p", hard_rules=["禁止普通技能"], power_system=[{"realm": "凡人", "abilities": ["契约能力"]}]))
        session.add(WorldSetting(setting_id="other", project_id="other", hard_rules=["隔离标记"]))
        session.add(Chapter(chapter_id="c", project_id="p", chapter_number=1, status="draft", chapter_outline={"goal": "守门", "conflict": "被围攻", "key_scenes": ["等待援军"], "foreshadowing_resolve": "铜钥匙"}))
    try:
        db = SimpleNamespace(get_session=sessions)
        source = load_project_constraints(db, "p")
        generated_context = await ChapterOutlineGenerator(None, db)._build_context("p", 1, 1)
        assert source in generated_context
        for expected in ("最终禁止使用火系", "禁止普通技能", "契约能力"):
            assert expected in source
        assert "隔离标记" not in source
        from app.api.review_routes import _prepare_context
        review = await _prepare_context("p", 1, SimpleNamespace(list_entities=AsyncMock(return_value=[])), SimpleNamespace(db=db, load_state=AsyncMock(side_effect=ValueError("无状态"))))
        assert source in review["known_settings"]
        assert "铜钥匙" in review["chapter_outline"]
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_chapter_analyzer_requests_json_object():
    llm = SimpleNamespace(chat=AsyncMock(return_value=json.dumps({
        "hook": {"type": "悬念钩", "strength": "strong"},
        "strand": "quest", "ending_emotion": "期待",
        "cool_points": [], "entities": [], "foreshadowing": [],
    })))
    await ChapterAnalyzer(llm).analyze("正文")
    assert llm.chat.call_args.kwargs["response_format"] == {"type": "json_object"}
    prompt = llm.chat.call_args.kwargs["messages"][0]["content"]
    assert '{{\n  "hook"' not in prompt
    assert '{\n  "hook"' in prompt


@pytest.mark.asyncio
async def test_chapter_analyzer_uses_schema_constrained_output(monkeypatch):
    """信息抽取优先走 schema 强约束：strand 非法取值会让 DataAgent 直接抛错。"""
    monkeypatch.delenv("DEEPSEEK_STRUCTURED_OUTPUT", raising=False)
    analysis = {
        "hook": {"type": "悬念钩", "strength": "strong", "content": "有人敲门"},
        "strand": "quest", "ending_emotion": "期待",
        "cool_points": [], "entities": [{"type": "character", "name": "林砚"}], "foreshadowing": [],
    }
    llm = SimpleNamespace(
        structured_json=AsyncMock(return_value=analysis),
        chat=AsyncMock(side_effect=AssertionError("不应回退")),
    )
    result = await ChapterAnalyzer(llm).analyze("正文", "玄幻")

    assert result["strand"] == "quest"
    schema = llm.structured_json.call_args.kwargs["schema"]
    assert schema["properties"]["strand"]["enum"] == ["quest", "fire", "constellation"]
    assert llm.structured_json.call_args.kwargs["schema_name"] == "chapter_analysis"
    llm.chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_chapter_analyzer_falls_back_to_json_object(monkeypatch):
    """结构化输出失败时仍能产出分析结果（自托管用户可能没有该能力）。"""
    from app.llm.llm_client import StructuredOutputUnavailable, reset_structured_output_state

    monkeypatch.delenv("DEEPSEEK_STRUCTURED_OUTPUT", raising=False)
    reset_structured_output_state()
    llm = SimpleNamespace(
        structured_json=AsyncMock(side_effect=StructuredOutputUnavailable("未开放")),
        chat=AsyncMock(return_value=json.dumps({
            "hook": {"type": "悬念钩", "strength": "strong"},
            "strand": "fire", "ending_emotion": "期待",
            "cool_points": [], "entities": [], "foreshadowing": [],
        })),
    )
    try:
        result = await ChapterAnalyzer(llm).analyze("正文")
        assert result["strand"] == "fire"
        llm.chat.assert_awaited()
    finally:
        reset_structured_output_state()


@pytest.mark.asyncio
async def test_llm_client_reports_finish_reason_for_empty_response():
    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": ""}, "finish_reason": "length"}], "usage": {"completion_tokens": 2000}}

    client = LLMClient.__new__(LLMClient)
    client.api_key = "test-key"
    client.base_url = "https://example.test"
    client.model = "test-model"
    client.http_client = SimpleNamespace(post=AsyncMock(return_value=FakeResponse()))

    with pytest.raises(ValueError, match="finish_reason=length"):
        await client.chat([{"role": "user", "content": "返回JSON"}])


@pytest.mark.asyncio
async def test_post_processing_reports_failed_components():
    data_agent = SimpleNamespace(process_chapter=AsyncMock(side_effect=ValueError("空响应")))
    state = SimpleNamespace(data_agent=data_agent)
    req = SimpleNamespace(app=SimpleNamespace(state=state))

    result = await _run_post_processing(req, "p", 6, "c6", "正文")

    assert result["status"] == "partial_failed"
    assert result["failed_components"] == ["data_agent"]
    assert result["failures"][0]["error_type"] == "ValueError"
    # 必须带上真实错误原文与重试提示，否则用户无法判断原因
    assert "空响应" in result["failures"][0]["message"]
    assert "data_agent" in result["failures"][0]["hint"]


@pytest.mark.asyncio
async def test_post_processing_does_not_accept_agent_error_results():
    from app.agents.quality import QualityAgent
    state = SimpleNamespace(
        quality_agent=SimpleNamespace(analyze=AsyncMock(return_value=QualityAgent._error_result("空响应"))),
        relationship_agent=SimpleNamespace(process_chapter=AsyncMock(return_value={"error": "空响应", "updated": 0})),
    )
    result = await _run_post_processing(SimpleNamespace(app=SimpleNamespace(state=state)), "p", 1, "c", "正文", review_context={})
    assert result["status"] == "partial_failed"
    assert set(result["failed_components"]) == {"quality_agent", "relationship_agent"}
    assert result["quality"] is None


def test_genre_parse_failure_does_not_pass_review():
    from app.agents.genre import GenreAgent
    result = GenreAgent._parse_response("不是 JSON", "玄幻")
    assert result["pass"] is False
    assert result["error"]


def test_post_processing_can_be_rerun_for_saved_chapter():
    chapter = {"chapter_id": "c6", "content": "已保存正文"}
    chapter_generator = SimpleNamespace(get_chapter_by_number=AsyncMock(return_value=chapter))
    data_agent = SimpleNamespace(process_chapter=AsyncMock(return_value={"entities": []}))
    app = FastAPI()
    app.include_router(router, prefix="/projects/{project_id}/chapters")
    app.state.chapter_generator = chapter_generator
    app.state.data_agent = data_agent
    app.state.relationship_agent = SimpleNamespace(process_chapter=AsyncMock(return_value={}))

    with TestClient(app) as client:
        response = client.post("/projects/p/chapters/6/post-process", json={"genre": "玄幻"})

    assert response.status_code == 200
    assert response.json()["status"] == "success"
    data_agent.process_chapter.assert_awaited_once()
    app.state.relationship_agent.process_chapter.assert_not_called()


def test_review_only_retry_does_not_repeat_data_updates():
    chapter = {"chapter_id": "c", "content": "正文"}
    app = FastAPI()
    app.include_router(router, prefix="/projects/{project_id}/chapters")
    app.state.chapter_generator = SimpleNamespace(get_chapter_by_number=AsyncMock(return_value=chapter))
    app.state.data_agent = SimpleNamespace(process_chapter=AsyncMock(return_value={}))
    app.state.relationship_agent = SimpleNamespace(process_chapter=AsyncMock(return_value={}))
    app.state.quality_agent = SimpleNamespace(analyze=AsyncMock(return_value={"total_score": 80}))
    with TestClient(app) as client:
        response = client.post("/projects/p/chapters/1/post-process", json={"components": ["quality_agent"]})
    assert response.status_code == 200
    app.state.quality_agent.analyze.assert_awaited_once()
    app.state.data_agent.process_chapter.assert_not_called()
    app.state.relationship_agent.process_chapter.assert_not_called()
