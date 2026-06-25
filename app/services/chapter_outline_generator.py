"""
Layer 3: 章纲生成器 (ChapterOutlineGenerator)

输入: VolumeStructure + WritingBrief + 最近 5 章前文
输出: 单章章纲（goal, conflict, key_scenes, pov, locations, foreshadowing, word_budget, pacing）

写作前动态生成，不预先全量。必须在 generate_volume_structure 之后调用。
"""

import json
import re
from typing import Dict, Any, Optional, List
from loguru import logger

# 512K 窗口下可参考最近 15 章
CHAPTER_OUTLINE_CONTEXT_LIMIT = 15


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

## 输出（JSON）
{{
  "goal": "本章目标（20字内）",
  "conflict": "本章核心冲突",
  "key_scenes": ["场景1", "场景2", "场景3"],
  "pov_character": "主视角角色",
  "locations": ["地点1", "地点2"],
  "foreshadowing_plant": "伏笔种植（可选）",
  "foreshadowing_resolve": "伏笔回收（可选）",
  "word_budget": 3000-5000,
  "pacing_label": "quest/fire/constellation",
  "time_anchor": "本章时间点",
  "time_span": "章内时间跨度",
  "gap_with_prev": "与上章时间间隔",
  "countdown_status": "倒计时状态（有则填）",
  "antagonist_level": "反派层级（强/中/弱/无）"
}}"""

        from app.core.json_parser import parse_json
        try:
            raw = await self.llm_client.chat(
                messages=[{"role": "system", "content": "你是章纲策划师，只返回JSON，不要加解释文字。"},
                          {"role": "user", "content": prompt}],
                temperature=0.6, max_tokens=2048,
                response_format={"type": "json_object"},
            )
            data = parse_json(raw)
            logger.info(f"[Layer3] 第{chapter_number}章章纲生成完成: pacing={data.get('pacing_label', 'N/A')}")
            return data

        except Exception as e:
            logger.error(f"[Layer3] 章纲生成失败: {e}")
            return _fallback_outline(chapter_number)

    async def _build_context(
        self, project_id: str, chapter_number: int, range_start: int
    ) -> str:
        """构建章纲上下文——DB 查询 + RAG 检索"""
        lines = []

        # 1. 查询总纲
        if self.db:
            try:
                from app.db.models import Outline
                with self.db.get_session() as session:
                    outline = (
                        session.query(Outline)
                        .filter_by(project_id=project_id)
                        .order_by(Outline.created_at.desc())
                        .first()
                    )
                    if outline:
                        lines.append(f"总纲-主题: {outline.theme or 'N/A'}")
                        if outline.core_conflict:
                            lines.append(f"核心冲突: {outline.core_conflict[:200]}")
            except Exception as e:
                logger.debug(f"[Layer3] 获取总纲失败: {e}")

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
                            except: co = {}
                        if isinstance(co, dict):
                            lines.append(f"第{ch.chapter_number}章「{ch.title or ''}」目标:{co.get('goal', '?')} 冲突:{co.get('conflict', '?')[:50]}")
                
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

    async def save_chapter_outline(
        self, project_id: str, chapter_number: int, outline_data: Dict[str, Any]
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
                    chapter.chapter_outline = outline_data
                    session.commit()
                    logger.info(f"[Layer3] 章纲已保存: ch{chapter_number}")
                    return True
                logger.warning(f"[Layer3] 未找到第{chapter_number}章，无法保存章纲")
                return False
        except Exception as e:
            logger.error(f"[Layer3] 保存章纲失败: {e}")
            return False

# ── 模块级工具函数 ──


from pydantic import BaseModel, Field


class _ChapterOutlineSchema(BaseModel):
    """章纲结构化输出"""
    goal: str = Field(description="本章目标（20字内）")
    conflict: str = Field(description="本章核心冲突")
    key_scenes: List[str] = Field(description="关键场景（3~5个）")
    pov_character: str = Field(description="主视角角色")
    locations: List[str] = Field(description="出现地点")
    foreshadowing_plant: str = Field(default="", description="伏笔种植")
    foreshadowing_resolve: str = Field(default="", description="伏笔回收")
    word_budget: str = Field(default="3000-5000", description="字数预算")
    pacing_label: str = Field(default="quest", description="节奏类型: quest/fire/constellation")
    time_anchor: str = Field(default="", description="本章时间点")
    time_span: str = Field(default="", description="章内时间跨度")
    gap_with_prev: str = Field(default="", description="与上章时间间隔")
    countdown_status: str = Field(default="", description="倒计时状态")
    antagonist_level: str = Field(default="中", description="反派层级: 强/中/弱/无")


def _parse_json(text: str) -> dict:
    """解析 LLM 返回的 JSON，带正则兜底提取"""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r'\{[\s\S]*\}', text)
        if match:
            return json.loads(match.group())
        raise ValueError("无法从AI响应中提取JSON")


def _fallback_outline(chapter_number: int) -> Dict[str, Any]:
    """章纲生成失败时的兜底——提供有意义的默认值"""
    return {
        "goal": f"第{chapter_number}章核心剧情推进",
        "conflict": f"主角面临的第{chapter_number}章挑战",
        "key_scenes": [f"第{chapter_number}章关键场景"],
        "pov_character": "主角",
        "locations": ["待定"],
        "foreshadowing_plant": "",
        "foreshadowing_resolve": "",
        "word_budget": 3500,
        "pacing_label": "quest",
    }
