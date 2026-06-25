"""
Layer 2: 分卷结构生成器 (VolumeStructureGenerator)

输入: OverallOutline + volume_plan（来自大纲生成器）
输出: 每卷的节拍表（crisis_chain/mid_reversal/lowest_point/payoff）+ 时间线

卷的创建、章节范围分配基于 volume_plan，不依赖 LLM 决定。
"""

from typing import Dict, Any, List, Optional
from loguru import logger


class VolumeStructureGenerator:
    """Layer 2: 分卷结构生成器 —— 节拍表和时间线细化"""

    def __init__(self, llm_client, db_manager=None, volume_manager=None):
        self.llm_client = llm_client
        self.db = db_manager
        self.volume_mgr = volume_manager
        logger.info("[Layer2] 分卷结构生成器初始化完成")

    async def generate(
        self,
        project_id: str,
        overall_outline: Dict[str, Any],
        volume_plan: List[Dict[str, Any]],
        target_chapters: int = 100,
    ) -> Dict[str, Any]:
        """基于 volume_plan 创建卷并生成节拍表

        Args:
            project_id: 项目ID
            overall_outline: 总纲全量
            volume_plan: 分卷草稿 [{volume_title, story_phase, approx_chapters, summary, key_events, character_focus, ending_hook}]
            target_chapters: 总章数

        Returns:
            {volumes: [...], beat_sheets: {...}}
        """
        if not volume_plan:
            volume_plan = self._default_volume_plan(target_chapters)

        # 解析 approx_chapters → 整数范围
        parsed = []
        for i, vp in enumerate(volume_plan):
            start, end = self._parse_chapter_range(vp.get("approx_chapters", ""), i, len(volume_plan), target_chapters)
            parsed.append({**vp, "_start": start, "_end": end})

        # 持久化：先清旧卷
        if self.volume_mgr:
            try:
                with self.volume_mgr.db.get_session() as session:
                    from app.db.models import Volume as VolModel
                    session.query(VolModel).filter_by(project_id=project_id).delete()
                    session.commit()
            except Exception as e:
                logger.warning(f"[Layer2] 清理旧卷失败: {e}")

        # 创建卷（基础信息来自 volume_plan）
        created = []
        for vp in parsed:
            vol = await self._create_or_update_volume(
                project_id=project_id,
                volume_number=vp.get("_idx", parsed.index(vp) + 1) if "_idx" in vp else parsed.index(vp) + 1,
                title=vp.get("volume_title", f"第{parsed.index(vp)+1}卷"),
                chapter_start=vp["_start"],
                chapter_end=vp["_end"],
                story_phase=vp.get("story_phase", ""),
                summary=vp.get("summary", ""),
                ending_hook=vp.get("ending_hook", ""),
            )
            created.append(vol)

        # 批量生成节拍表和时间线
        beat_sheet_result = await self._generate_beat_sheets(
            overall_outline=overall_outline,
            volumes=created,
            volume_plan=parsed,
            target_chapters=target_chapters,
        )

        logger.info(f"[Layer2] 分卷生成完成: {len(created)} 卷")
        return {"volumes": created, "beat_sheets": beat_sheet_result}

    def _parse_chapter_range(self, approx, idx: int, total_vols: int, total_chapters: int) -> tuple:
        """解析 approx_chapters 如 '1~300章' 或 300 → (start, end)"""
        import re
        if not isinstance(approx, str):
            approx = str(approx)
        match = re.search(r'(\d+)\s*[~\-]\s*(\d+)', approx)
        if match:
            return int(match.group(1)), int(match.group(2))
        # 兜底均分
        size = total_chapters // total_vols
        start = idx * size + 1
        end = (idx + 1) * size if idx < total_vols - 1 else total_chapters
        return start, end

    async def _create_or_update_volume(
        self, project_id, volume_number, title, chapter_start, chapter_end,
        story_phase="", summary="", ending_hook="",
    ) -> Dict[str, Any]:
        if self.volume_mgr:
            try:
                vol = await self.volume_mgr.create_volume(
                    project_id=project_id,
                    volume_number=volume_number,
                    title=title,
                    chapter_start=chapter_start,
                    chapter_end=chapter_end,
                )
                vol["_story_phase"] = story_phase
                vol["_summary"] = summary
                vol["_ending_hook"] = ending_hook
                return vol
            except Exception as e:
                logger.error(f"[Layer2] 卷{volume_number}创建失败: {e}")
        return {
            "volume_id": f"vol_plan_{volume_number}",
            "volume_number": volume_number, "title": title,
            "chapter_start": chapter_start, "chapter_end": chapter_end,
        }

    async def _generate_beat_sheets(
        self,
        overall_outline: Dict[str, Any],
        volumes: List[Dict[str, Any]],
        volume_plan: List[Dict[str, Any]],
        target_chapters: int,
    ) -> Dict[str, Any]:
        """为每卷生成节拍表 + 时间线（LLM 细化）"""
        total_wan = (getattr(overall_outline, 'target_word_count', 0) or 
                     overall_outline.get('target_word_count', 0) or 0) // 10000

        prompt = f"""你是小说节拍表规划师。根据总纲和分卷草稿，为每一卷生成详细节拍表和时间线。

## 总纲
{overall_outline}

## 分卷草稿
{volume_plan}

## 要求
为每卷生成以下内容，格式为 JSON 对象 {{\"beat_sheets\": [...]}}：
- volume_number: 卷序号
- crisis_chain: [{{
    "crisis": "本卷内的关键危机",
    "resolution": "主角如何解决"
  }}] 至少 3 个
- mid_reversal: {{
    "event": "中段反转事件（情节突然转向）",
    "impact": "对主角和故事走向的影响"
  }}
- lowest_point: {{
    "event": "至暗时刻",
    "description": "主角最绝望的处境（详细描述）"
  }}
- payoff: {{
    "setup": "在前文埋下的伏笔",
    "payoff": "在本卷中的回报"
  }}
- timeline: [{{
    "event": "关键时间节点事件",
    "span": "事件持续时间"
  }}] 至少 3 个

## JSON 输出样例
{{\"beat_sheets\": [{{
  \"volume_number\": 1,
  \"crisis_chain\": [{{\"crisis\": \"...\", \"resolution\": \"...\"}}],
  \"mid_reversal\": {{\"event\": \"...\", \"impact\": \"...\"}},
  \"lowest_point\": {{\"event\": \"...\", \"description\": \"...\"}},
  \"payoff\": {{\"setup\": \"...\", \"payoff\": \"...\"}},
  \"timeline\": [{{\"event\": \"...\", \"span\": \"...\"}}]
}}]}}"""

        try:
            raw = await self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "你是专业节拍表规划师，只返回JSON，不要加解释文字。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7, max_tokens=8192,
                response_format={"type": "json_object"},
            )
            from app.core.json_parser import parse_json
            parsed = parse_json(raw)
            beat_sheets = parsed.get("beat_sheets", []) if isinstance(parsed, dict) else []

            # 存入 Volume 表
            for bs in beat_sheets:
                vn = bs.get("volume_number", 0)
                vol = volumes[vn - 1] if 0 < vn <= len(volumes) else None
                if vol:
                    await self._update_volume_beats(None, vol["volume_id"], bs)

            return {"beat_sheets": beat_sheets}
        except Exception as e:
            logger.warning(f"[Layer2] 节拍表生成失败: {e}")
            return {}

    async def _update_volume_beats(self, project_id: str, volume_id: str, data: dict) -> None:
        """更新卷的节拍表和时间线"""
        if not self.db:
            return
        try:
            from app.db.models import Volume as VolumeModel
            with self.db.get_session() as session:
                vol = session.query(VolumeModel).filter_by(volume_id=volume_id).first()
                if vol:
                    vol.crisis_chain = data.get("crisis_chain") or vol.crisis_chain or []
                    vol.mid_reversal = data.get("mid_reversal") or vol.mid_reversal or {}
                    vol.lowest_point = data.get("lowest_point") or vol.lowest_point or {}
                    vol.payoff = data.get("payoff") or vol.payoff or {}
                    vol.timeline = data.get("timeline") or vol.timeline or []
                    # 从 volume_plan 或 LLM 输出中补充核心字段
                    vol.core_conflict = data.get("core_conflict") or vol.core_conflict or ""
                    vol.climax = data.get("climax") or vol.climax or ""
                    session.commit()
        except Exception as e:
            logger.warning(f"[Layer2] 节拍表更新失败: {e}")

    @staticmethod
    def _default_volume_plan(total: int) -> list:
        """兜底分卷草稿"""
        stages = ["开幕", "发展", "转折", "低谷", "崛起", "决战", "收官"]
        n = min(7, max(3, total // 50))
        size = total // n
        return [
            {
                "volume_title": f"{stages[i % len(stages)]}篇",
                "story_phase": stages[i % len(stages)].lower(),
                "approx_chapters": f"{i * size + 1}~{min((i+1) * size, total)}章",
                "summary": f"{stages[i % len(stages)]}阶段",
                "key_events": [], "character_focus": [], "ending_hook": "",
            }
            for i in range(n)
        ]
