"""
字数控制与节奏预测（BRAINSTORM §10）
- AI 字数预评估：生成前预估算本章字数
- 大纲节奏预测：为章节段落分配字数预算
- 生成时字数控制：min/max_words + 后处理截断
"""

import json
import asyncio
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass, field
from loguru import logger


@dataclass
class WordBudget:
    """字数预算"""
    chapter_number: int
    chapter_range: str            # "1-3", "4-10" 等
    target_min: int = 2500
    target_max: int = 5000
    suggested: int = 3500
    density: str = "normal"       # tight/normal/loose
    arc_stage: str = ""           # opening/development/climax/resolution


class WordCountController:
    """字数控制器：预估 + 节奏分配 + 生成约束"""

    # 默认节奏密度配置（每段大纲的字数策略）
    DENSITY_CONFIG = {
        "opening":   {"words_per_scene": 800,  "scenes": 3, "desc": "密集，快速建立世界观"},
        "development": {"words_per_scene": 1200, "scenes": 3, "desc": "展开，正常叙事节奏"},
        "climax":    {"words_per_scene": 1000, "scenes": 4, "desc": "紧凑，多场景快速切换"},
        "resolution": {"words_per_scene": 600,  "scenes": 2, "desc": "简短，收尾过渡"},
    }

    def __init__(self, llm_client=None):
        self.llm_client = llm_client
        logger.info("WordCountController 初始化完成")

    # ── 10.1 AI 字数预评估 ──

    async def estimate_word_count(
        self,
        outline_info: Dict[str, Any],
        chapter_number: int,
        characters_count: int = 0,
    ) -> Dict[str, Any]:
        """预评估本章预计字数（轻量 LLM 调用）"""
        # 先用规则快速估算
        heuristic = self._heuristic_estimate(outline_info, characters_count)
        if self.llm_client:
            try:
                llm_estimate = await self._llm_estimate(outline_info, chapter_number, characters_count)
                # 合并结果（LLM 为主，规则兜底）
                return {**heuristic, **llm_estimate}
            except Exception as e:
                logger.warning(f"LLM 字数预评估失败，使用规则估算: {e}")
        return heuristic

    def _heuristic_estimate(
        self,
        outline: Dict[str, Any],
        characters_count: int,
    ) -> Dict[str, Any]:
        """规则引擎快速估算字数"""
        # 场景数估算
        scenes = max(1, outline.get("scene_count", 3))
        # 角色对话量估算（每个角色约 200-400 字对话）
        char_dialogue = max(1, characters_count) * 300
        # 描述/动作文字
        description = scenes * 800
        # 冲突场景额外字数
        conflict_bonus = 500 if outline.get("conflict") and outline["conflict"] != "未指定" else 0
        # 战斗场景额外字数
        battle_bonus = 800 if outline.get("antagonist_level") and outline["antagonist_level"] != "无" else 0

        estimated = char_dialogue + description + conflict_bonus + battle_bonus
        estimated = max(1500, min(8000, estimated))

        return {
            "estimated": estimated,
            "range_min": max(1500, estimated - 800),
            "range_max": min(8000, estimated + 800),
            "method": "heuristic",
            "breakdown": {
                "dialogue": char_dialogue,
                "description": description,
                "conflict_bonus": conflict_bonus,
                "battle_bonus": battle_bonus,
            },
        }

    async def _llm_estimate(
        self,
        outline: Dict[str, Any],
        chapter_number: int,
        characters_count: int,
    ) -> Dict[str, Any]:
        """LLM 预评估字数"""
        prompt = f"""评估以下大纲章节的预计字数。

大纲：
- 目标：{outline.get('goal', '未指定')}
- 阻力：{outline.get('obstacle', '未指定')}
- 冲突：{outline.get('conflict', '无')}
- 反派等级：{outline.get('antagonist_level', '无')}
- 出场角色数：{characters_count}

返回 JSON：
{{"estimated": 3500, "range_min": 2800, "range_max": 4200, "reason": "简短理由(≤30字)"}}
"""
        response = await self.llm_client.chat(
            messages=[
                {"role": "system", "content": "你是小说字数预估器，只返回JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=150,
        )
        try:
            data = json.loads(response)
            return {"method": "llm", **data}
        except json.JSONDecodeError:
            import re
            match = re.search(r'\{[\s\S]*\}', response)
            if match:
                return {"method": "llm", **json.loads(match.group())}
        return {}

    # ── 10.2 大纲级节奏预测 ──

    def predict_rhythm(
        self,
        total_chapters: int,
        min_words: int = 2500,
        max_words: int = 5000,
    ) -> List[WordBudget]:
        """为整个大纲分配章节字数预算"""
        budgets = []

        # 自动划分节奏段
        opening_end = max(1, int(total_chapters * 0.05))       # 5% 开篇
        dev1_end = max(opening_end + 1, int(total_chapters * 0.30))  # 30% 前期发展
        climax1_center = int(total_chapters * 0.45)            # 45% 小高潮
        dev2_end = max(climax1_center + 1, int(total_chapters * 0.70))  # 70% 后期发展
        climax_center = int(total_chapters * 0.85)             # 85% 大高潮
        # 剩余为结局

        def _budget(stage: str, chapters: int, base: int, density: str) -> WordBudget:
            return WordBudget(
                chapter_number=0,
                chapter_range="",
                target_min=base - 500,
                target_max=base + 1000,
                suggested=base,
                density=density,
                arc_stage=stage,
            )

        for ch in range(1, total_chapters + 1):
            if ch <= opening_end:
                budget = _budget("opening", ch, 2800, "tight")
                budget.chapter_range = f"1-{opening_end}"
            elif ch <= dev1_end:
                budget = _budget("development", ch, 3500, "normal")
                budget.chapter_range = f"{opening_end + 1}-{dev1_end}"
            elif ch == climax1_center:
                budget = _budget("climax", ch, 4000, "tight")
                budget.chapter_range = f"高潮节点 #{ch}"
            elif ch <= dev2_end:
                budget = _budget("development", ch, 3500, "normal")
                budget.chapter_range = f"{climax1_center + 1}-{dev2_end}"
            elif ch == climax_center:
                budget = _budget("climax", ch, 5000, "tight")
                budget.chapter_range = f"大高潮 #{ch}"
            else:
                budget = _budget("resolution", ch, 2500, "loose")
                budget.chapter_range = f"{dev2_end + 1}-{total_chapters}"

            budget.chapter_number = ch
            budget.target_min = max(min_words, budget.target_min)
            budget.target_max = min(max_words, budget.target_max)
            budgets.append(budget)

        return budgets

    def get_budget_for_chapter(self, budgets: List[WordBudget], chapter_number: int) -> Optional[WordBudget]:
        """获取特定章节的字数预算"""
        for b in budgets:
            if b.chapter_number == chapter_number:
                return b
        return None

    # ── 10.3 生成时字数控制 ──

    def build_word_constraint(
        self,
        budget: Optional[WordBudget] = None,
        min_words: int = 2500,
        max_words: int = 5000,
    ) -> str:
        """构建嵌入 prompt 的字数约束指令"""
        if budget:
            min_words = budget.target_min
            max_words = budget.target_max

        return (
            f"**字数要求**：本章字数严格控制在 {min_words}-{max_words} 字之间。"
            f"目标字数 {budget.suggested if budget else (min_words + max_words) // 2} 字。"
            f"{'节奏密度：' + budget.density + '。' if budget else ''}"
            f"不要过度展开次要情节，聚焦核心冲突。"
        )

    def truncate_to_word_limit(
        self,
        content: str,
        max_words: int = 5000,
    ) -> str:
        """后处理：超出最大字数时截断到合理断点"""
        if len(content) <= max_words:
            return content

        truncated = content[:max_words]
        # 尝试在段落结束处截断
        last_break = max(
            truncated.rfind("\n\n"),
            truncated.rfind("\r\n\r\n"),
        )
        if last_break > max_words * 0.8:
            return truncated[:last_break] + "\n\n（未完待续...）"

        # 尝试在句末截断
        for punct in ["。", "！", "？", "…"]:
            last_sentence = truncated.rfind(punct)
            if last_sentence > max_words * 0.85:
                return truncated[:last_sentence + 1]

        return truncated + "…"
