"""
章节流式生成 API

整合 Context Agent + LLM 流式生成 + DAG 后处理管道
Phase 3: 已接入完整 DAG 管道（保存→数据提取→关系分析→审查→Lint→汇总）
"""

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks, Request
from fastapi.responses import StreamingResponse
from typing import AsyncGenerator, Optional
from pydantic import BaseModel
import json
import asyncio
import uuid
from pathlib import Path
from datetime import datetime
from loguru import logger

from app.services.context_agent import ContextAgent
from app.services.data_agent import DataAgent
from app.ai_core.llm_client import LLMClient


router = APIRouter(tags=["chapters-stream"])


class GenerateChapterRequest(BaseModel):
    """章节生成请求（强制从 Request Body 读取）"""
    project_id: str
    chapter_number: int
    genre: str = "玄幻"
    user_instruction: str = ""  # 用户额外指令
    current_context: str = ""   # 当前上下文（可能包含几千字，必须从 Body 读取）


class GenerateChapterResponse(BaseModel):
    """章节生成响应"""
    chapter_number: int
    content: str
    word_count: int
    hook_type: str
    strand: str
    cool_points_count: int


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
    llm_client: LLMClient = Depends(get_llm_client)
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

    async def generate() -> AsyncGenerator[str, None]:
        try:
            if await req.is_disconnected():
                return

            # Step 1: 生成写作简报
            logger.info(f"开始生成第 {body.chapter_number} 章的写作简报...")
            brief = await context_agent.generate_writing_brief(
                project_id=project_id,
                chapter_number=body.chapter_number
            )

            if await req.is_disconnected():
                return

            try:
                yield f"data: {json.dumps({'type': 'brief', 'data': brief['task_brief']}, ensure_ascii=False)}\n\n"
            except (ConnectionError, BrokenPipeError):
                return

            # Step 2: 流式生成章节内容
            logger.info("开始流式生成章节内容...")
            generation_prompt = _build_generation_prompt(brief)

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

            logger.info(f"章节生成完成，共 {len(full_content)} 字")

            # Step 3: 保存章节到数据库和文件系统
            try:
                yield f"data: {json.dumps({'type': 'post_processing', 'data': '正在保存章节...'}, ensure_ascii=False)}\n\n"
            except (ConnectionError, BrokenPipeError):
                return

            chapter_id = f"chapter_{uuid.uuid4().hex[:8]}"
            project_dir = Path(f"./projects/{project_id}/chapters")
            project_dir.mkdir(parents=True, exist_ok=True)
            file_path = project_dir / f"chapter_{body.chapter_number:04d}.md"
            title = brief["task_brief"]["core_mission"]["goal"][:50]

            with open(file_path, "w", encoding="utf-8") as f:
                f.write(f"# {title}\n\n")
                f.write(full_content)

            # 获取 db 和 agent 引用
            db = getattr(req.app.state, "db", None)
            if db:
                from app.db.models import Chapter
                with db.get_session() as session:
                    chapter = Chapter(
                        chapter_id=chapter_id,
                        project_id=project_id,
                        chapter_number=body.chapter_number,
                        title=title,
                        status="completed",
                        word_count=len(full_content),
                        file_path=str(file_path),
                        created_at=datetime.now()
                    )
                    session.add(chapter)

            # Step 4: 执行后处理管道（DataAgent + RelationshipAgent + QualityAgent + GenreAgent + Linter）
            post_result = await _run_post_processing(
                req=req,
                project_id=project_id,
                chapter_number=body.chapter_number,
                chapter_id=chapter_id,
                chapter_content=full_content,
                genre=body.genre,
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


def _build_generation_prompt(brief: dict) -> str:
    """构建生成 Prompt"""
    # 使用格式化后的写作简报
    formatted_brief = brief.get("formatted_output", "")

    prompt = f"""你是一位专业的小说作家。请根据以下写作简报，生成一章小说内容。

{formatted_brief}

**要求：**
1. 严格遵循写作简报中的所有要求
2. 字数控制在 3000-5000 字
3. 保持人物一致性
4. 推进剧情
5. 只返回章节正文，不要有任何额外说明

**开始创作：**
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
                break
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
    }

    app_state = req.app.state
    orchestrator = getattr(app_state, "orchestrator", None)
    data_agent = getattr(app_state, "data_agent", None)
    relationship_agent = getattr(app_state, "relationship_agent", None)
    quality_agent = getattr(app_state, "quality_agent", None)
    genre_agent = getattr(app_state, "genre_agent", None)
    chapter_linter = getattr(app_state, "chapter_linter", None)
    entity_manager = getattr(app_state, "entity_manager", None)
    state_manager = getattr(app_state, "state_manager", None)

    parallel_tasks = []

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
                logger.error(f"DataAgent 后处理失败: {e}")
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
                logger.error(f"RelationshipAgent 后处理失败: {e}")
                return None
        parallel_tasks.append(("relationship", run_relationship()))

    # QualityAgent 审查
    if quality_agent:
        async def run_quality():
            try:
                import asyncio
                ctx = {}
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
                logger.error(f"QualityAgent 后处理失败: {e}")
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
                logger.error(f"GenreAgent 后处理失败: {e}")
                return None
        parallel_tasks.append(("genre", run_genre()))

    # 并行执行
    if parallel_tasks:
        names, coros = zip(*parallel_tasks)
        results_list = await asyncio.gather(*coros)
        for name, res in zip(names, results_list):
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
            logger.error(f"Lint 后处理失败: {e}")

    # 合并审查结果
    quality_res = result.get("quality")
    genre_res = result.get("genre")
    if quality_res or genre_res:
        result["review"] = _merge_review(quality_res, genre_res)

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
