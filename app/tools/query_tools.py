"""
查询工具（11 个，Level 1 — auto）

所有查询工具是只读操作，Agent 可自主调用无需用户确认。
工具签名遵循 LangChain @tool 规范。
"""

from typing import Any
from langchain_core.tools import tool
from loguru import logger

from app.core.read_budget import chapter_read_budget_chars, pack_full_chapters
from .registry import register_tool
from .results import tool_receipt

# ── 摘要级别 ──
# full = 全文（默认，不截断）；brief/detailed 是"省 token 的摘要模式"，
# 只在明确不需要原文时使用。以前只有一个硬编码的 [:300]/[:1500]，
# 导致长章节的后半段永远读不到，改写时把后半段整段丢掉。
_SUMMARY_LIMITS = {"brief": 300, "detailed": 1500}


def _clip(content: str, summary_level: str, detailed_limit: int = 1500) -> str:
    """按摘要级别裁剪正文；full 返回全文，绝不静默截断。"""
    if summary_level == "full":
        return content
    limit = _SUMMARY_LIMITS["brief"] if summary_level == "brief" else detailed_limit
    if len(content) <= limit:
        return content
    omitted = len(content) - limit
    return (
        f"{content[:limit]}\n"
        f"…（{summary_level} 摘要模式，已省略后 {omitted} 字；需要原文请用 summary_level=\"full\"）"
    )

# ── 服务定位器 ──
# 在应用启动时由 main.py 注入
# 使用模块级变量而非 ContextVar：LangGraph 节点执行时 ContextVar 可能丢失
_services: dict[str, Any] = {}


def set_services(services: dict[str, Any]) -> None:
    """注入服务实例到工具层"""
    global _services
    _services = services
    logger.info(f"[query_tools] set_services 已注入 {len(services)} 个服务: {list(services.keys())[:5]}...")


def _svc() -> dict[str, Any]:
    """获取当前服务字典"""
    if not _services:
        logger.warning(f"[query_tools] _svc() 返回空字典！set_services 可能未被调用")
    return _services


# ══════════════════════════════════════════════
# Level 1: 只读查询工具（11 个）
# ══════════════════════════════════════════════


@tool
async def query_character(
    project_id: str,
    character_name: str,
    include_status: bool = True,
) -> str:
    """查询角色的完整信息：性格、背景、能力、当前状态、出场章节。

    使用场景：
    - 写作涉及某角色时，先调用此工具了解设定
    - 用户询问某角色现状时
    - 需要确认角色关系网时

    参数:
        project_id: 项目ID
        character_name: 角色名称（支持模糊匹配）
        include_status: 是否包含最新状态（默认True）
    """
    services = _svc()
    entity_mgr = services.get("entity_manager")
    state_mgr = services.get("state_manager")

    if not entity_mgr:
        return "错误：entity_manager 未注入"

    entity = await entity_mgr.find_entity_by_name(project_id, character_name)
    if not entity:
        return f"未找到角色 '{character_name}'（项目: {project_id}）"

    lines = [
        f"角色：{entity.get('name', character_name)}",
        f"类型：{entity.get('entity_type', 'N/A')}",
        f"描述：{entity.get('description', 'N/A')}",
        f"属性：{entity.get('attributes', {})}",
    ]

    if include_status and state_mgr:
        status = await state_mgr.get_character_state(project_id, entity.get("entity_id"))
        if status:
            lines.append(f"当前状态：{status}")

    return "\n".join(lines)


@tool
async def query_world_setting(
    project_id: str,
    query: str,
    category: str = "",
) -> str:
    """查询世界观设定：地理、历史、力量体系、势力分布、硬规则。

    使用场景：
    - 写作涉及世界观时，确认设定细节
    - 用户询问世界观时
    - 确保新章节不违背已有设定

    参数:
        project_id: 项目ID
        query: 搜索内容，如"力量体系"、"势力分布"
        category: 限定类别，可选。留空则不限。
    """
    services = _svc()
    rag = services.get("rag_engine")
    setting_mgr = services.get("setting_manager")

    results = []
    if rag:
        try:
            ctx = await rag.retrieve_knowledge(query, project_id, top_k=3)
            if ctx:
                results.append(ctx.to_text())
        except Exception as e:
            logger.warning(f"RAG 检索世界观失败: {e}")

    if setting_mgr:
        try:
            hard_rules = await setting_mgr.get_hard_rules(project_id)
            if hard_rules:
                results.append(f"硬规则：{hard_rules}")
            power_sys = await setting_mgr.get_power_system_context(project_id)
            if power_sys:
                results.append(f"力量体系：{power_sys}")
        except Exception as e:
            logger.warning(f"查询设定管理器失败: {e}")

    if not results:
        return f"未找到世界观设定（项目: {project_id}，查询: {query}）"

    return "\n\n".join(results)


@tool
async def query_previous_chapters(
    project_id: str,
    chapter_range: str = "latest",
    summary_level: str = "full",
) -> str:
    """查询指定范围章节的正文/摘要。

    使用场景：
    - 生成新章节前，了解前文剧情
    - **改写某章正文前，必须先读该章全文**（只读到前半段就会把后半段改丢）
    - 需要确认伏笔是否已埋设时

    参数:
        project_id: 项目ID
        chapter_range: 章节范围，如 "1-5"、"3"、"latest"（一次读十章也放得下）
        summary_level: full 返回全文（默认，按预算**整章**装箱，章内绝不截断）；
            brief/detailed 只用于快速浏览，会明确标注省略了多少字
    """
    services = _svc()
    chapter_gen = services.get("chapter_generator")

    if not chapter_gen:
        # 回退到 RAG
        rag = services.get("rag_engine")
        if rag:
            ctx = await rag.retrieve_project_context(project_id, chapter_range, top_k=5)
            if ctx:
                return ctx.to_text() if hasattr(ctx, 'to_text') else str(ctx)
        return "错误：chapter_generator 和 RAG 引擎均未注入"

    # 解析范围
    try:
        if chapter_range == "latest":
            chapters = await chapter_gen.list_chapters(project_id)
            if not chapters:
                return f"项目 {project_id} 暂无章节"
            latest = chapters[-1]
            detail = await chapter_gen.get_chapter_by_number(project_id, latest["chapter_number"])
            content = detail.get("content", "") if detail else ""
            body = _clip(content, summary_level, 2000)
            return (
                f"第 {latest['chapter_number']} 章「{latest.get('title', '')}」"
                f"({latest.get('word_count', 0)}字，{summary_level} 模式):\n{body}"
            )

        if "-" in chapter_range:
            parts = chapter_range.split("-")
            # 形如 "9-1-2" 的畸形范围以前只取前两段，然后回"范围内无章节"，
            # 模型会误以为"这个范围真的没有章节"；这里按参数错误处理。
            if len(parts) != 2:
                raise ValueError(chapter_range)
            start, end = int(parts[0]), int(parts[1])
        else:
            start = end = int(chapter_range)

        chapters = await chapter_gen.list_chapters(project_id)
        matched = [c for c in chapters if start <= c["chapter_number"] <= end]
        if not matched:
            return f"范围内无章节（项目: {project_id}，范围: {chapter_range}）"

        lines = []
        full_items = []
        for ch in matched:
            detail = await chapter_gen.get_chapter_by_number(project_id, ch["chapter_number"])
            content = detail.get("content", "") if detail else ""
            if summary_level == "full":
                full_items.append((ch["chapter_number"], ch.get("title", ""), content))
                continue
            lines.append(
                f"第 {ch['chapter_number']} 章「{ch.get('title', '')}」"
                f"({ch.get('word_count', 0)}字，{summary_level} 模式):\n{_clip(content, summary_level)}"
            )

        if summary_level == "full":
            packed, omitted, used = pack_full_chapters(full_items)
            head = (
                f"共 {len(full_items)} 章，已返回完整正文 {len(full_items) - len(omitted)} 章，"
                f"合计 {used} 字"
            )
            if omitted:
                head += (
                    f"；受读取预算（{chapter_read_budget_chars()} 字符）限制，已**整章**省略第 "
                    f"{'、'.join(str(n) for n in omitted)} 章 —— 请缩小 chapter_range，"
                    f"或调大环境变量 CHAPTER_READ_BUDGET_CHARS 后重查"
                )
            else:
                head += "（每章均为完整正文，未截断）"
            return f"{head}\n\n{packed}"
        return "\n\n---\n\n".join(lines)
    except ValueError:
        # 这是参数错误而非"正常空结果"，必须带机器状态，否则该步骤会被判成功。
        return tool_receipt("error", f"章节范围格式错误: {chapter_range}（应如 '1-5', '3', 'latest'）")
    except Exception as e:
        return tool_receipt("error", f"查询章节失败: {e}")


@tool
async def query_relationships(
    project_id: str,
    entity_a: str,
    entity_b: str = "",
) -> str:
    """查询角色间关系网络、情感双向评分、互动历史。

    使用场景：
    - 写角色互动前，了解双方关系
    - 确认关系演变阶段
    - 检查关系网络是否平衡

    参数:
        project_id: 项目ID
        entity_a: 角色名A
        entity_b: 角色名B（为空则返回A的所有关系）
    """
    services = _svc()
    entity_mgr = services.get("entity_manager")

    if not entity_mgr:
        return "错误：entity_manager 未注入"

    entity = await entity_mgr.find_entity_by_name(project_id, entity_a)
    if not entity:
        return f"未找到角色 '{entity_a}'"

    relationships = await entity_mgr.get_entity_relationships(entity["entity_id"])
    if not relationships:
        return f"角色 '{entity_a}' 暂无关系统计"

    if entity_b:
        relationships = [
            r for r in relationships
            if r.get("entity_a_name") == entity_b or r.get("entity_b_name") == entity_b
        ]
        if not relationships:
            return f"未找到 '{entity_a}' 与 '{entity_b}' 的关系"

    lines = [f"'{entity_a}' 的关系（{len(relationships)} 条）："]
    for r in relationships:
        lines.append(
            f"  - {r.get('entity_a_name', '?')} ↔ {r.get('entity_b_name', '?')}: "
            f"类型={r.get('relationship_type', 'N/A')}, "
            f"强度={r.get('strength', 0):.1f}, "
            f"阶段={r.get('evolution_stage', 'N/A')}"
        )

    return "\n".join(lines)


@tool
async def search_project_memory(
    project_id: str,
    query: str,
    memory_type: str = "",
    top_k: int = 5,
) -> str:
    """语义搜索项目记忆（AI 生成的章节、角色变更历史等）。

    使用场景：
    - 写作前检索相关前文片段
    - 确认是否有类似情节已写过
    - 查找特定主题的所有相关记忆

    参数:
        project_id: 项目ID
        query: 搜索内容，如"主角突破"、"伏笔"
        memory_type: 记忆类型过滤，可选。留空则不限。
        top_k: 返回结果数（默认5）
    """
    services = _svc()
    rag = services.get("rag_engine")

    if not rag:
        return "错误：RAG 引擎未注入"

    try:
        ctx = await rag.retrieve_knowledge(query, project_id, top_k=top_k)
        if not ctx or (hasattr(ctx, 'lore_chunks') and not ctx.lore_chunks and not ctx.history_chunks):
            return f"未找到相关记忆（项目: {project_id}，查询: {query}）"
        return ctx.to_text() if hasattr(ctx, 'to_text') else str(ctx)
    except Exception as e:
        return tool_receipt("error", f"搜索失败: {e}")


@tool
async def search_reference_knowledge(
    project_id: str,
    query: str,
    domain: str = "",
    top_k: int = 5,
) -> str:
    """搜索用户上传的参考资料库，获取真实历史/科学/文化依据。

    使用场景：
    - 写作涉及历史事件时，查询真实史料
    - 涉及科学技术时，查询真实的科学原理
    - 涉及文化习俗时，查询真实的文化背景

    参数:
        project_id: 项目ID（设为 "global" 可跨项目搜索公共资料库）
        query: 搜索内容，如"明朝兵器"、"古代科举制度"
        domain: 限定领域。可选：历史/科技/文化/军事/医学/其他。留空则不限。
        top_k: 返回结果数（默认5）
    """
    services = _svc()
    retriever = services.get("reference_retriever")

    if not retriever:
        return "错误：reference_retriever 未注入"

    try:
        results = await retriever.search_with_isolation(
            query=query,
            project_id=project_id,
            domain=domain,
            top_k=top_k,
        )
        if not results:
            return f"参考资料库中未找到与 '{query}' 相关的内容。上传资料后即可检索。"

        lines = [f"参考资料搜索结果（共 {len(results)} 条）："]
        for r in results:
            source = r.get("source_file", "未知来源")
            domain_tag = r.get("domain", "")
            era_tag = r.get("era", "")
            meta = f"{domain_tag}/{era_tag}" if domain_tag or era_tag else ""
            lines.append(f"\n--- {source} ({meta}) ---")
            content = r.get("content", "")[:500]
            lines.append(content)
        return "\n".join(lines)
    except Exception as e:
        return tool_receipt("error", f"参考资料搜索失败: {e}")


@tool
async def get_project_status(
    project_id: str,
) -> str:
    """查询项目状态：进度、追读力趋势、伏笔统计、Strand 分布、质量历史。

    使用场景：
    - 用户询问项目整体状态
    - 开始写作会话前了解当前进度
    - 诊断前获取基础数据

    参数:
        project_id: 项目ID
    """
    services = _svc()
    state_mgr = services.get("state_manager")

    if not state_mgr:
        return "错误：state_manager 未注入"

    state = await state_mgr.get_project_state(project_id)
    if not state:
        return f"未找到项目状态（project_id: {project_id}）"

    return str(state)


@tool
async def diagnose_story_health(
    project_id: str,
) -> str:
    """诊断故事健康度：孤立角色、伏笔悬空、子剧情不均、节奏问题、社区结构。

    每 10 章建议运行一次，不要在单章审查时调用。

    参数:
        project_id: 项目ID
    """
    services = _svc()
    diagnostics_agent = services.get("diagnostics_agent")

    if not diagnostics_agent:
        return "错误：diagnostics_agent 未注入"

    issues = await diagnostics_agent.diagnose(project_id)
    if not issues:
        return "故事健康度检查通过，未发现问题。"

    lines = [f"故事诊断结果（{len(issues)} 个问题）："]
    for i, issue in enumerate(issues, 1):
        lines.append(f"  {i}. [{issue.severity}] {issue.description}")
    return "\n".join(lines)


def _get_story_arc(sections) -> str:
    """从 sections JSON 中提取 story_arc 描述"""
    if not sections:
        return "N/A"
    if isinstance(sections, list):
        for s in sections:
            if isinstance(s, dict) and s.get("title") == "故事弧线":
                return s.get("summary", s.get("description", "N/A"))
        return sections[0].get("summary", "N/A") if isinstance(sections[0], dict) else "N/A"
    if isinstance(sections, dict):
        return sections.get("summary", sections.get("description", "N/A"))
    return "N/A"


@tool
async def get_outline(
    project_id: str,
) -> str:
    """查看项目的总纲和大纲结构，包括主题、核心冲突、分卷结构。

    使用场景：
    - 用户问"我的大纲是什么"
    - 写作前确认故事走向
    - 规划新章节前查看当前结构

    参数:
        project_id: 项目ID
    """
    services = _svc()
    pm = services.get("project_manager")

    if not pm:
        return "错误：project_manager 未注入"

    try:
        from app.db.models import Outline, Volume
        from app.db import DatabaseManager
        db = services.get("db")
        if not db:
            return "错误：数据库未注入"

        with db.get_session() as session:
            # 查总纲
            outline = (
                session.query(Outline)
                .filter_by(project_id=project_id)
                .order_by(Outline.created_at.desc())
                .first()
            )
            # 查分卷
            volumes = (
                session.query(Volume)
                .filter_by(project_id=project_id)
                .order_by(Volume.volume_number)
                .all()
            )

            lines = ["项目大纲："]
            if outline:
                lines.append(f"  主题: {outline.theme or 'N/A'}")
                lines.append(f"  核心冲突: {outline.core_conflict or 'N/A'}")
                lines.append(f"  故事弧线: {_get_story_arc(outline.sections)}")
                # 附带指纹：改大纲时把它当 expected_revision 传回去（read-before-write），
                # 可以避免"基于旧内容改写"覆盖掉别处的修改
                from app.tools.execute_tools import _outline_revision

                revision = _outline_revision({
                    "title": outline.title or "",
                    "theme": outline.theme or "",
                    "core_conflict": outline.core_conflict or "",
                    "sections": outline.sections or [],
                })
                lines.append(f"  版本指纹: {revision}")
            else:
                lines.append("  尚未生成总纲")

            if volumes:
                lines.append(f"\n分卷结构（{len(volumes)} 卷）：")
                for v in volumes:
                    lines.append(f"  {v.title or f'第{v.volume_number}卷'}: 第{v.chapter_start}-{v.chapter_end}章")
            else:
                lines.append("\n  尚未生成分卷结构")

            return "\n".join(lines)
    except Exception as e:
        return tool_receipt("error", f"获取大纲失败: {e}")


@tool
async def get_chapter_detail(
    project_id: str,
    chapter_number: int,
    max_chars: int = 0,
) -> str:
    """查看指定章节的完整正文、字数、状态。

    使用场景：
    - 用户说"看看第3章的内容"
    - **修改章节前先读取（此时必须拿到全文，默认就是全文）**
    - 检查生成结果

    参数:
        project_id: 项目ID
        chapter_number: 章节编号
        max_chars: 只取前 N 字做预览；0（默认）= 全文，不截断
    """
    services = _svc()
    chapter_gen = services.get("chapter_generator")

    if not chapter_gen:
        return "错误：chapter_generator 未注入"

    try:
        chapter = await chapter_gen.get_chapter_by_number(project_id, chapter_number)
        if not chapter:
            return f"未找到第 {chapter_number} 章"

        content = chapter.get("content", "")
        # 默认返回全文：改写正文必须以全文为依据。此前固定砍到 3000 字，
        # 模型只能"照着前半段重写"，长章节的后半段就被整段丢掉了（丢稿真实成因）。
        if max_chars and len(content) > max_chars:
            preview = content[:max_chars]
            suffix = (
                f"\n…（预览模式：共 {len(content)} 字，已截断；"
                f"需要全文请用 max_chars=0）"
            )
        else:
            preview = content
            suffix = ""

        from app.core.read_budget import chapter_revision

        # 空占位章（status=writing、0 字）必须明说，否则模型读到"没内容"后会卡住不说话，
        # 甚至把这段回执原样当回答（线上工单：用户收到"第 11 章「第 11 章」状态: writing"）。
        empty_note = (
            "\n⚠️ 本章正文为空（0 字）：没有可改写、可审查的内容。"
            "请先在写作区生成这一章正文，再回来做修改。"
            if not content.strip()
            else ""
        )

        return (
            f"第 {chapter_number} 章「{chapter.get('title', '')}」\n"
            f"状态: {chapter.get('status', 'N/A')} | 字数: {chapter.get('word_count', 0)}\n"
            f"版本指纹 expected_revision: {chapter_revision(content)}\n"
            f"---\n{preview}{suffix}{empty_note}"
        )
    except Exception as e:
        return tool_receipt("error", f"获取章节失败: {e}")


@tool
async def get_volume_structure(
    project_id: str,
) -> str:
    """查看项目的分卷结构详情，包括每卷的章节范围和核心任务。

    参数:
        project_id: 项目ID
    """
    services = _svc()
    db = services.get("db")

    if not db:
        return "错误：数据库未注入"

    try:
        from app.db.models import Volume
        with db.get_session() as session:
            vols = (
                session.query(Volume)
                .filter_by(project_id=project_id)
                .order_by(Volume.volume_number)
                .all()
            )

            if not vols:
                return "尚未生成分卷结构"

            lines = [f"分卷结构（{len(vols)} 卷）："]
            for v in vols:
                lines.append(
                    f"  {v.title or f'第{v.volume_number}卷'}: "
                    f"第{v.chapter_start}-{v.chapter_end}章"
                )
                if hasattr(v, 'description') and v.description:
                    lines.append(f"    描述: {v.description[:100]}")
                if hasattr(v, 'core_task') and v.core_task:
                    lines.append(f"    核心任务: {v.core_task[:100]}")
            return "\n".join(lines)
    except Exception as e:
        return tool_receipt("error", f"获取分卷失败: {e}")


# ── 注册所有查询工具 ──

for _name, _tool_obj, _lightweight in [
    ("query_character", query_character, True),
    ("query_world_setting", query_world_setting, True),
    ("query_previous_chapters", query_previous_chapters, True),
    ("query_relationships", query_relationships, True),
    ("search_project_memory", search_project_memory, True),
    ("search_reference_knowledge", search_reference_knowledge, True),
    ("get_project_status", get_project_status, True),
    ("get_outline", get_outline, True),
    ("get_chapter_detail", get_chapter_detail, True),
    ("get_volume_structure", get_volume_structure, True),
    ("diagnose_story_health", diagnose_story_health, False),
]:
    register_tool(_name, _tool_obj, level=1, is_lightweight=_lightweight)
