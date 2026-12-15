"""
Layer 3: 章纲生成器 (ChapterOutlineGenerator)

输入: VolumeStructure + WritingBrief + 最近 5 章前文
输出: 单章章纲（goal, conflict, key_scenes, pov, locations, foreshadowing, word_budget, pacing）

写作前动态生成，不预先全量。必须在 generate_volume_structure 之后调用。
"""

import json
import asyncio
import httpx
from typing import Dict, Any, Optional, List, Literal, Annotated
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from loguru import logger

# 占位内容规则与 writing_context 共用一份，避免两处判断漂移。
from app.services.writing_context import find_placeholder_fields
from app.llm.llm_client import (
    StructuredOutputUnavailable,
    disable_structured_output,
    structured_output_available,
)

# 512K 窗口下可参考最近 15 章
CHAPTER_OUTLINE_CONTEXT_LIMIT = 15

# ── 服务端强约束输出（Responses API 的 json_schema）──
# 用 schema 而不是"在 prompt 里写候选值"来约束枚举：prompt 写
# "pacing_label": "quest/fire/constellation" 时模型会原样抄回来，正是此前章纲必挂的根因。
# 该能力只在 /responses 提供，且可能对某些账号未开放——不可用时自动回退到
# json_object + 本地校验，因此这里只作为"更稳的默认路径"而非硬依赖。
CHAPTER_OUTLINE_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "goal", "conflict", "key_scenes", "pov_character", "locations",
        "word_budget", "pacing_label", "antagonist_level",
    ],
    "properties": {
        "goal": {"type": "string", "description": "本章目标，20 字内"},
        "conflict": {"type": "string", "description": "本章核心冲突"},
        "key_scenes": {
            "type": "array",
            "items": {"type": "string"},
            "description": "3~5 条关键场景，每条写明具体角色、行动、阻碍与结果",
        },
        "pov_character": {"type": "string", "description": "主视角角色（本书人物）"},
        "locations": {"type": "array", "items": {"type": "string"}, "description": "出现地点"},
        "foreshadowing_plant": {"type": "string"},
        "foreshadowing_resolve": {"type": "string"},
        "word_budget": {"type": "integer", "description": "本章字数预算"},
        "pacing_label": {"type": "string", "enum": ["quest", "fire", "constellation"]},
        "time_anchor": {"type": "string"},
        "time_span": {"type": "string"},
        "gap_with_prev": {"type": "string"},
        "countdown_status": {"type": "string"},
        "antagonist_level": {"type": "string", "enum": ["强", "中", "弱", "无"]},
    },
}

# 静态指令（放 instructions，配合上下文缓存的"稳定在前"原则）
_STRUCTURED_INSTRUCTIONS = (
    "你是小说章纲策划师。按给定的 JSON Schema 输出本章章纲，只输出该对象。\n"
    "遵守总纲、设定及当前章节安排，承接前章已经发生的事件，不要重复前章剧情；"
    "远期剧情只作方向，不得提前兑现。\n"
    "每个关键场景必须写明具体角色、行动、阻碍与结果，给出 3~5 条；"
    "信息不足时不要虚构已有事实；没有内容的字段留空字符串。"
)

# 端点不可用时由 app.llm.llm_client 统一记忆（避免每次生成都白试一次）



class PreconditionError(Exception):
    """前置条件不满足"""
    pass


# 前置条件检查表
OUTLINE_PRECONDITIONS = {
    "generate_chapter_outline": [
        ("volumes", "分卷不存在——请先生成 generate_volume_structure"),
        ("outlines", "总纲不存在——请先生成 generate_overall_outline"),
    ],
}


class ChapterOutlineGenerator:
    """Layer 3: 章纲生成器——写作前动态生成"""

    def __init__(self, llm_client, db_manager=None, rag_engine=None, context_agent=None):
        self.llm_client = llm_client
        self.db = db_manager
        self.rag = rag_engine
        self.context_agent = context_agent
        logger.info("[Layer3] 章纲生成器初始化完成")

    async def check_preconditions(self, project_id: str) -> None:
        """执行前置条件检查，不满足抛出 PreconditionError"""
        if not self.db:
            return

        for table, error_msg in OUTLINE_PRECONDITIONS["generate_chapter_outline"]:
            try:
                from app.db.models import Volume as VolumeModel, Outline as OutlineModel
                with self.db.get_session() as session:
                    if table == "volumes":
                        exists = session.query(VolumeModel).filter_by(
                            project_id=project_id
                        ).first()
                    elif table == "outlines":
                        exists = session.query(OutlineModel).filter_by(
                            project_id=project_id
                        ).first()
                    else:
                        exists = True

                    if not exists:
                        raise PreconditionError(
                            f"[generate_chapter_outline] {error_msg}"
                        )
            except PreconditionError:
                raise
            except Exception as e:
                logger.warning(f"[Layer3] 前置检查异常: {e}")

    async def generate(
        self,
        project_id: str,
        chapter_number: int,
        volume_structure: Optional[Dict[str, Any]] = None,
        writing_brief: Optional[Dict[str, Any]] = None,
        user_input: str = "",
    ) -> Dict[str, Any]:
        """生成单章章纲

        Args:
            project_id: 项目ID
            chapter_number: 章节编号
            volume_structure: 分卷结构（可选，用于上下文）
            writing_brief: 写作简报（可选，来自 ContextAgent）

        Returns:
            {goal, conflict, key_scenes[], pov_character, locations[],
             foreshadowing_plant, foreshadowing_resolve, word_budget, pacing_label}
        """
        # 前置条件检查
        await self.check_preconditions(project_id)

        # 收集上下文（最近 5-15 章前文摘要）
        context_range_start = max(1, chapter_number - CHAPTER_OUTLINE_CONTEXT_LIMIT) if chapter_number > 1 else 1
        context_text = await self._build_context(project_id, chapter_number, context_range_start)
        if volume_structure:
            context_text += "\n补充分卷规划（仅执行当前章节所在阶段）:\n" + json.dumps(volume_structure, ensure_ascii=False)[:16000]

        brief_text = ""
        if writing_brief:
            tb = writing_brief.get("task_brief", {})
            brief_text = f"""
写作简报:
- 核心任务: {tb.get('core_mission', 'N/A')}
- 出场角色: {tb.get('characters', 'N/A')}
- 场景约束: {tb.get('scene_constraints', 'N/A')}
- 字数预算: {tb.get('word_budget', 'N/A')}"""

        prompt = f"""你是小说章纲策划师。为第{chapter_number}章设计简纲。

## 上下文信息
{context_text}
{brief_text}

## 用户本次要求
{user_input or '按已有规划推进'}

## 策划要求
遵守总纲、设定及当前章节安排，承接前章已经发生的事件，不要重复前章剧情。
远期剧情仅作为方向，不得提前兑现。每个关键场景写明具体角色、行动、阻碍与结果。
信息不足时不要虚构已有事实；没有内容的字段留空字符串 ""，不要写“可选”“（有则填）”这类说明文字。
pacing_label 必填，只能取三者之一：quest（任务推进）／fire（爆点密集）／constellation（多线并行）。
antagonist_level 只能取：强／中／弱／无。
key_scenes 给 3~5 条具体场景；不要把示例里的文字、模板串或候选值列表原样当作内容返回。
下面的示例只说明字段写法（角色、地点、事件都来自另一个故事），必须全部替换为本书实际的人物、地点与事件，不得沿用示例里的名字和情节。

## 输出（JSON，只输出这个对象，不要代码块和解释）
{{
  "goal": "夺回被劫的粮车并揪出内应",
  "conflict": "粮车是诱饵，正面夺回必踩埋伏，而城内断粮只剩三日",
  "key_scenes": [
    "林砚在城门口清点残粮，发现押车名单上多出一个不存在的人名",
    "他借巡夜名义带走名单上的人，用粮袋重量诈出对方袖中的火漆印",
    "伏兵提前发动，他烧掉自家粮车把埋伏逼出暗巷，城门守住"
  ],
  "pov_character": "林砚",
  "locations": ["青石城门", "粮仓暗巷"],
  "foreshadowing_plant": "火漆印上的家徽属于三年前被灭门的沈氏",
  "foreshadowing_resolve": "",
  "word_budget": 3500,
  "pacing_label": "quest",
  "time_anchor": "断粮第三日清晨",
  "time_span": "一日之内",
  "gap_with_prev": "紧接上章当夜",
  "countdown_status": "城内存粮剩余三日",
  "antagonist_level": "中"
}}"""

        dynamic_input = f"""## 上下文信息
{context_text}
{brief_text}

## 用户本次要求
{user_input or '按已有规划推进'}

本章为第{chapter_number}章。pacing_label 取 quest（任务推进）／fire（爆点密集）／constellation（多线并行）之一；
antagonist_level 取 强／中／弱／无 之一。"""

        # 首选路径：服务端按 JSON Schema 强约束输出。
        # 枚举由 schema 兜住，prompt 里不需要（也不该）出现候选值示例——那正是此前
        # "模型抄回 quest/fire/constellation 导致 3 次重试全废"的根因。
        if structured_output_available() and hasattr(self.llm_client, "structured_json"):
            try:
                data = await self.llm_client.structured_json(
                    instructions=_STRUCTURED_INSTRUCTIONS,
                    user_input=dynamic_input,
                    schema=CHAPTER_OUTLINE_JSON_SCHEMA,
                    schema_name="chapter_outline",
                    max_output_tokens=1600,
                )
                result = validate_chapter_outline(data)
                logger.info(
                    f"[Layer3] 第{chapter_number}章章纲生成完成（结构化输出）: pacing={result['pacing_label']}"
                )
                return result
            except StructuredOutputUnavailable as e:
                disable_structured_output(str(e))
            except Exception as e:
                # 单次失败不放弃本路径（下一次仍会优先尝试）；本次回退到带重试的旧路径
                logger.warning(f"[Layer3] 结构化输出失败，回退 json_object 路径: {type(e).__name__}: {e}")

        from app.core.json_parser import parse_json
        messages = [{"role": "system", "content": "你是章纲策划师，只返回JSON，不要加解释文字。"},
                    {"role": "user", "content": prompt}]
        for attempt in range(3):
            try:
                raw = await self.llm_client.chat(
                    messages=messages,
                    temperature=0.6, max_tokens=4096,
                    response_format={"type": "json_object"},
                )
                data = validate_chapter_outline(parse_json(raw))
                logger.info(f"[Layer3] 第{chapter_number}章章纲生成完成: pacing={data['pacing_label']}")
                return data
            except Exception as e:
                retryable = isinstance(e, (ValueError, httpx.TransportError))
                reason = "内部处理异常"
                if isinstance(e, httpx.HTTPStatusError):
                    status = e.response.status_code
                    retryable = status in (408, 429) or status >= 500
                    reason = f"模型接口返回 HTTP {status}"
                elif isinstance(e, httpx.TimeoutException):
                    reason = "模型请求超时"
                elif isinstance(e, httpx.TransportError):
                    reason = "模型接口连接失败"
                elif isinstance(e, ValidationError):
                    details = _format_validation_error(e)
                    reason = f"章纲字段校验失败：{details}"
                    messages = messages[:2] + [{"role": "user", "content": f"上次输出字段校验失败：{details}。请修正这些字段并返回完整JSON对象。"}]
                elif isinstance(e, ValueError):
                    reason = "模型响应为空、JSON格式错误或包含占位内容"
                    messages = messages[:2] + [{"role": "user", "content": "上次输出不是有效的完整章纲。请返回完整JSON对象，包含具体目标、冲突、3至5个非空场景、主视角、非空地点、正数字数预算和合法节奏类型，不得使用占位模板。"}]
                logger.error(f"[Layer3] project={project_id} chapter={chapter_number} attempt={attempt + 1} 异常类型={type(e).__name__}: {reason}")
                if not retryable or attempt == 2:
                    raise RuntimeError(f"第{chapter_number}章章纲生成失败：{reason}（{type(e).__name__}），请检查后重试") from e
                await asyncio.sleep(attempt + 1)

    async def _build_context(
        self, project_id: str, chapter_number: int, range_start: int
    ) -> str:
        """构建章纲上下文——DB 查询 + RAG 检索"""
        from app.services.writing_context import load_project_constraints
        constraints = load_project_constraints(self.db, project_id)
        lines = [constraints] if constraints else []

        # 2. 查询分卷信息 + 节拍表 + 时间线
        if self.db:
            try:
                from app.db.models import Volume as VolumeModel
                from app.db.models import BeatSheet as BS
                with self.db.get_session() as session:
                    vol = (
                        session.query(VolumeModel)
                        .filter(
                            VolumeModel.project_id == project_id,
                            VolumeModel.chapter_start <= chapter_number,
                            VolumeModel.chapter_end >= chapter_number,
                        )
                        .first()
                    )
                    if vol:
                        lines.append(f"所属卷: {vol.title or f'第{vol.volume_number}卷'} (第{vol.chapter_start}-{vol.chapter_end}章)")
                        if vol.core_conflict:
                            lines.append(f"卷核心冲突: {vol.core_conflict[:200]}")
                        if vol.climax:
                            lines.append(f"卷高潮: {vol.climax[:200]}")

                        # 读取节拍表
                        try:
                            bs = session.query(BS).filter_by(volume_id=vol.volume_id).first()
                            if bs:
                                if bs.core_task:
                                    lines.append(f"卷核心任务: {bs.core_task}")
                                if bs.emotional_arc:
                                    lines.append(f"卷情感弧线: {bs.emotional_arc}")
                        except Exception:
                            pass

                        # 读取卷时间线
                        timeline = vol.timeline or []
                        if isinstance(timeline, list) and timeline:
                            # 新格式: [{event, span}, ...]
                            events = [e.get("event", str(e)) for e in timeline if isinstance(e, dict)]
                            if events:
                                lines.append(f"卷关键事件: {' → '.join(events[:5])}")
                        elif isinstance(timeline, dict):
                            # 旧格式: {chapters: [{chapter_number, time_anchor, ...}]}
                            chapters = timeline.get("chapters", [])
                            if isinstance(chapters, list):
                                for entry in chapters:
                                    if isinstance(entry, dict) and entry.get("chapter_number") == chapter_number:
                                        ta = entry.get("time_anchor", "")
                                        ts = entry.get("time_span", "")
                                        gw = entry.get("gap_with_prev", "")
                                        cd = entry.get("countdown_status", "")
                                        if ta:
                                            lines.append(f"时间锚点: {ta}")
                                        if ts:
                                            lines.append(f"章内时间跨度: {ts}")
                                        if gw:
                                            lines.append(f"与上章间隔: {gw}")
                                        if cd:
                                            lines.append(f"倒计时: {cd}")
                                        break
            except Exception as e:
                logger.debug(f"[Layer3] 获取分卷失败: {e}")

        # 3. 查询最近 5 章的章纲和伏笔（保证跨章连贯性）
        try:
            from app.db.models import Chapter as ChModel
            from app.db.models import Foreshadowing as FsModel
            with self.db.get_session() as session:
                current = session.query(ChModel).filter_by(project_id=project_id, chapter_number=chapter_number).first()
                if current:
                    lines.append(f"当前章节标题: {current.title or ''}")
                    if current.summary:
                        lines.append(f"当前章节摘要: {current.summary}")
                # 最近 5 章的章纲
                recent_start = max(1, chapter_number - 5)
                recent_chs = session.query(ChModel).filter(
                    ChModel.project_id == project_id,
                    ChModel.chapter_number >= recent_start,
                    ChModel.chapter_number < chapter_number,
                ).order_by(ChModel.chapter_number).all()
                
                if recent_chs:
                    lines.append("## 最近章节回顾")
                    for ch in recent_chs:
                        co = ch.chapter_outline or {}
                        if isinstance(co, str):
                            try: co = json.loads(co)
                            except (ValueError, TypeError): pass
                        if isinstance(co, dict):
                            co = json.dumps(co, ensure_ascii=False)
                        lines.append(f"第{ch.chapter_number}章「{ch.title or ''}」章纲:\n{str(co)[:6000]}")
                        if ch.summary:
                            lines.append(f"已发生剧情摘要: {ch.summary[:6000]}")
                
                # 活跃伏笔（未回收的）
                fss = session.query(FsModel).filter(
                    FsModel.project_id == project_id,
                    FsModel.resolved_chapter == None,
                ).order_by(FsModel.planted_chapter).all()
                if fss:
                    lines.append("## 未回收伏笔")
                    for fs in fss[:5]:
                        lines.append(f"第{fs.planted_chapter}章种下: {fs.content[:80]}")
        except Exception as e:
            logger.debug(f"[Layer3] 获取前文上下文失败: {e}")

        # 4. RAG 检索前文章节摘要（兜底）
        if self.rag and range_start < chapter_number:
            try:
                rag_result = await self.rag.retrieve_project_context(
                    project_id=project_id,
                    query=f"第{range_start}-{chapter_number-1}章摘要",
                    top_k=5,
                )
                # retrieve_project_context 返回 {characters: [...], outline: [...], chapters: [...]}
                if isinstance(rag_result, dict):
                    for key in ("chapters", "outline", "characters"):
                        for r in (rag_result.get(key) or []):
                            if isinstance(r, dict):
                                content = r.get("content", "")[:300]
                                if content:
                                    lines.append(f"- {content}")
                elif isinstance(rag_result, list):
                    for r in rag_result:
                        if isinstance(r, dict):
                            content = r.get("content", "")[:300]
                            if content:
                                lines.append(f"- {content}")
            except Exception as e:
                logger.debug(f"[Layer3] RAG 检索失败: {e}")

        if not lines:
            lines.append("（暂无前文）")

        return "\n".join(lines)

    def capture_base(self, project_id: str, chapter_number: int) -> tuple[str, str]:
        """生成前记录稳定身份和章纲基准。缺章也要记住，不能写到后来新建的章。"""
        from app.core.read_budget import outline_revision
        from app.db.models import Chapter
        with self.db.get_session() as session:
            row = session.query(Chapter).filter_by(project_id=project_id, chapter_number=chapter_number).first()
            return (row.chapter_id, outline_revision(row.chapter_outline)) if row else ("", "")

    async def save_chapter_outline(
        self, project_id: str, chapter_number: int, outline_data: Dict[str, Any],
        base: tuple[str, str] | None = None,
    ) -> bool:
        """持久化章纲到 Chapter 表"""
        if not self.db:
            return False
        try:
            from app.db.models import Chapter as ChapterModel
            with self.db.get_session() as session:
                chapter = (
                    session.query(ChapterModel)
                    .filter_by(project_id=project_id, chapter_number=chapter_number)
                    .first()
                )
                if chapter:
                    from app.core.read_budget import outline_revision
                    from app.services.chapter_store import ChapterStore
                    if base is not None and base != (chapter.chapter_id, outline_revision(chapter.chapter_outline)):
                        logger.warning(f"第{chapter_number}章身份或章纲已变，取消写入")
                        return False
                    ChapterStore.write_outline(session, chapter, outline_data)
                    session.commit()
                    logger.info(f"[Layer3] 章纲已保存: ch{chapter_number}")
                    return True
                logger.warning(f"[Layer3] 未找到第{chapter_number}章，无法保存章纲")
                return False
        except Exception as e:
            logger.error(f"[Layer3] 保存章纲失败: {e}")
            return False

# ── 模块级工具函数 ──


_NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _ChapterOutlineSchema(BaseModel):
    """章纲结构化输出"""
    goal: _NonEmptyText = Field(description="本章目标（20字内）")
    conflict: _NonEmptyText = Field(description="本章核心冲突")
    key_scenes: List[_NonEmptyText] = Field(min_length=3, max_length=5, description="关键场景（3~5个）")
    pov_character: _NonEmptyText = Field(description="主视角角色")
    locations: List[_NonEmptyText] = Field(min_length=1, description="出现地点")
    foreshadowing_plant: str = Field(default="", description="伏笔种植")
    foreshadowing_resolve: str = Field(default="", description="伏笔回收")
    word_budget: Annotated[int, Field(strict=True, gt=0)] | Annotated[str, StringConstraints(pattern=r"^[1-9]\d*(?:-[1-9]\d*)?$")] = Field(description="字数预算")
    pacing_label: Literal["quest", "fire", "constellation"] = Field(description="节奏类型")
    time_anchor: str = Field(default="", description="本章时间点")
    time_span: str = Field(default="", description="章内时间跨度")
    gap_with_prev: str = Field(default="", description="与上章时间间隔")
    countdown_status: str = Field(default="", description="倒计时状态")
    antagonist_level: str = Field(default="中", description="反派层级: 强/中/弱/无")


def _format_validation_error(error: ValidationError) -> str:
    """将 Pydantic 错误压缩成可定位且不包含模型原文的字段提示。"""
    details = []
    for item in error.errors(include_url=False, include_input=False):
        field = ".".join(str(part) for part in item.get("loc", ())) or "root"
        details.append(f"{field}: {item.get('msg', '值不合法')}")
    return "；".join(details[:8])


def validate_chapter_outline(data: Dict[str, Any]) -> Dict[str, Any]:
    """验证并规范化章纲；无效数据必须抛错，禁止进入正文生成。

    占位内容用 writing_context 的共用规则判断（prompt 模板串、候选值串、历史兜底文案），
    避免“示例写什么、模型抄什么、校验却只拦旧兜底文案”这种自相矛盾。
    """
    result = _ChapterOutlineSchema.model_validate(data).model_dump()
    placeholders = find_placeholder_fields(result)
    if placeholders:
        raise ValueError(f"章纲包含占位内容: {', '.join(placeholders)}")
    return result
