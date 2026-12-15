"""
章节流式生成 API

整合 Context Agent + LLM 流式生成 + DAG 后处理管道
Phase 3: 已接入完整 DAG 管道（保存→数据提取→关系分析→审查→Lint→汇总）
"""

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks, Request
from fastapi.responses import StreamingResponse
from typing import AsyncGenerator, Optional, Literal
from pydantic import BaseModel, Field
import json
import asyncio
import uuid
from pathlib import Path
from datetime import datetime
from loguru import logger

from app.services.context_agent import ContextAgent
from app.services.data_agent import DataAgent
from app.services.chapter_generator import ChapterGenerator
from app.llm.llm_client import LLMClient
from app.api.chapter_routes import get_chapter_generator
from app.services.chapter_outline_generator import validate_chapter_outline
from app.services.writing_context import read_chapter_outline, format_chapter_outline, load_project_constraints


router = APIRouter(tags=["chapters-stream"])


class GenerateChapterRequest(BaseModel):
    """章节生成请求（强制从 Request Body 读取）"""
    project_id: str
    chapter_number: int
    genre: str = "玄幻"
    user_instruction: str = ""  # 用户额外指令
    current_context: str = ""   # 当前上下文（可能包含几千字，必须从 Body 读取）
    # 目标章节**已有正文**时必须带：读取接口返回的 revision。
    # 重新生成会整章覆盖，没有基准就可能盖掉编辑器/AI 刚保存的新稿（Codex 2026-09 遗留项）。
    expected_revision: str | None = None
    chapter_id: str | None = None


class GenerateChapterResponse(BaseModel):
    """章节生成响应"""
    chapter_number: int
    content: str
    word_count: int
    hook_type: str
    strand: str
    cool_points_count: int


class PostProcessRequest(BaseModel):
    """按组件补跑后处理；关系分析为增量更新，未实现幂等前不允许重放。"""
    genre: str = "玄幻"
    components: list[Literal["data_agent", "quality_agent", "genre_agent", "chapter_linter"]] = Field(
        default_factory=lambda: ["data_agent", "quality_agent", "genre_agent", "chapter_linter"],
        min_length=1,
    )


# 依赖注入（从 App State 获取）
async def get_context_agent(request: Request) -> ContextAgent:
    agent = getattr(request.app.state, "context_agent", None)
    if not agent:
        raise HTTPException(status_code=503, detail="Context Agent 未初始化")
    return agent


async def get_data_agent(request: Request) -> DataAgent:
    agent = getattr(request.app.state, "data_agent", None)
    if not agent:
        raise HTTPException(status_code=503, detail="Data Agent 未初始化")
    return agent


async def get_llm_client(request: Request) -> LLMClient:
    client = getattr(request.app.state, "llm_client", None)
    if not client:
        raise HTTPException(status_code=503, detail="LLM Client 未初始化")
    return client


@router.post("/generate/stream")
async def generate_chapter_stream(
    project_id: str,
    req: Request,
    body: GenerateChapterRequest,
    background_tasks: BackgroundTasks,
    context_agent: ContextAgent = Depends(get_context_agent),
    data_agent: DataAgent = Depends(get_data_agent),
    llm_client: LLMClient = Depends(get_llm_client),
    chapter_gen: ChapterGenerator = Depends(get_chapter_generator),
):
    """
    流式生成章节（Phase 3: 完整 DAG 后处理管道）

    SSE 事件序列：
    - brief: 写作简报
    - content: 流式正文
    - post_processing: 后处理进度提示
    - result: 保存+提取+审查+关系+Lint 汇总结果
    - done: 完成
    - error: 错误
    """

    # 路径里的 project_id 与请求体里的必须一致：读取/保存都用路径值，旧实现不核对，
    # 于是请求体写 A、路径写 B 时，校验的是 A、写进去的是 B（Codex 2026-09 P1）。
    if body.project_id and body.project_id != project_id:
        raise HTTPException(
            status_code=400,
            detail=(
                f"project_id 不一致：路径是 {project_id}，请求体是 {body.project_id}。"
                "为避免校验 A 项目、写入 B 项目，本次生成已拒绝。"
            ),
        )

    # 生成前先做"目标章节已有正文"的基准校验：**在流开始之前**拒绝，
    # 免得白花一次 API 才发现不该覆盖（也免得把新稿盖掉）。
    # 这里记下的基准不会只用一次：落库那一刻还要再校验一次（见下方 upsert_chapter）。
    # **身份和版本都要记**：只记正文指纹挡不住"删掉旧章 + 同章号、同内容重建"
    # （指纹是内容哈希，重建出来的章完全一样），那样生成结果会落进另一个 chapter_id。
    base_revision: Optional[str] = None
    base_chapter_id: Optional[str] = None
    expect_new = False
    lookup = getattr(chapter_gen, "get_chapter_by_number", None)
    if lookup is None:
        # 注入的是精简替身（测试常见）→ 明说跳过，不静默地把这道闸消失掉
        logger.warning("[generate/stream] chapter_generator 没有 get_chapter_by_number，跳过覆盖基准校验")
    else:
        from app.core.read_budget import chapter_revision

        existing = await lookup(project_id, body.chapter_number)
        if body.chapter_id is not None and (not existing or existing.get("chapter_id") != body.chapter_id):
            raise HTTPException(status_code=409, detail="生成目标已变化，请重新加载章节")
        if existing:
            # 用**正文本身**判断"有没有内容"，不看 `word_count` 列：
            # 这一列历史上漏算过（word_count 曾按整篇正文文件算），
            # 拿它当闸门会让"已有正文"的章节漏过校验。
            content_text = existing.get("content") or ""
            current = chapter_revision(content_text)
            base_revision = current
            base_chapter_id = existing.get("chapter_id")
            if content_text.strip():
                words = existing.get("word_count") or len(content_text)
                if not body.expected_revision:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"第 {body.chapter_number} 章已有正文（{words} 字）。"
                            f"重新生成会整章覆盖它；请先读取这一章（拿到 revision）或在编辑器里确认后再生成。"
                        ),
                    )
                if body.expected_revision != current:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"第 {body.chapter_number} 章在你打开之后又被改过（当前指纹 {current[:12]}…，"
                            f"你基于 {str(body.expected_revision)[:12]}…）。请重新加载这一章再生成，"
                            f"否则会覆盖掉新的内容。"
                        ),
                    )
            elif body.expected_revision and body.expected_revision != current:
                # 空占位章也接受基准：带了就必须对得上，否则说明章号已经换了对象
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"第 {body.chapter_number} 章的状态在你打开之后变了（当前指纹 {current[:12]}…，"
                        f"你基于 {str(body.expected_revision)[:12]}…）。请重新加载这一章再生成。"
                    ),
                )
        else:
            # 读到的是"这一章还不存在"：落库时必须仍然不存在，不能把别人新建的正文盖掉
            expect_new = True

    async def generate() -> AsyncGenerator[str, None]:
        try:
            if await req.is_disconnected():
                return

            # Step 1: 确认最终章纲，之后再构建写作简报
            chapter_outline_text = ""
            review_feedback = ""
            word_budget = 0
            db = getattr(req.app.state, "db", None)
            chapter_outline_gen = getattr(req.app.state, "chapter_outline_generator", None)

            # 2a. 读取并校验已有章纲
            from app.core.read_budget import outline_revision
            outline_base = ("", "")
            existing_outline = None
            if db:
                from app.db.models import Chapter as ChModel
                with db.get_session() as s:
                    ch = s.query(ChModel).filter_by(
                        project_id=project_id, chapter_number=body.chapter_number
                    ).first()
                    if ch:
                        outline_base = (ch.chapter_id, outline_revision(ch.chapter_outline))
                    if ch and ch.chapter_outline:
                        existing_outline = read_chapter_outline(ch.chapter_outline)
                    s.expunge_all()

            # 2b. 无有效章纲则自动生成；失败必须终止正文生成
            if not existing_outline:
                if not chapter_outline_gen:
                    raise RuntimeError("当前章节没有有效章纲，且章纲生成器未初始化")
                try:
                    yield f"data: {json.dumps({'type': 'progress', 'message': f'自动生成第{body.chapter_number}章章纲...'}, ensure_ascii=False)}\n\n"
                except (ConnectionError, BrokenPipeError):
                    return
                outline_data = await chapter_outline_gen.generate(
                    project_id=project_id,
                    chapter_number=body.chapter_number,
                    user_input=body.user_instruction or "",
                )
                outline_data = validate_chapter_outline(outline_data)
                saved = await chapter_outline_gen.save_chapter_outline(
                    project_id, body.chapter_number, outline_data, outline_base
                )
                if not saved:
                    raise RuntimeError(f"第{body.chapter_number}章章纲保存失败，正文生成已停止")
                existing_outline = outline_data
                logger.info(f"第{body.chapter_number}章章纲自动生成完成")

            # Step 2: 简报与正文均使用本次确认的章纲，避免混入旧任务
            chapter_outline_text = format_chapter_outline(existing_outline)
            brief = await context_agent.generate_writing_brief(
                project_id=project_id,
                chapter_number=body.chapter_number,
                chapter_outline=existing_outline,
            )
            if await req.is_disconnected():
                return
            try:
                yield f"data: {json.dumps({'type': 'brief', 'data': brief['task_brief']}, ensure_ascii=False)}\n\n"
            except (ConnectionError, BrokenPipeError):
                # 客户端已断开：与其它 yield 保持一致，直接收工而不是走进错误分支
                return
            task = brief.get("task_brief", {})
            review_context = {
                "known_settings": task.get("project_constraints", "") + "\n" + json.dumps(task.get("world_constraints", {}), ensure_ascii=False),
                "chapter_outline": chapter_outline_text,
                "genre": body.genre,
            }

            # 2d. 查询上一章审查反馈（失败不影响已验证的章纲）
            try:
                if db and body.chapter_number > 1:
                    from app.db.models import Chapter as ChModel
                    from app.db.models import ReviewMetric
                    from sqlalchemy import and_ as sa_and
                    with db.get_session() as s:
                        prev_metric = (
                            s.query(ReviewMetric).join(
                                ChModel, ReviewMetric.chapter_id == ChModel.chapter_id
                            ).filter(sa_and(
                                ChModel.project_id == project_id,
                                ChModel.chapter_number == body.chapter_number - 1,
                            )).first()
                        )
                        if prev_metric:
                            scores = []
                            if prev_metric.consistency_score is not None:
                                scores.append(prev_metric.consistency_score)
                            if prev_metric.ooc_score is not None:
                                scores.append(prev_metric.ooc_score)
                            if prev_metric.pacing_score is not None:
                                scores.append(prev_metric.pacing_score)
                            avg = sum(scores) / len(scores) if scores else 100
                            if avg < 60:
                                issues = prev_metric.issues or []
                                if isinstance(issues, str):
                                    issues = [issues]
                                flat_issues = []
                                for item in (issues or [])[:3]:
                                    if isinstance(item, str):
                                        flat_issues.append(item)
                                    elif isinstance(item, dict):
                                        flat_issues.append(item.get('description', item.get('summary', str(item))))
                                    else:
                                        flat_issues.append(str(item))
                                review_feedback = f"上一章质量评分 {avg:.0f}/100。主要问题：{'；'.join(flat_issues) or '质量不达标'}。请在本章中避免这些问题。"
                        s.expunge_all()
            except Exception as e:
                logger.warning(f"上一章审查反馈读取失败（非致命）: {e}")

            # 字数预算
            wc = getattr(req.app.state, "word_count_controller", None)
            if wc:
                try:
                    outline_info = brief.get("task_brief", brief).get("core_mission", {})
                    result = await wc.estimate_word_count(outline_info, body.chapter_number)
                    word_budget = result.get("estimated", 0) if isinstance(result, dict) else 0
                except Exception:
                    pass

            # Step 3: 流式生成章节内容
            logger.info("开始流式生成章节内容...")
            generation_prompt = _build_generation_prompt(
                body.chapter_number,
                brief, chapter_outline_text,
                user_instruction=body.user_instruction or "",
                word_budget=word_budget,
                review_feedback=review_feedback,
            )

            full_content = ""
            chunk_count = 0
            async for chunk in _stream_generate(llm_client, generation_prompt, req):
                chunk_count += 1
                if chunk_count % 10 == 0 and await req.is_disconnected():
                    return
                full_content += chunk
                try:
                    yield f"data: {json.dumps({'type': 'content', 'data': chunk}, ensure_ascii=False)}\n\n"
                except (ConnectionError, BrokenPipeError):
                    return

            if await req.is_disconnected():
                return
            if not full_content.strip():
                raise ValueError("未收到有效正文，已取消保存")
            logger.info(f"章节生成完成，共 {len(full_content)} 字")

            # Step 3: 保存章节到数据库和文件系统
            try:
                yield f"data: {json.dumps({'type': 'post_processing', 'data': '正在保存章节...'}, ensure_ascii=False)}\n\n"
            except (ConnectionError, BrokenPipeError):
                return

            title = brief["task_brief"]["core_mission"]["goal"][:50]

            # Step 4: 统一保存（upsert）
            # 带上生成开始前记下的基准（身份 + 版本）：生成期间编辑器/AI 写进新内容、
            # 甚至"删掉这一章再用同章号同内容重建"时都拒绝落库
            # （只在流开始前检查一次的话，这几分钟窗口里的新稿/新章会被盖掉）。
            chapter_id = await chapter_gen.upsert_chapter(
                project_id=project_id,
                chapter_number=body.chapter_number,
                title=title,
                content=full_content,
                expected_revision=base_revision,
                expected_chapter_id=base_chapter_id,
                expect_new=expect_new,
            )

            # Step 5: 执行后处理管道（DataAgent + RelationshipAgent + QualityAgent + GenreAgent + Linter）
            post_result = await _run_post_processing(
                req=req,
                project_id=project_id,
                chapter_number=body.chapter_number,
                chapter_id=chapter_id,
                chapter_content=full_content,
                genre=body.genre,
                review_context=review_context,
            )

            # 发送后处理结果
            try:
                yield f"data: {json.dumps({'type': 'result', 'data': post_result}, ensure_ascii=False)}\n\n"
            except (ConnectionError, BrokenPipeError):
                return

            try:
                yield f"data: {json.dumps({'type': 'done', 'data': {'chapter_id': chapter_id, 'word_count': len(full_content)}}, ensure_ascii=False)}\n\n"
            except (ConnectionError, BrokenPipeError):
                return

        except Exception as e:
            logger.error(f"章节生成失败: {e}")
            try:
                error_payload = json.dumps({
                    "type": "error",
                    "message": str(e),
                    "error_type": type(e).__name__
                }, ensure_ascii=False)
                yield f"data: {error_payload}\n\n"
            except (ConnectionError, BrokenPipeError):
                return

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@router.post("/{chapter_number}/post-process")
async def rerun_chapter_post_processing(
    project_id: str,
    chapter_number: int,
    req: Request,
    body: PostProcessRequest,
    chapter_gen: ChapterGenerator = Depends(get_chapter_generator),
):
    """补跑指定组件；关系分析暂不支持重试，避免重复增加关系强度。"""
    chapter = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    content = chapter.get("content", "")
    if not content.strip():
        raise HTTPException(status_code=400, detail="章节正文为空，无法执行后处理")
    return await _run_post_processing(
        req=req,
        project_id=project_id,
        chapter_number=chapter_number,
        chapter_id=chapter["chapter_id"],
        chapter_content=content,
        genre=body.genre,
        components=set(body.components),
    )


def _build_generation_prompt(
    chapter_number: int,
    brief: dict,
    chapter_outline: str = "",
    user_instruction: str = "",
    word_budget: int = 0,
    review_feedback: str = "",
) -> str:
    """构建生成 Prompt"""
    formatted_brief = brief.get("formatted_output", "")

    sections: list[str] = [formatted_brief]

    if chapter_outline:
        sections.append(f"""
**章纲要求（必须严格遵循）：**
{chapter_outline}
""")

    if user_instruction:
        sections.append(f"""
**用户特别指令：**
{user_instruction}
""")

    if review_feedback:
        sections.append(f"""
**上一章审查反馈（必须改进）：**
{review_feedback}
""")

    word_range = "3000-5000"
    if word_budget > 0:
        word_range = f"{max(1000, word_budget - 500)}-{word_budget + 500}"

    prompt = f"""你是一位专业的小说作家。你现在正在创作**第 {chapter_number} 章**。

请严格根据以下写作简报和章纲要求，生成这一章的完整小说内容。

{''.join(sections)}

**创作要求：**
1. 严格遵循上述写作简报和章纲中的所有约束{'以及用户特别指令' if user_instruction else ''}{'，特别关注审查反馈中的问题并加以改进' if review_feedback else ''}
2. 字数严格控制在 {word_range} 字以内
3. 保持人物性格和世界观设定的一致性
4. 本章内容必须推进主线剧情，章末留下悬念或钩子
5. 只返回章节正文，不要有任何额外说明

**开始创作第 {chapter_number} 章：**
"""

    return prompt


async def _stream_generate(
    llm_client: LLMClient,
    prompt: str,
    req: Request
) -> AsyncGenerator[str, None]:
    """流式生成内容"""
    try:
        # 使用 LLM 流式调用
        async for chunk in llm_client.chat_stream(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.8,
            max_tokens=5000
        ):
            # 每次生成前检查客户端连接
            if await req.is_disconnected():
                logger.info("客户端已断开，停止 LLM 生成")
                raise ConnectionAbortedError("客户端断开，已取消保存未完成的正文")
            yield chunk

    except Exception as e:
        logger.error(f"流式生成失败: {e}")
        # ✅ 不要直接 yield 字符串，这会破坏前端的 JSON 解析
        # 异常应该在外层的 generate() 函数中统一处理
        raise


async def _run_post_processing(
    req: Request,
    project_id: str,
    chapter_number: int,
    chapter_id: str,
    chapter_content: str,
    genre: str = "玄幻",
    review_context: Optional[dict] = None,
    components: Optional[set[str]] = None,
) -> dict:
    """
    执行完整后处理管道（DataAgent + RelationshipAgent + QualityAgent + GenreAgent + Linter）
    优先使用 DAG 编排，不可用时 fallback 到并行直接调用
    """
    result = {
        "chapter_id": chapter_id,
        "chapter_number": chapter_number,
        "word_count": len(chapter_content),
        "data_agent": None,
        "relationship": None,
        "review": None,
        "lint_issues": 0,
        "status": "success",
        "failed_components": [],
        "failures": [],
    }

    app_state = req.app.state
    data_agent = getattr(app_state, "data_agent", None)
    relationship_agent = getattr(app_state, "relationship_agent", None)
    quality_agent = getattr(app_state, "quality_agent", None)
    genre_agent = getattr(app_state, "genre_agent", None)
    chapter_linter = getattr(app_state, "chapter_linter", None)
    entity_manager = getattr(app_state, "entity_manager", None)
    state_manager = getattr(app_state, "state_manager", None)
    if components is not None:
        data_agent = data_agent if "data_agent" in components else None
        relationship_agent = relationship_agent if "relationship_agent" in components else None
        quality_agent = quality_agent if "quality_agent" in components else None
        genre_agent = genre_agent if "genre_agent" in components else None
        chapter_linter = chapter_linter if "chapter_linter" in components else None
        result["requested_components"] = sorted(components)

    parallel_tasks = []

    def record_failure(component: str, error: Exception) -> None:
        logger.error(f"{component} 后处理失败: {error}")
        # 真实错误原文必须回传：只给错误类型和固定文案，用户无法判断是自己配错了什么、
        # 还是模型/索引抽风，也无从决定要不要重试。
        detail = str(error).strip() or type(error).__name__
        result["failures"].append({
            "component": component,
            "error_type": type(error).__name__,
            "message": detail[:300],
            "hint": (
                "关系分析含增量写入，暂不支持直接重试"
                if component == "relationship_agent"
                else f'可通过 POST /chapters/{chapter_number}/post-process 指定 components=["{component}"] 重试'
            ),
        })

    # DataAgent 处理
    if data_agent:
        async def run_data():
            try:
                return await data_agent.process_chapter(
                    project_id=project_id,
                    chapter_number=chapter_number,
                    chapter_content=chapter_content,
                    genre=genre,
                )
            except Exception as e:
                record_failure("data_agent", e)
                return None
        parallel_tasks.append(("data", run_data()))

    # RelationshipAgent 分析
    if relationship_agent:
        async def run_relationship():
            try:
                return await relationship_agent.process_chapter(
                    project_id=project_id,
                    chapter_id=chapter_id,
                    chapter_number=chapter_number,
                    chapter_content=chapter_content,
                )
            except Exception as e:
                record_failure("relationship_agent", e)
                return None
        parallel_tasks.append(("relationship", run_relationship()))

    # QualityAgent 审查
    if quality_agent:
        async def run_quality():
            try:
                import asyncio
                ctx = dict(review_context or {})
                if review_context is None:
                    db = getattr(app_state, "db", None)
                    ctx["known_settings"] = load_project_constraints(db, project_id)
                    ctx["genre"] = genre
                    if db:
                        from app.db.models import Chapter
                        with db.get_session() as session:
                            chapter = session.query(Chapter).filter_by(project_id=project_id, chapter_number=chapter_number).first()
                            outline = read_chapter_outline(chapter.chapter_outline) if chapter else None
                            if outline:
                                ctx["chapter_outline"] = format_chapter_outline(outline)
                if entity_manager and state_manager:
                    try:
                        characters = await entity_manager.list_entities(project_id, "character")
                        ctx["character_profiles"] = "\n".join([
                            f"- {c['name']}: {c.get('description', '无描述')}"
                            for c in (characters or [])[:10]
                        ])
                    except Exception:
                        pass
                return await quality_agent.analyze(
                    chapter_content=chapter_content,
                    chapter_number=chapter_number,
                    context=ctx,
                )
            except Exception as e:
                record_failure("quality_agent", e)
                return None
        parallel_tasks.append(("quality", run_quality()))

    # GenreAgent 审查
    if genre_agent:
        async def run_genre():
            try:
                return await genre_agent.analyze(
                    chapter_content=chapter_content,
                    genre=genre,
                    chapter_number=chapter_number,
                )
            except Exception as e:
                record_failure("genre_agent", e)
                return None
        parallel_tasks.append(("genre", run_genre()))

    # 并行执行
    if parallel_tasks:
        names, coros = zip(*parallel_tasks)
        results_list = await asyncio.gather(*coros)
        for name, res in zip(names, results_list):
            if isinstance(res, dict) and res.get("error"):
                component = {"data": "data_agent", "relationship": "relationship_agent", "quality": "quality_agent", "genre": "genre_agent"}[name]
                record_failure(component, ValueError(str(res["error"])))
                res = None
            if name == "data":
                result["data_agent"] = res
            elif name == "relationship":
                result["relationship"] = res
            elif name == "quality":
                result["quality"] = res
            elif name == "genre":
                result["genre"] = res

    # ChapterLinter 检查
    if chapter_linter:
        try:
            known_characters = []
            if entity_manager:
                try:
                    known_characters = await entity_manager.list_entities(project_id, "character")
                except Exception:
                    pass
            lint_issues = chapter_linter.lint(
                chapter_content=chapter_content,
                chapter_number=chapter_number,
                title="",
                known_characters=known_characters or [],
            )
            result["lint_issues"] = len(lint_issues)
            result["lint_details"] = [
                {"rule": i.rule, "severity": i.severity, "message": i.message}
                for i in lint_issues
            ]
        except Exception as e:
            record_failure("chapter_linter", e)

    # 合并审查结果
    quality_res = result.get("quality")
    genre_res = result.get("genre")
    if quality_res or genre_res:
        result["review"] = _merge_review(quality_res, genre_res)

    result["failed_components"] = [item["component"] for item in result["failures"]]
    if result["failures"]:
        result["status"] = "partial_failed"
        logger.warning(f"后处理管道部分失败: 第{chapter_number}章, components={result['failed_components']}")
    else:
        logger.info(f"后处理管道完成: 第{chapter_number}章")
    return result


def _merge_review(quality_result, genre_result) -> Optional[dict]:
    """合并 QualityAgent + GenreAgent 审查结果"""
    if not quality_result and not genre_result:
        return None
    quality_result = quality_result or {}
    genre_result = genre_result or {}

    total_score = quality_result.get("total_score", 0)
    dimension_scores = quality_result.get("dimension_scores", {})

    if genre_result.get("genre_score"):
        dimension_scores["genre"] = {
            "overall_score": genre_result.get("genre_score", 0),
            "pass": genre_result.get("pass", True),
            "issues": genre_result.get("issues", []),
        }
        genre_score = genre_result.get("genre_score", 0)
        if total_score > 0:
            total_score = round(total_score * 0.9 + genre_score * 0.1, 1)

    key_issues = list(quality_result.get("key_issues", []))
    suggestions = list(quality_result.get("suggestions", []))
    if genre_result:
        for issue in genre_result.get("issues", []):
            if isinstance(issue, dict):
                key_issues.append(issue.get("description", str(issue)))
                if issue.get("suggestion"):
                    suggestions.append(issue["suggestion"])

    def _assess(score):
        if score >= 90: return "优秀"
        if score >= 80: return "良好"
        if score >= 70: return "及格"
        if score >= 60: return "需改进"
        return "不及格"

    return {
        "total_score": total_score,
        "dimension_scores": dimension_scores,
        "overall_assessment": _assess(total_score),
        "key_issues": key_issues[:5],
        "suggestions": suggestions[:5],
    }
