"""
角色状态追踪器（BRAINSTORM §11.2）
每章处理后检测角色状态变化，自动更新角色状态
"""

import json
from typing import Dict, Any, List, Optional
from datetime import datetime
from loguru import logger

from app.pydantic_models.character import CharacterStatus, StatusChange


class StatusTracker:
    """从章节内容检测角色状态变化"""

    # 状态变化模式（减少 LLM 调用时的描述成本）
    STATUS_TRANSITIONS = {
        "受伤": CharacterStatus.INJURED,
        "被击伤": CharacterStatus.INJURED,
        "受创": CharacterStatus.INJURED,
        "重伤": CharacterStatus.CRITICAL,
        "濒死": CharacterStatus.CRITICAL,
        "奄奄一息": CharacterStatus.CRITICAL,
        "死亡": CharacterStatus.DEAD,
        "陨落": CharacterStatus.DEAD,
        "牺牲": CharacterStatus.DEAD,
        "被杀": CharacterStatus.DEAD,
        "失踪": CharacterStatus.MISSING,
        "下落不明": CharacterStatus.MISSING,
        "消失": CharacterStatus.MISSING,
        "闭关": CharacterStatus.SECLUDED,
        "修炼": CharacterStatus.SECLUDED,
        "封印": CharacterStatus.SEALED,
        "被封印": CharacterStatus.SEALED,
        "被俘": CharacterStatus.CAPTURED,
        "被擒": CharacterStatus.CAPTURED,
        "恢复": CharacterStatus.HEALTHY,
        "痊愈": CharacterStatus.HEALTHY,
        "康复": CharacterStatus.HEALTHY,
        "出关": CharacterStatus.HEALTHY,
        "脱困": CharacterStatus.HEALTHY,
    }

    def __init__(self, llm_client=None):
        self.llm_client = llm_client
        logger.info("StatusTracker 初始化完成")

    async def detect_status_changes(
        self,
        chapter_content: str,
        chapter_number: int,
        characters: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """检测章节中角色状态变化，返回变更记录列表"""
        if not characters:
            return []

        alive_characters = [
            c for c in characters
            if c.get("status", CharacterStatus.HEALTHY.value) not in
               {CharacterStatus.DEAD.value, CharacterStatus.SEALED.value}
        ]
        if not alive_characters:
            return []

        # 先用规则快速检测
        heuristic_changes = self._heuristic_detect(chapter_content, chapter_number, alive_characters)
        if heuristic_changes:
            logger.info(f"规则检测到 {len(heuristic_changes)} 个状态变化")
            return heuristic_changes

        # 规则未命中时用 LLM 检测
        if self.llm_client:
            return await self._llm_detect(chapter_content, chapter_number, characters)

        return []

    def _heuristic_detect(
        self,
        content: str,
        chapter_number: int,
        characters: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """规则引擎快速检测状态变化"""
        changes = []
        char_map = {c["name"]: c for c in characters}

        for keyword, new_status in self.STATUS_TRANSITIONS.items():
            if keyword not in content:
                continue
            # 找到关键词附近的人名
            idx = content.find(keyword)
            nearby = content[max(0, idx - 30):idx + len(keyword) + 30]
            for name, char in char_map.items():
                if name in nearby:
                    current_status = char.get("status", CharacterStatus.HEALTHY.value)
                    if current_status != new_status.value:
                        changes.append({
                            "character_name": name,
                            "from_status": current_status,
                            "to_status": new_status.value,
                            "chapter_number": chapter_number,
                            "reason": f"第{chapter_number}章检测到关键词「{keyword}」",
                            "evidence": nearby.strip(),
                            "timestamp": datetime.now().isoformat(),
                            "is_manual": False,
                        })
                    break

        return changes

    async def _llm_detect(
        self,
        content: str,
        chapter_number: int,
        characters: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """LLM 检测状态变化（规则未命中时的补充）"""
        char_summary = "\n".join([
            f"- {c['name']}（当前状态：{c.get('status', 'healthy')}）"
            for c in characters[:20]
        ])

        prompt = f"""分析以下章节内容，检测角色状态是否发生变化。

## 已有角色
{char_summary}

## 状态类型
{', '.join(s.value for s in CharacterStatus)}

## 章节内容（前 2000 字）
{content[:2000]}

返回 JSON 数组（无变化则空数组）：
[{{"character_name": "名字", "from_status": "旧状态", "to_status": "新状态", "reason": "变化原因", "evidence": "原文片段(≤50字)"}}]
"""

        try:
            response = await self.llm_client.chat(
                messages=[
                    {"role": "system", "content": "你是角色状态检测器，只返回 JSON 数组。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                max_tokens=500,
            )
            data = self._parse_json(response)
            if isinstance(data, list):
                for item in data:
                    item["chapter_number"] = chapter_number
                    item["timestamp"] = datetime.now().isoformat()
                    item["is_manual"] = False
                return data
        except Exception as e:
            logger.warning(f"LLM 状态检测失败: {e}")

        return []

    def _parse_json(self, text: str):
        """解析 LLM 返回的 JSON"""
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        import re
        match = re.search(r'\[[\s\S]*\]', text)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass
        return []
