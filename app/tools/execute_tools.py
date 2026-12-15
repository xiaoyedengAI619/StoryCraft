"""
执行工具（11 个，Level 2 — confirm）

包装所有管线 Agent 为 @tool：
- assemble_writing_context → ContextAgent.generate_writing_brief
- generate_chapter_content → LLM 章节生成
- save_chapter → ChapterGenerator
- extract_entities → DataAgent.process_chapter
- analyze_relationships → RelationshipAgent.process_chapter
- review_chapter_quality → QualityAgent.analyze
- review_genre_compliance → GenreAgent.analyze
- generate_overall_outline → OutlineGenerator
- generate_volume_structure → VolumeManager
- generate_chapter_outline → 动态章纲生成
- create_project → ProjectManager
"""

from typing import Any
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from loguru import logger

from app.core.read_budget import SHRINK_GUARD_RATIO
from app.core.text_diff import diff_report, diff_summary as describe_diff


def _outermost_object(text: str) -> str | None:
    """取文本里**括号配对**的最外层 JSON 对象。

    为什么不能用非贪婪正则：`re.search(r'\\{[\\s\\S]*?\\}')` 遇到
    `{"sections": {"a": {...}}}` 会在第一个 `}` 就停，拿到的片段不是合法 JSON，
    总纲这种带嵌套的真实结构必然解析失败（测试只喂扁平对象所以没暴露）。
    这里按大括号深度扫描，并跳过字符串内部的括号。
    """
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None
from .registry import register_tool, TOOL_DEPENDENCIES
from .results import tool_receipt
from .query_tools import _svc
from .results import tool_receipt


def _services() -> dict[str, Any]:
    return _svc()


# ══════════════════════════════════════════════
# Level 2: 执行工具（11 个）
# ══════════════════════════════════════════════


class CreateProjectArgs(BaseModel):
    title: str = Field(description="项目标题")
    genre: str = Field(default="玄幻", description="题材类型")
    description: str = Field(default="", description="项目描述")
    chapter_count: int = Field(default=100, description="目标章节数")


@tool(args_schema=CreateProjectArgs)
async def create_project(
    title: str,
    genre: str = "玄幻",
    description: str = "",
    chapter_count: int = 100,
) -> str:
    """创建新项目，填写基本信息和配置。

    使用场景：
    - 用户说"创建一部玄幻小说"
    - 开始一个新写作项目

    参数:
        title: 小说标题
        genre: 题材类型（默认玄幻）
        description: 项目描述
        chapter_count: 目标章节数
    """
    services = _services()
    pm = services.get("project_manager")

    if not pm:
        return "错误：project_manager 未注入"

    try:
        from app.pydantic_models.project import ProjectCreateRequest, ProjectConfig

        config = ProjectConfig(
            genre=genre,
            plot_tags=[],
            emotion_tags=[],
            time_setting="古代",
            max_tokens=4000,
            temperature=0.8,
        )
        request = ProjectCreateRequest(
            title=title,
            description=description or f"一部{genre}题材小说",
            config=config,
        )
        # create_project 需要 user_id，设为 "default"
        project = await pm.create_project("default", request)
        return f"项目已创建：{project.project_id}\n标题：{title}\n题材：{genre}"

    except Exception as e:
        logger.error(f"创建项目失败: {e}")
        return tool_receipt("error", f"创建失败: {e}")


@tool
async def assemble_writing_context(
    project_id: str,
    chapter_number: int,
) -> str:
    """收集上下文，生成创作任务书（9 节）。

    必须在 generate_chapter_content 之前调用。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
    """
    services = _services()
    context_agent = services.get("context_agent")

    if not context_agent:
        return "错误：context_agent 未注入"

    try:
        brief = await context_agent.generate_writing_brief(project_id, chapter_number)
        task_brief = brief.get("task_brief", {})
        return (
            f"创作任务书（第 {chapter_number} 章）：\n"
            f"核心任务：{task_brief.get('core_mission', 'N/A')}\n"
            f"出场角色：{task_brief.get('characters', 'N/A')}\n"
            f"场景约束：{task_brief.get('scene_constraints', 'N/A')}\n"
            f"字数预算：{task_brief.get('word_budget', 'N/A')}"
        )
    except Exception as e:
        logger.error(f"生成写作上下文失败: {e}")
        return tool_receipt("error", f"生成失败: {e}")


class GenerateChapterArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    chapter_number: int = Field(description="章节编号")
    instruction: str = Field(default="", description="用户特殊指示")
    genre: str = Field(default="玄幻", description="题材类型")


@tool(args_schema=GenerateChapterArgs)
async def generate_chapter_content(
    project_id: str,
    chapter_number: int,
    instruction: str = "",
    genre: str = "玄幻",
) -> str:
    """调用 LLM 生成章节正文。

    **必须先完成前置步骤：**
    1. 确认章纲存在（无章纲则先生成章纲）
    2. 查询前文章节、角色、世界观设定（用 query_* / get_* 工具）
    3. 再调用本工具

    本工具内部会自动读取章纲、审查反馈、用户指令并注入 prompt。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        instruction: 用户特殊指示（包含用户对本章的具体要求）
        genre: 题材类型
    """
    services = _services()
    chapter_gen = services.get("chapter_generator")
    db = services.get("db")

    if not chapter_gen:
        return "错误：chapter_generator 未注入"

    try:
        # 大纲即法律：在做任何 LLM 调用（写作简报 / 正文）之前先确认本章章纲存在。
        # SSE 生成路径一直是这么拦的（chapter_stream_routes 里 raise），
        # 但对话路径以前只把章纲"有则塞进 prompt"，于是没章纲也能直接生成并落库。
        if not db:
            return "错误：数据库服务未注入，无法校验本章章纲"

        from app.db.models import Chapter as _OutlineChapter
        from app.services.writing_context import read_chapter_outline, format_chapter_outline
        from app.services.chapter_store import ChapterStore
        from app.core.read_budget import chapter_revision

        with db.get_session() as _s:
            _row = _s.query(_OutlineChapter).filter_by(
                project_id=project_id, chapter_number=chapter_number
            ).first()
            _raw_outline = getattr(_row, "chapter_outline", None) if _row else None
            # 章节身份在**会话内**取出来（出了会话 ORM 属性全部过期，读它会抛 DetachedInstanceError）；
            # 生成正文要几分钟，落库时要拿它复核"这个章号现在还是那一章吗"
            _outline_chapter_id = getattr(_row, "chapter_id", None) if _row is not None else None
            # 身份、章纲与正文基准来自同一次读取；简报和正文生成之前就固定，
            # 生成结束后重新读取基准会把期间的修改误认为本次获准覆盖的版本。
            _base_revision = chapter_revision(ChapterStore.current_content(_row)) if _row is not None else None
        if not _raw_outline:
            return (
                f"无法生成第 {chapter_number} 章：该章还没有章纲（大纲即法律）。\n"
                f"请先执行 generate_chapter_outline 生成并保存第 {chapter_number} 章章纲，"
                f"用户确认后再回来生成正文。"
            )
        parsed_outline = read_chapter_outline(_raw_outline)
        if not parsed_outline:
            return (
                f"无法生成第 {chapter_number} 章：现有章纲无效、字段不完整或仍含占位内容。\n"
                f"请先重新执行 generate_chapter_outline，再由用户确认后生成正文。"
            )

        # 读取章纲和审查反馈，通过增强 prompt 生成
        from app.api.chapter_stream_routes import _build_generation_prompt

        brief = await chapter_gen.context_agent.generate_writing_brief(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_outline=parsed_outline,
        ) if chapter_gen.context_agent else {}

        # 收集增强上下文
        chapter_outline = format_chapter_outline(parsed_outline)
        review_feedback = ""
        word_budget = 0

        if db:
            from app.db.models import Chapter as ChModel, ReviewMetric
            from sqlalchemy import and_
            with db.get_session() as s:
                ch = s.query(ChModel).filter_by(
                    project_id=project_id, chapter_number=chapter_number
                ).first()
                if chapter_number > 1:
                    prev = s.query(ReviewMetric).join(
                        ChModel, ReviewMetric.chapter_id == ChModel.chapter_id
                    ).filter(and_(
                        ChModel.project_id == project_id,
                        ChModel.chapter_number == chapter_number - 1,
                    )).first()
                    if prev:
                        scores = [v for v in [
                            prev.consistency_score, prev.ooc_score, prev.pacing_score
                        ] if v is not None]
                        avg = sum(scores) / len(scores) if scores else 100
                        if avg < 60:
                            issues = prev.issues or []
                            if isinstance(issues, str):
                                issues = [issues]
                            # 展平 issues
                            flat_issues = []
                            for item in (issues or [])[:3]:
                                if isinstance(item, str):
                                    flat_issues.append(item)
                                elif isinstance(item, dict):
                                    flat_issues.append(item.get('description', item.get('summary', str(item))))
                                else:
                                    flat_issues.append(str(item))
                            review_feedback = f"上一章评分 {avg:.0f}/100。问题：{'；'.join(flat_issues) or '质量不达标'}"
                s.expunge_all()

        # 字数预算
        wc = services.get("word_count_controller")
        if wc:
            try:
                outline_info = brief.get("task_brief", {}).get("core_mission", {}) if brief else {}
                result = await wc.estimate_word_count(outline_info, chapter_number)
                word_budget = result.get("estimated", 0) if isinstance(result, dict) else 0
            except Exception:
                pass

        # 用增强 prompt 生成
        # _build_generation_prompt 的签名是 (chapter_number, brief, chapter_outline=...),
        # 首参 chapter_number 无默认值 —— 之前漏传会导致 TypeError，被下面的
        # except 吞成 "生成失败: ..."，使整条 AI 对话生成章节的链路静默失效。
        prompt = _build_generation_prompt(
            chapter_number,
            brief or {"formatted_output": f"第{chapter_number}章创作任务书"},
            chapter_outline=chapter_outline,
            user_instruction=instruction,
            word_budget=word_budget,
            review_feedback=review_feedback,
        )

        llm = services.get("llm_client") or services.get("llm_adapter")
        if llm and hasattr(llm, 'lc_model'):
            response = await llm.lc_model.ainvoke(prompt)
            content = response.content
        elif llm and hasattr(llm, 'generate'):
            content = await llm.generate(prompt)
        else:
            return "错误：无可用 LLM 客户端"

        # 统一的保存入口
        await chapter_gen.upsert_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            title=brief.get("task_brief", {}).get("core_mission", {}).get("goal", f"第{chapter_number}章")[:50] if brief else f"第{chapter_number}章",
            content=content,
            expected_revision=_base_revision,
            expected_chapter_id=_outline_chapter_id,
            expect_new=_outline_chapter_id is None,
        )

        return (
            f"第{chapter_number}章生成完成（{len(content)} 字）。\n"
            f"⚠️ 尚未做实体抽取与一致性校验（新实体必须注册）：请紧接着调用 "
            f"extract_entities（project_id={project_id}, chapter_number={chapter_number}），"
            f"否则本章出现的新角色/地点不会进实体图谱，后续检索与审查都会失真。"
        )
    except Exception as e:
        logger.error(f"生成章节失败: {e}")
        return tool_receipt("error", f"生成失败: {e}")


class SaveChapterArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    chapter_number: int = Field(description="章节编号")
    title: str = Field(default="", description="章节标题")
    content: str = Field(description="章节正文内容")
    expected_revision: str | None = Field(
        default=None,
        description="这一章**已有正文**时必须提供：get_chapter_detail 返回的版本指纹（先读后写）",
    )


@tool(args_schema=SaveChapterArgs)
async def save_chapter(
    project_id: str,
    chapter_number: int,
    title: str = "",
    content: str = "",
    expected_revision: str | None = None,
) -> str:
    """保存章节到数据库和文件系统。

    目标章节**已经有正文**时，必须先读取（get_chapter_detail）并把返回的版本指纹
    原样带进 expected_revision：整章重写会覆盖用户/编辑器刚写的内容，没有基准就不许写
    （与 update_chapter_content / apply_chapter_patch 同一套"先读后写"协议）。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        title: 章节标题
        content: 章节正文内容
        expected_revision: 已有正文时的版本指纹（必填）
    """
    if not content:
        return "错误：章节内容为空"

    services = _services()
    chapter_gen = services.get("chapter_generator")

    try:
        if chapter_gen:
            from app.core.read_budget import chapter_revision

            # 已有正文 → 必须带基准，且基准要对得上（Codex 2026-09 遗留项：
            # AI 整章重写通道没有 base，能覆盖编辑器/AI 刚保存的新稿）
            existing = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
            if existing and ((existing.get("content") or "").strip() or (existing.get("word_count") or 0) > 0):
                current = chapter_revision(existing.get("content") or "")
                if not expected_revision:
                    return tool_receipt(
                        "error",
                        f"已拒绝保存：第 {chapter_number} 章已有正文（{existing.get('word_count')} 字）。"
                        f"整章重写必须先读取（get_chapter_detail）并带上 expected_revision="
                        f"{current}，未经确认不得覆盖。",
                        data={"expected_revision": current, "chapter_number": chapter_number},
                    )
                if expected_revision != current:
                    return tool_receipt(
                        "error",
                        f"已拒绝保存：第 {chapter_number} 章在你读取之后又被改过"
                        f"（当前指纹 {current}，你基于 {expected_revision}）。"
                        f"请重新读取正文、确认要保留哪一版，再保存。",
                        data={"expected_revision": current, "chapter_number": chapter_number},
                    )
            # 上面的检查只覆盖"调用前"；真正落库时再校验一次（`upsert_chapter` 在同一事务里比对），
            # 否则这两步之间（LLM 生成正文可能要几分钟）别人写进来的新稿会被整章盖掉。
            base = chapter_revision(existing.get("content") or "") if existing else None
            chapter_id = await chapter_gen.upsert_chapter(
                project_id=project_id,
                chapter_number=chapter_number,
                title=title or f"第{chapter_number}章",
                content=content,
                expected_revision=base,
                # 身份也要带上：只比指纹挡不住"删掉这一章 + 同章号、同内容重建"
                expected_chapter_id=existing.get("chapter_id") if existing else None,
                expect_new=existing is None,
            )
            saved_receipt = f"第 {chapter_number} 章已保存（chapter_id: {chapter_id}）"
        else:
            # 兜底路径也必须走统一的正文写入层：
            # 旧实现写的是 `data/projects/...`（谁都不会读的目录），而且用的是
            # `write_text` 截断写；结果"保存成功"的回执背后，正文既没落库也没在项目目录里。
            # 现在宁可明确失败，也不写到无人读取的路径上。
            return tool_receipt(
                "error",
                "章节生成器未注入，拒绝写入正文"
                "（旧兜底路径 data/projects/... 没有任何读取入口，写进去等于丢稿）",
            )
        return (
            f"{saved_receipt}\n"
            f"⚠️ 尚未做实体抽取与一致性校验（新实体必须注册）：请紧接着调用 "
            f"extract_entities（project_id={project_id}, chapter_number={chapter_number}）。"
        )
    except Exception as e:
        logger.error(f"保存章节失败: {e}")
        return tool_receipt("error", f"保存失败: {e}")


@tool
async def extract_entities(
    project_id: str,
    chapter_number: int,
    chapter_content: str = "",
) -> str:
    """从章节中提取实体、关系变更、伏笔、状态变化（新实体必须注册）。

    必须在 save_chapter / generate_chapter_content 之后调用。
    正文不传则由本工具自己按 chapter_number 从库里读——
    以前强制要求把整章正文当参数传，而正文是上游工具内部生成的，
    planner 根本拿不到，实际调用时只能传空字符串，于是这一步形同虚设。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        chapter_content: 章节正文（可选，留空则从数据库读取）
    """
    services = _services()
    data_agent = services.get("data_agent")

    if not data_agent:
        return "错误：data_agent 未注入"

    content = (chapter_content or "").strip()

    if not content:
        chapter_gen = services.get("chapter_generator")
        if chapter_gen:
            try:
                chapter = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
                content = str((chapter or {}).get("content") or "").strip()
            except Exception as e:
                logger.warning(f"[extract_entities] 读取第 {chapter_number} 章正文失败: {e}")
        if not content:
            return (
                f"错误：第 {chapter_number} 章没有可分析的正文（库里为空且未传 chapter_content）。"
                f"请先 save_chapter 或传入 chapter_content。"
            )

    try:
        result = await data_agent.process_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_content=content,
        )
        if result.get("status") == "cached":
            return f"实体提取跳过：第 {chapter_number} 章内容未变化（{result.get('reason', '')}）"
        warnings = result.get("warnings") or []
        receipt = (
            f"实体提取完成（第 {chapter_number} 章，分析 {len(content)} 字）：\n"
            f"  新实体: {result.get('entities', 0)} 个\n"
            f"  伏笔种植: {result.get('foreshadowing_planted', 0)}\n"
            f"  伏笔回收: {result.get('foreshadowing_resolved', 0)}\n"
            f"  Strand: {result.get('strand', 'N/A')}\n"
            f"  钩子: {(result.get('hook') or {}).get('type', 'N/A') if isinstance(result.get('hook'), dict) else result.get('hook', 'N/A')}"
        )
        if warnings:
            receipt += f"\n  ⚠️ 提示: {'；'.join(str(w) for w in warnings[:3])}"
        return receipt
    except Exception as e:
        logger.error(f"提取实体失败: {e}")
        return tool_receipt("error", f"提取失败: {e}")


@tool
async def analyze_relationships(
    project_id: str,
    chapter_number: int,
    chapter_content: str,
) -> str:
    """分析角色互动，更新关系图。

    必须在 extract_entities 之后调用。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        chapter_content: 章节正文内容
    """
    services = _services()
    relationship_agent = services.get("relationship_agent")

    if not relationship_agent:
        return "错误：relationship_agent 未注入"

    try:
        # 目标章节 ID 必须查库拿真的：拼一个 `{project_id}_ch{n}` 写进关系事件，
        # 等于写了一条永远关联不到章节的记录（Codex 2026-09 P2 #16）。
        from app.services.chapter_generator import resolve_chapter_id

        db_manager = services.get("db_manager") or services.get("db")
        chapter_id = resolve_chapter_id(db_manager, project_id, chapter_number)
        if not chapter_id:
            return tool_receipt(
                "error",
                f"找不到第 {chapter_number} 章的记录，无法分析关系（请先保存这一章再分析）",
            )

        result = await relationship_agent.process_chapter(
            project_id=project_id,
            chapter_id=chapter_id,
            chapter_number=chapter_number,
            chapter_content=chapter_content,
        )
        interactions = result.get("interactions", [])
        updated = result.get("updated", 0)
        return f"关系分析完成：更新 {updated} 条关系，发现 {len(interactions)} 次互动"
    except Exception as e:
        logger.error(f"分析关系失败: {e}")
        return tool_receipt("error", f"分析失败: {e}")


@tool
async def review_chapter_quality(
    project_id: str,
    chapter_number: int,
    chapter_content: str,
) -> str:
    """对章节进行六维质量审查：爽点、一致性、节奏、OOC、连续性、追读力。

    评分 <60 时建议重写。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        chapter_content: 章节正文内容
    """
    services = _services()
    quality_agent = services.get("quality_agent")

    if not quality_agent:
        return "错误：quality_agent 未注入"

    try:
        result = await quality_agent.analyze(
            chapter_content=chapter_content,
            chapter_number=chapter_number,
        )
        scores = result.get("dimension_scores", {})
        if result.get("error"):
            return f"审查失败: {result['error']}"

        def num(value) -> float:
            """分数可能是标量，也可能是 {"overall_score": N}，统一成数值再格式化。"""
            if isinstance(value, dict):
                value = value.get("overall_score", 0)
            try:
                return float(value)
            except (TypeError, ValueError):
                return 0.0

        def score(name: str) -> float:
            return num(scores.get(name, 0))

        text = (
            f"质量审查结果（第 {chapter_number} 章）：\n"
            f"  总分: {num(result.get('total_score', 0)):.0f}/100\n"
            f"  爽点: {score('high_point'):.0f} | 一致性: {score('consistency'):.0f}\n"
            f"  节奏: {score('pacing'):.0f} | OOC: {score('ooc'):.0f}\n"
            f"  连续性: {score('continuity'):.0f} | 追读力: {score('reader_pull'):.0f}\n"
            f"  问题: {result.get('key_issues', [])}\n"
            f"  建议: {result.get('suggestions', [])}"
        )
        # 结构化结果随回执一起返回：自动重写闸门（conflict_resolver.review_gate）
        # 需要数值，不能让它从展示文字里正则抠（换措辞就抠不到，静默变成"不重写"）。
        from app.agents.quality import SCORE_DIMENSIONS

        return tool_receipt("success", text, data={
            "total_score": num(result.get("total_score", 0)),
            "dimension_scores": {name: score(name) for name in SCORE_DIMENSIONS},
            "key_issues": [str(i) for i in (result.get("key_issues") or [])][:10],
        })
    except Exception as e:
        logger.error(f"质量审查失败: {e}")
        return tool_receipt("error", f"审查失败: {e}")


@tool
async def review_genre_compliance(
    project_id: str,
    chapter_number: int,
    chapter_content: str,
    genre: str = "",
) -> str:
    """题材专项审查：检查章节是否符合题材惯例。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        chapter_content: 章节正文内容
        genre: 题材类型
    """
    services = _services()
    genre_agent = services.get("genre_agent")

    if not genre_agent:
        return "错误：genre_agent 未注入"

    try:
        result = await genre_agent.analyze(
            chapter_content=chapter_content,
            genre=genre,
            chapter_number=chapter_number,
        )
        if result is None:
            return f"题材审查跳过（未指定题材或无模板）"
        from app.core.conflict_resolver import coerce_score

        text = (
            f"题材审查（{genre}）：\n"
            f"  评分: {coerce_score(result.get('genre_score', 0)):.0f}/100\n"
            f"  通过: {result.get('pass', False)}\n"
            f"  摘要: {result.get('summary', 'N/A')}"
        )
        # data 供冲突裁决使用（P1 评分矛盾 / P2 节奏vs爽点 都要读数值）；
        # 不可序列化的值由 tool_receipt 统一兜底成字符串
        return tool_receipt("success", text, data={
            "genre_score": coerce_score(result.get("genre_score", 0)),
            "pass": bool(result.get("pass", False)),
            "metrics": dict(result.get("metrics") or {}),
            "issues": [str(i) for i in (result.get("issues") or [])][:10],
        })
    except Exception as e:
        logger.error(f"题材审查失败: {e}")
        return tool_receipt("error", f"审查失败: {e}")


@tool
async def generate_overall_outline(
    project_id: str,
) -> str:
    """生成总纲和世界观设定。

    必须在 create_project 之后，generate_volume_structure 之前调用。

    参数:
        project_id: 项目ID
    """
    services = _services()
    overall_gen = services.get("overall_outline_generator")
    pm = services.get("project_manager")

    if not pm:
        return "错误：project_manager 未注入"

    try:
        from app.pydantic_models.project import ProjectConfig
        project = await pm.get_project(project_id)
        if not project:
            return f"项目不存在: {project_id}"

        config = ProjectConfig(**project.config) if isinstance(project.config, dict) else project.config

        if overall_gen:
            result = await overall_gen.generate(
                project_id, config,
                project_title=project.title,
                project_desc=project.description or "",
            )
        else:
            return "错误：overall_outline_generator 未注入"

        return (
            f"总纲已生成：\n"
            f"  标题: {result.get('title', 'N/A')}\n"
            f"  主题: {result.get('theme', 'N/A')}\n"
            f"  核心冲突: {result.get('core_conflict', 'N/A')}\n"
            f"  大纲ID: {result.get('outline_id', 'N/A')}"
        )
    except Exception as e:
        logger.error(f"生成总纲失败: {e}")
        return tool_receipt("error", f"生成失败: {e}")


class GenerateVolumeArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    target_chapters: int = Field(default=100, description="目标章节数")


@tool(args_schema=GenerateVolumeArgs)
async def generate_volume_structure(
    project_id: str,
    target_chapters: int = 100,
) -> str:
    """设计分卷结构。

    必须在 generate_overall_outline 之后调用。

    参数:
        project_id: 项目ID
        target_chapters: 目标章节总数
    """
    services = _services()
    vol_gen = services.get("volume_structure_generator")
    volume_mgr = services.get("volume_manager")
    pm = services.get("project_manager")

    if not volume_mgr:
        return "错误：volume_manager 未注入"

    try:
        if vol_gen:
            overall = {"title": "未知", "theme": "", "story_arc": {}}

            result = await vol_gen.generate(project_id, overall, target_chapters)
            vols = result.get("volumes", [])
            vol_lines = []
            for v in vols:
                tn = v.get("title", "")
                s = v.get("chapter_start", 0)
                e = v.get("chapter_end", 0)
                vol_lines.append(f"  {tn}: 第{s}-{e}章")
            return f"分卷结构已生成（{len(vols)} 卷）：\n" + "\n".join(vol_lines)
        else:
            # 回退：纯算术分卷
            vol_size = min(15, max(8, target_chapters // 8))
            vol_count = max(1, target_chapters // vol_size)
            created = []
            for i in range(vol_count):
                start = i * vol_size + 1
                end = min((i + 1) * vol_size, target_chapters)
                await volume_mgr.create_volume(
                    project_id=project_id,
                    volume_number=i + 1,
                    title=f"第{i+1}卷",
                    chapter_start=start,
                    chapter_end=end,
                )
                created.append(f"  卷{i+1}: 第{start}-{end}章")
            return f"分卷结构已生成（{vol_count} 卷）：\n" + "\n".join(created)
    except Exception as e:
        logger.error(f"生成分卷失败: {e}")
        return tool_receipt("error", f"生成失败: {e}")


@tool
async def generate_chapter_outline(
    project_id: str,
    chapter_number: int,
) -> str:
    """写作前动态生成单章章纲，并自动保存到数据库。

    调用后会自动将章纲存入 chapters.chapter_outline 字段，
    后续 generate_chapter_content 会读取该章纲注入生成 prompt。

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
    """
    services = _services()
    outline_gen = services.get("chapter_outline_generator")
    db = services.get("db")

    try:
        if not outline_gen:
            return "错误：chapter_outline_generator 未注入"

        base = outline_gen.capture_base(project_id, chapter_number)
        result = await outline_gen.generate(
            project_id=project_id,
            chapter_number=chapter_number,
            volume_structure={"volumes": []},
        )

        # 自动保存章纲到数据库
        saved = False
        if db and outline_gen and hasattr(outline_gen, 'save_chapter_outline'):
            try:
                saved = await outline_gen.save_chapter_outline(project_id, chapter_number, result, base=base)
            except Exception:
                pass

        body = (
            f"章纲（第 {chapter_number} 章）{' ✅ 已保存' if saved else ' ⚠️ 未保存'}：\n"
            f"  目标: {result.get('goal', 'N/A')}\n"
            f"  冲突: {result.get('conflict', 'N/A')}\n"
            f"  场景: {result.get('key_scenes', [])}\n"
            f"  POV: {result.get('pov_character', 'N/A')}\n"
            f"  字数: {result.get('word_budget', 0)}\n"
            f"  节奏: {result.get('pacing_label', 'quest')}"
        )
        # 成功路径保持纯文本：这是模型接下来要读的章纲内容，不该被 JSON 转义包起来；
        # 失败路径仍用机器回执，执行器据此判失败（不依赖脆弱的字符串前缀）。
        if saved:
            return body
        return tool_receipt("error", body)
    except Exception as e:
        logger.error(f"获取章纲失败: {e}")
        return tool_receipt("error", f"获取失败: {e}")


class UpdateOutlineArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    user_request: str = Field(description="用户要求修改的内容，如'把主题改成成长与牺牲'")
    expected_revision: str = Field(
        default="",
        description="可选：读取大纲时返回的指纹。传入后若大纲已被改动则拒绝执行，避免覆盖别处的修改",
    )


def _outline_state(outline) -> dict:
    return {
        "title": outline.title or "",
        "theme": outline.theme or "",
        "core_conflict": outline.core_conflict or "",
        "sections": outline.sections or [],
        "content": outline.content or "",
    }


def _outline_revision(current: dict) -> str:
    """大纲内容指纹（前 12 位），用于 read-before-write 校验。"""
    import hashlib
    import json as _json

    payload = _json.dumps(
        {key: current.get(key) for key in sorted(current)},
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


@tool(args_schema=UpdateOutlineArgs)
async def update_outline(
    project_id: str,
    user_request: str,
    expected_revision: str = "",
) -> str:
    """修改已生成的总纲：主题、核心冲突、故事弧线、世界观设定（力量体系、阵营、地理等）。

    使用场景：
    - 用户说"把主题改成成长与牺牲"
    - 修改核心冲突
    - 修改世界观设定（力量体系、阵营、地理）
    - 调整故事弧线、人物设定

    参数:
        project_id: 项目ID
        user_request: 用户要求修改的内容，工具会用 LLM 读取当前大纲后智能修改
        expected_updated_at: 可选。读取大纲时返回的版本时间戳；传入后若大纲已被改动则拒绝，
            避免"基于旧内容生成的改写"覆盖掉别处的修改（read-before-write）
    """
    services = _services()
    db = services.get("db")

    if not db:
        return "错误：数据库未注入"

    try:
        from app.db.models import Outline as DBOutline
        with db.get_session() as session:
            outline = (
                session.query(DBOutline)
                .filter_by(project_id=project_id)
                .order_by(DBOutline.created_at.desc())
                .first()
            )
            if not outline:
                return f"项目 {project_id} 还没有总纲，请先生成"

            # read-before-write：整体重写大纲属于高危操作，必须确认改的是"你看到的那一版"
            # 读取当前大纲数据
            base_id = outline.outline_id
            current = _outline_state(outline)

            # read-before-write：整体重写大纲属高危操作，必须确认改的是"你看到的那一版"。
            # Outline 表没有 updated_at，用内容指纹更稳（改任何字段指纹都会变）。
            current_revision = _outline_revision(current)
            if expected_revision and expected_revision != current_revision:
                return (
                    f"错误：大纲已被改动（当前指纹 {current_revision}，"
                    f"你基于 {expected_revision}）。已取消本次改写，"
                    f"请先重新读取大纲再修改，避免覆盖别处的改动。"
                )

        # 使用 LLM 智能修改大纲 JSON
        from app.tools.query_tools import _svc as _get_services
        svc = _get_services()
        llm_client = svc.get("llm_client")
        if not llm_client:
            return "错误：LLM 客户端未注入"

        from app.llm.llm_client import LLMClient
        if not isinstance(llm_client, LLMClient):
            llm_client = llm_client  # 兼容不同注入方式

        import json as _json

        prompt = f"""你是一个小说创作助手。根据用户的要求修改以下大纲 JSON。

当前大纲：
{_json.dumps(current, ensure_ascii=False, indent=2)}

用户要求：{user_request}

请返回修改后的完整大纲 JSON，保持相同的格式结构。
只返回 JSON，不要其他说明文字。如果用户要求修改的字段不存在，在 sections 中合适的位置添加。
"""

        messages = [
            {"role": "system", "content": "你是一个专业的小说创作助手，擅长修改大纲。返回纯 JSON。保持与原结构一致。"},
            {"role": "user", "content": prompt},
        ]

        if hasattr(llm_client, 'lc_model'):
            # LangChain 方式
            response = await llm_client.lc_model.ainvoke(messages)
            result_text = response.content
        elif hasattr(llm_client, 'generate'):
            response = await llm_client.generate(prompt, system_prompt="你是一个专业的小说创作助手。返回纯 JSON。")
            result_text = response
        else:
            return "错误：不支持的 LLM 客户端类型"

        # 提取 JSON（兼容 markdown 代码块 ```json ... ```）
        import re as _re
        result_text = result_text.strip()
        # 先尝试取 ```json ... ``` 块内的内容
        code_block = _re.search(r'```(?:json)?\s*([\s\S]*?)```', result_text)
        if code_block:
            json_str = code_block.group(1).strip()
        else:
            json_str = result_text
        # 取**成对括号**的完整对象：原来的非贪婪 `\{[\s\S]*?\}` 遇到嵌套对象
        # （总纲的 sections/settings 就是嵌套的）会在第一个 `}` 处截断 → 解析必然失败。
        raw_json = _outermost_object(json_str)
        if raw_json is None:
            return f"LLM 返回格式错误，无法解析: {result_text[:200]}"

        # 修复 LLM 常见的 JSON 格式问题
        try:
            updated = _json.loads(raw_json)
        except _json.JSONDecodeError:
            # 尝试修复：去尾逗号、单引号、无引号 key
            fixed = _re.sub(r',\s*}', '}', raw_json)  # trailing comma before }
            fixed = _re.sub(r',\s*]', ']', fixed)     # trailing comma before ]
            # 单引号 → 双引号（简单版，不处理嵌套）
            fixed = _re.sub(r"(?<!\\)'", '"', fixed)
            try:
                updated = _json.loads(fixed)
            except _json.JSONDecodeError:
                logger.warning(f"[update_outline] JSON 修复失败，原始: {raw_json[:300]}")
                return f"LLM 返回的 JSON 格式有误: {raw_json[:200]}"

        # 只在模型结束后的短事务持有 SQLite 写锁，保证复核到提交之间不会被抢写。
        from sqlalchemy import text
        with db.get_session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            outline = (
                session.query(DBOutline)
                .filter_by(project_id=project_id)
                .order_by(DBOutline.created_at.desc())
                .first()
            )
            if not outline:
                return "保存失败：大纲已被删除"

            if outline.outline_id != base_id or _outline_state(outline) != current:
                return tool_receipt("error", "总纲在生成期间已被修改或替换，请重新读取后再试")
            # 获取 DB 模型的所有列名
            db_columns = {c.name for c in DBOutline.__table__.columns}
            for k, v in updated.items():
                if k in db_columns and k not in ("outline_id", "project_id", "created_at", "updated_at"):
                    # 直接写入 DB 列
                    setattr(outline, k, v)
            session.flush()
            session.refresh(outline)
            new_revision = _outline_revision(_outline_state(outline))
            session.commit()

        index_warning = ""
        rag = services.get("rag_engine")
        if rag:
            try:
                await rag.sync_outline_index(project_id)
            except Exception as e:
                logger.warning(f"总纲已保存，但向量索引同步失败: {e}")
                index_warning = "\n注意：总纲已保存到 SQLite，但向量索引同步失败。"

        # 回执带上真正写入的字段与取值：只回显用户原始指令，模型无法复述"到底改成了什么"，
        # 会出现"更新完了，但请把内容再发我一份"的自我矛盾回复。
        applied = {k: v for k, v in updated.items() if k in db_columns and k not in ("outline_id", "project_id", "created_at", "updated_at")}
        written = "；".join(
            f"{k}={v if isinstance(v, str) else _json.dumps(v, ensure_ascii=False)}"[:200]
            for k, v in applied.items()
        )

        return (
            f"大纲已更新（{', '.join(applied.keys()) or '无字段变更'}）：{written[:800]}\n"
            f"新版本指纹: {new_revision}（下次修改请带上 expected_revision={new_revision}）"
            f"{index_warning}"
        )
    except Exception as e:
        logger.error(f"更新大纲失败: {e}")
        return tool_receipt("error", f"更新大纲失败: {e}")


class UpdateChapterArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    chapter_number: int = Field(description="章节编号")
    content: str = Field(description="新的章节正文")
    expected_revision: str | None = Field(default=None, description="get_chapter_detail 返回的版本指纹，保存时必须提供")


@tool(args_schema=UpdateChapterArgs)
async def update_chapter_content(
    project_id: str,
    chapter_number: int,
    content: str,
    allow_shrink: bool = False,
    expected_revision: str | None = None,
) -> str:
    """修改已生成章节的正文内容。会保存修改前的版本以备回退。

    使用场景：
    - 用户说"把第3章改成..."
    - AI 审查后自动重写
    - 手动修正章节

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        content: 新的章节正文
        expected_revision: get_chapter_detail 返回的版本指纹（必填，先读后写）
    """
    services = _services()
    chapter_gen = services.get("chapter_generator")

    if not chapter_gen:
        return "错误：chapter_generator 未注入"

    try:
        chapter = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            return f"未找到第 {chapter_number} 章"

        old_content = chapter.get("content", "") or ""
        old_len = len(old_content)
        new_len = len(content or "")
        # 空章节不能被"改写成新正文"以外的方式静默处理：明确回执，别让模型自己猜。
        if not old_content.strip():
            return tool_receipt(
                "error",
                f"第 {chapter_number} 章还没有正文（0 字），无法改写；"
                f"请先生成该章正文，再用补丁方式做局部修改。",
            )
        # 防丢稿护栏：新稿比旧稿显著变短时先拦下来。此前没有这道检查，实测把
        # 5562 字的章节改写成 3658 字、结尾断在半句话中间，也照样静默落库。
        if old_len and new_len < old_len * SHRINK_GUARD_RATIO:
            return (
                f"已拒绝保存：新正文 {new_len} 字，比原正文 {old_len} 字少了 "
                f"{old_len - new_len} 字（低于原字数 {int(SHRINK_GUARD_RATIO * 100)}%）。\n"
                f"常见原因：改写前只读到原文的一部分（读取被截断），或模型输出被 max_tokens 截断。\n"
                f"请先用 get_chapter_detail（默认返回全文，不要传 max_chars）读到完整正文再改写；\n"
                f"若确实是刻意精简，请在正文编辑器中确认并保存。"
            )

        if not expected_revision:
            return "已拒绝保存：请先读取 get_chapter_detail，再携带 expected_revision 保存。"

        # 前后对比：整章重写最容易"顺手改掉没让改的地方"，用户必须能逐行审阅
        report = diff_report(old_content, content)

        result = await chapter_gen.update_chapter(
            chapter_id=chapter["chapter_id"],
            content=content,
            expected_revision=expected_revision,
        )
        text = (
            f"第 {chapter_number} 章已更新\n"
            f"新字数: {result.get('word_count', 0)}（{old_len} -> {new_len}）\n"
            f"{describe_diff(report)}"
        )
        return tool_receipt("success", text, data={
            "chapter_number": chapter_number,
            "expected_revision": expected_revision,
            "diff": report,
        })
    except Exception as e:
        return tool_receipt("error", f"更新章节失败: {e}")


class DeleteChapterArgs(BaseModel):
    project_id: str = Field(description="项目ID")
    chapter_number: int = Field(description="要删除的章节编号")
    reason: str = Field(default="", description="删除原因")


@tool(args_schema=DeleteChapterArgs)
async def delete_chapter(
    project_id: str,
    chapter_number: int,
    reason: str = "",
) -> str:
    """删除指定章节。此操作不可逆！

    ⚠️ 此操作需二次确认（Level 3）！

    参数:
        project_id: 项目ID
        chapter_number: 要删除的章节编号
        reason: 删除原因
    """
    services = _services()
    chapter_gen = services.get("chapter_generator")

    if not chapter_gen:
        return "错误：chapter_generator 未注入"

    try:
        chapter = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            return f"未找到第 {chapter_number} 章"

        deleted = await chapter_gen.delete_chapter(chapter["chapter_id"])
        if not deleted:
            return f"删除第 {chapter_number} 章失败"
        return (
            f"第 {chapter_number} 章「{chapter.get('title', '')}」已删除（仅删除章节记录；"
            f"正文与历史版本文件保留在磁盘上，删错可从版本找回）\n"
            + (f"原因: {reason}" if reason else "")
        )
    except Exception as e:
        return tool_receipt("error", f"删除失败: {e}")


# ── 注册所有执行工具 ──

_exe_tools = [
    ("create_project", create_project, 2),
    ("assemble_writing_context", assemble_writing_context, 2),
    ("generate_chapter_content", generate_chapter_content, 2),
    ("save_chapter", save_chapter, 2),
    ("extract_entities", extract_entities, 2),
    ("analyze_relationships", analyze_relationships, 2),
    ("review_chapter_quality", review_chapter_quality, 2),
    ("review_genre_compliance", review_genre_compliance, 2),
    ("generate_overall_outline", generate_overall_outline, 2),
    ("generate_volume_structure", generate_volume_structure, 2),
    ("generate_chapter_outline", generate_chapter_outline, 2),
    ("update_outline", update_outline, 2),
    ("update_chapter_content", update_chapter_content, 2),
    ("delete_chapter", delete_chapter, 3),
]

for _name, _func, _level in _exe_tools:
    register_tool(_name, _func, level=_level)
    logger.debug(f"[ToolRegistry] 注册 Level {_level}: {_name}")
