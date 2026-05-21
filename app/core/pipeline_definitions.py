"""
管道定义（Pipeline Definitions）
声明式定义章节生成、审查、大纲生成等管道的 DAG 结构
"""

import time
from typing import Dict, Any, Optional
from loguru import logger

from app.core.orchestrator import TaskNode


def build_chapter_generation_pipeline(
    chapter_generator,
    context_agent,
    data_agent,
    llm_client,
    relationship_agent=None,
    quality_agent=None,
    genre_agent=None,
    entity_manager=None,
    state_manager=None,
    chapter_linter=None,
    diagnostics_agent=None,
) -> list[TaskNode]:
    """
    构建章节生成管道（含 P1 Lint + 诊断）

    DAG 结构:
        context → generate → save ──→ data ──────┐
                      │          │                │
                      │          └──→ relationship─┤
                      │          └──→ lint ────────┤
                      │                           ├──→ aggregate
                      └──→ quality ───────────────┤
                      └──→ genre ─────────────────┘
    """

    # ── Step 1: ContextAgent 生成创作任务书 ──
    async def task_context(ctx: dict) -> dict:
        project_id = ctx["project_id"]
        chapter_number = ctx["chapter_number"]
        logger.info(f"[Pipeline] Step 1/7: 生成创作任务书 (第{chapter_number}章)")
        writing_brief = await context_agent.generate_writing_brief(
            project_id=project_id,
            chapter_number=chapter_number,
        )
        ctx["writing_brief"] = writing_brief
        return {"brief_generated": True}

    # ── Step 2: LLM 生成章节正文 ──
    async def task_generate(ctx: dict) -> dict:
        logger.info("[Pipeline] Step 2/7: 生成章节正文")
        writing_brief = ctx["writing_brief"]
        word_budget = ctx.get("word_budget")
        wcc = getattr(chapter_generator, "word_count_controller", None)
        min_words, max_words = 3000, 5000
        if wcc and not word_budget:
            chapter_number = ctx["chapter_number"]
            outlines = await chapter_generator.outline_generator.get_chapter_outline(
                ctx["project_id"], chapter_number
            )
            characters_count = len(writing_brief.get("task_brief", {}).get("characters", []))
            estimate = await wcc.estimate_word_count(
                outline_info=(outlines or {}),
                chapter_number=chapter_number,
                characters_count=characters_count,
            )
            min_words = estimate.get("range_min", 2500)
            max_words = estimate.get("range_max", 5000)
        elif word_budget:
            min_words = word_budget.target_min
            max_words = word_budget.target_max

        content = await chapter_generator._generate_content(
            writing_brief, min_words, max_words, word_budget
        )
        # §10.3 后处理截断
        if wcc and len(content) > max_words:
            content = wcc.truncate_to_word_limit(content, max_words)
        ctx["chapter_content"] = content
        return {"word_count": len(content), "target_range": f"{min_words}-{max_words}"}

    # ── Step 3: 保存章节 ──
    async def task_save(ctx: dict) -> dict:
        logger.info("[Pipeline] Step 3/7: 保存章节")
        project_id = ctx["project_id"]
        chapter_number = ctx["chapter_number"]
        writing_brief = ctx["writing_brief"]
        chapter_content = ctx["chapter_content"]

        chapter_id = await chapter_generator._save_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            title=writing_brief["task_brief"]["core_mission"]["goal"][:50],
            content=chapter_content,
        )
        ctx["chapter_id"] = chapter_id
        return {"chapter_id": chapter_id}

    # ── Step 4: DataAgent 提取实体 ──
    async def task_data(ctx: dict) -> dict:
        logger.info("[Pipeline] Step 4/7: 提取实体信息")
        project_id = ctx["project_id"]
        chapter_id = ctx["chapter_id"]
        chapter_number = ctx["chapter_number"]
        chapter_content = ctx["chapter_content"]

        t0 = time.perf_counter()
        extraction_result = await data_agent.process_chapter(
            project_id=project_id,
            chapter_number=chapter_number,
            chapter_content=chapter_content,
        )
        elapsed = round(time.perf_counter() - t0, 3)
        ctx["extraction_result"] = extraction_result
        return {"extraction": extraction_result, "elapsed": elapsed}

    # ── Step 5: RelationshipAgent 分析角色互动 ──
    async def task_relationship(ctx: dict) -> dict:
        if not relationship_agent:
            logger.info("[Pipeline] Step 5/7: 跳过（RelationshipAgent 未注入）")
            return {"skipped": True}

        logger.info("[Pipeline] Step 5/7: 分析角色互动")
        project_id = ctx["project_id"]
        chapter_id = ctx["chapter_id"]
        chapter_number = ctx["chapter_number"]
        chapter_content = ctx["chapter_content"]

        t0 = time.perf_counter()
        relationship_result = await relationship_agent.process_chapter(
            project_id=project_id,
            chapter_id=chapter_id,
            chapter_number=chapter_number,
            chapter_content=chapter_content,
        )
        elapsed = round(time.perf_counter() - t0, 3)
        ctx["relationship_result"] = relationship_result
        return {"relationships": relationship_result, "elapsed": elapsed}

    # ── Step 6: QualityAgent 六维审查 ──
    async def task_quality(ctx: dict) -> dict:
        if not quality_agent:
            return {"skipped": True}

        logger.info("[Pipeline] Step 6/7: 六维质量审查")
        chapter_content = ctx["chapter_content"]
        chapter_number = ctx["chapter_number"]

        # 构建审查上下文
        review_context = {}
        if entity_manager and state_manager:
            try:
                from app.services.chapter_review_service import ChapterReviewService
                # 临时构建最小上下文
                review_context = await _build_review_context(
                    project_id=ctx["project_id"],
                    chapter_number=chapter_number,
                    entity_manager=entity_manager,
                    state_manager=state_manager,
                )
            except Exception as e:
                logger.warning(f"构建审查上下文失败（非致命）: {e}")

        t0 = time.perf_counter()
        quality_result = await quality_agent.analyze(
            chapter_content=chapter_content,
            chapter_number=chapter_number,
            context=review_context,
        )
        elapsed = round(time.perf_counter() - t0, 3)
        ctx["quality_result"] = quality_result
        return {"quality": quality_result, "elapsed": elapsed}

    # ── Step 7: GenreAgent 题材审查 ──
    async def task_genre(ctx: dict) -> dict:
        if not genre_agent:
            return {"skipped": True}

        logger.info("[Pipeline] Step 7/7: 题材专项审查")
        chapter_content = ctx["chapter_content"]
        chapter_number = ctx["chapter_number"]

        # 获取题材信息
        genre = ""
        try:
            review_context = ctx.get("review_context", {})
            genre = review_context.get("genre", "")
        except Exception:
            pass

        t0 = time.perf_counter()
        genre_result = await genre_agent.analyze(
            chapter_content=chapter_content,
            genre=genre,
            chapter_number=chapter_number,
        )
        elapsed = round(time.perf_counter() - t0, 3)
        ctx["genre_result"] = genre_result
        return {"genre": genre_result, "elapsed": elapsed}

    # ── P1: ChapterLinter 章节检查 ──
    async def task_lint(ctx: dict) -> dict:
        if not chapter_linter:
            return {"skipped": True, "issues": []}
        logger.info("[Pipeline] Lint: 章节结构+语义检查")
        content = ctx["chapter_content"]
        chapter_number = ctx["chapter_number"]
        # 获取已知角色
        known_characters = []
        if entity_manager:
            try:
                known_characters = await entity_manager.list_entities(
                    ctx["project_id"], "character"
                )
            except Exception:
                pass
        issues = chapter_linter.lint(
            chapter_content=content,
            chapter_number=chapter_number,
            title=ctx.get("chapter_title", ""),
            known_characters=known_characters,
        )
        ctx["lint_issues"] = issues
        return {"issues": len(issues), "details": [{"rule": i.rule, "severity": i.severity, "message": i.message} for i in issues]}

    # ── 汇总 ──
    async def task_aggregate(ctx: dict) -> dict:
        logger.info("[Pipeline] 汇总结果")
        chapter_content = ctx.get("chapter_content", "")

        # 组装审查结果
        review = None
        quality_result = ctx.get("quality_result")
        genre_result = ctx.get("genre_result")
        if quality_result or genre_result:
            review = _merge_review_results(quality_result, genre_result)

        return {
            "chapter_id": ctx.get("chapter_id"),
            "chapter_number": ctx.get("chapter_number"),
            "word_count": len(chapter_content),
            "extraction_result": ctx.get("extraction_result"),
            "relationship_result": ctx.get("relationship_result"),
            "review": review,
            "lint_issues": len(ctx.get("lint_issues", [])),
        }

    return [
        TaskNode("context", task_context, description="ContextAgent 生成创作任务书"),
        TaskNode("generate", task_generate, depends_on=["context"], description="LLM 生成章节正文"),
        TaskNode("save", task_save, depends_on=["generate"], description="保存章节到数据库"),
        TaskNode("data", task_data, depends_on=["save"], description="DataAgent 提取实体"),
        TaskNode("relationship", task_relationship, depends_on=["save"], description="RelationshipAgent 分析互动"),
        TaskNode("lint", task_lint, depends_on=["generate"], description="ChapterLinter 结构+语义检查"),
        TaskNode("quality", task_quality, depends_on=["generate"], description="QualityAgent 六维审查"),
        TaskNode("genre", task_genre, depends_on=["generate"], description="GenreAgent 题材审查"),
        TaskNode("aggregate", task_aggregate, depends_on=["data", "relationship", "lint", "quality", "genre"], description="汇总所有结果"),
    ]


def build_review_pipeline(quality_agent, genre_agent, entity_manager, state_manager) -> list[TaskNode]:
    """
    构建独立审查管道

    DAG 结构:
        context → quality ──→ aggregate
               → genre  ────→
    """

    async def task_context(ctx: dict) -> dict:
        review_context = await _build_review_context(
            project_id=ctx["project_id"],
            chapter_number=ctx["chapter_number"],
            entity_manager=entity_manager,
            state_manager=state_manager,
        )
        ctx["review_context"] = review_context
        return {"context_ready": True}

    async def task_quality(ctx: dict) -> dict:
        quality_result = await quality_agent.analyze(
            chapter_content=ctx["chapter_content"],
            chapter_number=ctx["chapter_number"],
            context=ctx.get("review_context", {}),
        )
        ctx["quality_result"] = quality_result
        return {"quality": quality_result}

    async def task_genre(ctx: dict) -> dict:
        genre = ctx.get("review_context", {}).get("genre", "")
        genre_result = await genre_agent.analyze(
            chapter_content=ctx["chapter_content"],
            genre=genre,
            chapter_number=ctx["chapter_number"],
        )
        ctx["genre_result"] = genre_result
        return {"genre": genre_result}

    async def task_aggregate(ctx: dict) -> dict:
        return _merge_review_results(
            ctx.get("quality_result"),
            ctx.get("genre_result"),
        )

    return [
        TaskNode("context", task_context, description="准备审查上下文"),
        TaskNode("quality", task_quality, depends_on=["context"], description="QualityAgent 六维审查"),
        TaskNode("genre", task_genre, depends_on=["context"], description="GenreAgent 题材审查"),
        TaskNode("aggregate", task_aggregate, depends_on=["quality", "genre"], description="合并审查结果"),
    ]


# ── 辅助函数 ──

async def _build_review_context(
    project_id: str,
    chapter_number: int,
    entity_manager,
    state_manager,
) -> dict:
    """构建审查所需的上下文"""
    context = {"known_settings": "", "genre": "", "character_profiles": "", "pacing_data": {}, "previous_ending": ""}

    try:
        from app.db.models import Project as ProjectModel
        with state_manager.db.get_session() as session:
            project = session.query(ProjectModel).filter_by(project_id=project_id).first()
            if project and project.config:
                context["known_settings"] = project.config.get("world_setting", "")
                context["genre"] = project.config.get("genre", "")
    except Exception:
        pass

    try:
        characters = await entity_manager.list_entities(project_id=project_id, entity_type="character")
        context["character_profiles"] = "\n".join([
            f"- {c['name']}: {c.get('description', '无描述')}"
            for c in characters
        ])
    except Exception:
        pass

    try:
        project_state = await state_manager.load_state(project_id)
        tracker = project_state.strand_tracker
        recent = tracker.recent_chapters[-10:] if tracker.recent_chapters else []
        total = len(recent) if recent else 1
        quest_count = sum(1 for r in recent if r.strand.value == "quest")
        fire_count = sum(1 for r in recent if r.strand.value == "fire")
        constellation_count = sum(1 for r in recent if r.strand.value == "constellation")
        context["pacing_data"] = {
            "recent_strands": "\n".join([
                f"第{r.chapter}章: {r.strand.value}"
                for r in tracker.recent_chapters[-10:]
            ]),
            "current_strand": tracker.recent_chapters[-1].strand.value if tracker.recent_chapters else "quest",
            "quest_streak": tracker.quest_streak,
            "fire_gap": tracker.fire_gap,
            "constellation_gap": tracker.constellation_gap,
            "quest_ratio": round(quest_count / total * 100, 1),
            "fire_ratio": round(fire_count / total * 100, 1),
            "constellation_ratio": round(constellation_count / total * 100, 1),
            "pacing_warnings": tracker.warnings,
        }
    except Exception:
        pass

    if chapter_number > 1:
        try:
            from app.db.models import Chapter as ChapterModel
            with state_manager.db.get_session() as session:
                prev_chapter = session.query(ChapterModel).filter(
                    ChapterModel.project_id == project_id,
                    ChapterModel.chapter_number == chapter_number - 1,
                ).first()
                if prev_chapter and prev_chapter.file_path:
                    import os
                    if os.path.exists(prev_chapter.file_path):
                        with open(prev_chapter.file_path, "r", encoding="utf-8") as f:
                            content = f.read()
                            context["previous_ending"] = content[-300:] if len(content) > 300 else content
        except Exception:
            pass

    return context


def _merge_review_results(quality_result, genre_result) -> dict:
    """合并 QualityAgent 和 GenreAgent 的结果"""
    if not quality_result:
        if genre_result:
            return {
                "total_score": genre_result.get("genre_score", 0),
                "dimension_scores": {},
                "overall_assessment": "未知",
                "key_issues": genre_result.get("issues", []),
                "suggestions": [],
            }
        return {}

    total_score = quality_result.get("total_score", 0)
    dimension_scores = quality_result.get("dimension_scores", {})

    if genre_result and genre_result.get("genre_score"):
        dimension_scores["genre"] = {
            "overall_score": genre_result.get("genre_score", 0),
            "pass": genre_result.get("pass", True),
            "issues": genre_result.get("issues", []),
            "metrics": genre_result.get("metrics", {}),
            "summary": genre_result.get("summary", ""),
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

    def _get_assessment(score):
        if score >= 90: return "优秀"
        if score >= 80: return "良好"
        if score >= 70: return "及格"
        if score >= 60: return "需改进"
        return "不及格"

    return {
        "total_score": total_score,
        "dimension_scores": dimension_scores,
        "overall_assessment": _get_assessment(total_score),
        "key_issues": key_issues[:5],
        "suggestions": suggestions[:5],
    }


def build_outline_pipeline(outline_generator, project_manager) -> list[TaskNode]:
    """
    构建大纲生成管道

    DAG 结构:
        load_config → generate → save
    """

    async def task_load_config(ctx: dict) -> dict:
        logger.info("[Pipeline] 加载项目配置")
        project_id = ctx["project_id"]
        project_config = await project_manager.get_project_config(project_id)
        ctx["project_config"] = project_config
        return {"config_loaded": True}

    async def task_generate(ctx: dict) -> dict:
        logger.info("[Pipeline] 生成大纲")
        project_id = ctx["project_id"]
        config = ctx["project_config"]
        num_chapters = ctx.get("num_chapters", 100)
        outline_data = await outline_generator.generate_outline(
            project_id=project_id,
            config=config,
            num_chapters=num_chapters,
        )
        ctx["outline_data"] = outline_data
        return {"outline_id": outline_data.get("outline_id", "")}

    async def task_save(ctx: dict) -> dict:
        logger.info("[Pipeline] 大纲已由 OutlineGenerator 自动保存")
        outline_data = ctx.get("outline_data", {})
        ctx["outline_id"] = outline_data.get("outline_id", "")
        return {"saved": True}

    return [
        TaskNode("load_config", task_load_config, description="加载项目配置"),
        TaskNode("generate", task_generate, depends_on=["load_config"], description="LLM 生成大纲"),
        TaskNode("save", task_save, depends_on=["generate"], description="保存大纲（自动完成）"),
    ]
