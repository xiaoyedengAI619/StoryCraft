"""
RelationshipAgent —— 角色互动分析 Agent
每章生成后自动分析角色互动，更新关系的情感、阶段和互动摘要
"""

import json
import re
import uuid
from typing import Dict, Any, List, Optional
from loguru import logger

from app.ai_core.llm_client import LLMClient
from app.ai_core.relationship_signals import signal_model
from app.services.entity_manager import EntityManager


class RelationshipAgent:
    """角色互动分析 Agent —— 单次 LLM 调用，全角色关系提取"""

    def __init__(self, llm_client: LLMClient, entity_manager: EntityManager):
        self.llm_client = llm_client
        self.entity_manager = entity_manager
        logger.info("RelationshipAgent 初始化完成")

    async def process_chapter(
        self,
        project_id: str,
        chapter_id: str,
        chapter_number: int,
        chapter_content: str,
        known_entities: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """
        分析章节中的角色互动并更新关系数据

        Args:
            project_id: 项目 ID
            chapter_id: 章节 ID
            chapter_number: 章节号
            chapter_content: 章节内容
            known_entities: 已知角色列表

        Returns:
            关系更新汇总
        """
        if known_entities is None:
            try:
                known_entities = await self.entity_manager.list_entities(
                    project_id=project_id, entity_type="character"
                )
            except Exception:
                known_entities = []

        if not known_entities:
            logger.info("无已知角色，跳过关系分析")
            return {"updated": 0, "interactions": []}

        # 构建 prompt 并调用 LLM
        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(
            chapter_content, known_entities, chapter_number
        )

        try:
            response = await self.llm_client.generate(
                prompt=user_prompt,
                system_prompt=system_prompt,
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            interactions = self._parse_interactions(response)
        except Exception as e:
            logger.error(f"RelationshipAgent LLM 调用失败: {e}")
            return {"updated": 0, "interactions": [], "error": str(e)}

        # 更新数据库
        updated = 0
        for interaction in interactions:
            try:
                entity_a_name = interaction.get("entity_a", "")
                entity_b_name = interaction.get("entity_b", "")

                entity_a_id = await self._resolve_entity(project_id, entity_a_name, known_entities)
                entity_b_id = await self._resolve_entity(project_id, entity_b_name, known_entities)

                if not entity_a_id or not entity_b_id:
                    continue

                await self._upsert_relationship(
                    project_id=project_id,
                    chapter_id=chapter_id,
                    chapter_number=chapter_number,
                    entity_a_id=entity_a_id,
                    entity_b_id=entity_b_id,
                    interaction=interaction,
                )
                updated += 1
            except Exception as e:
                logger.warning(f"更新关系失败 ({interaction.get('entity_a', '?')}↔{interaction.get('entity_b', '?')}): {e}")

        logger.info(f"RelationshipAgent: 分析了 {len(interactions)} 对互动，更新了 {updated} 条关系")
        return {"updated": updated, "interactions": interactions}

    async def _resolve_entity(
        self, project_id: str, name: str, known_entities: List[Dict]
    ) -> Optional[str]:
        """根据名称或别名解析实体 ID"""
        for e in known_entities:
            if e.get("name") == name:
                return e["entity_id"]
            for alias in (e.get("aliases", []) or []):
                alias_text = alias if isinstance(alias, str) else alias.get("alias", "")
                if alias_text == name:
                    return e["entity_id"]

        # 回退：尝试模糊匹配
        result = await self.entity_manager.find_entity_by_name(project_id, name, "character")
        if result:
            return result["entity_id"]
        return None

    async def _upsert_relationship(
        self,
        project_id: str,
        chapter_id: str,
        chapter_number: int,
        entity_a_id: str,
        entity_b_id: str,
        interaction: Dict,
    ):
        """创建或更新关系记录"""
        # 查找现有关系
        existing = await self.entity_manager.find_relationship(
            project_id, entity_a_id, entity_b_id
        )

        # 构建情感数据（含 P0 多信号模型得分）
        # 收集已知的互动和出场信息用于信号计算
        known_interactions = interaction.get("_all_interactions", [])
        known_appearances = interaction.get("_appearances", {})
        known_relationships = interaction.get("_all_relationships", [])
        signals = signal_model.compute_all_signals(
            entity_a=entity_a_id,
            entity_b=entity_b_id,
            interactions=known_interactions,
            appearances=known_appearances,
            all_relationships=known_relationships,
        )
        mutual_emotion = {
            "a→b": {
                "emotion": interaction.get("a_to_b_emotion", ""),
                "intensity": interaction.get("a_to_b_intensity", 0.5),
            },
            "b→a": {
                "emotion": interaction.get("b_to_a_emotion", ""),
                "intensity": interaction.get("b_to_a_intensity", 0.5),
            },
            "_signals": signals,
        }

        old_summary = ""
        if existing:
            old_summary = (existing.get("interaction_summary") or "") + "\n"
            rel_id = existing["relationship_id"]
            # 更新关系强度
            delta = interaction.get("strength_delta", 0)
            await self.entity_manager.update_relationship_fields(
                relationship_id=rel_id,
                updates={
                    "mutual_emotion": mutual_emotion,
                    "interaction_summary": f"{old_summary}第{chapter_number}章: {interaction.get('summary', '')}",
                    "evolution_stage": interaction.get("stage", existing.get("evolution_stage", "")),
                    "last_interaction_chapter": chapter_number,
                    "strength": min(1.0, max(0.0, (existing.get("strength", 0.5) or 0.5) + delta)),
                },
            )
            # 创建事件
            try:
                await self.entity_manager.update_relationship_strength(
                    relationship_id=rel_id,
                    chapter_id=chapter_id,
                    event_type=interaction.get("event_type", "strengthen"),
                    strength_change=delta,
                    description=interaction.get("summary", ""),
                )
            except Exception as e:
                logger.warning(f"关系事件记录失败（非致命）: {e}")
        else:
            rel_type = interaction.get("relationship_type", "friend")
            description = f"第{chapter_number}章: {interaction.get('summary', '')}"
            rel_id = await self.entity_manager.create_relationship(
                project_id=project_id,
                entity_a_id=entity_a_id,
                entity_b_id=entity_b_id,
                relationship_type=rel_type,
                strength=min(1.0, max(0.0, 0.5 + interaction.get("strength_delta", 0))),
                description=description,
            )
            # 为新建关系补全新字段
            if rel_id:
                await self.entity_manager.update_relationship_fields(
                    relationship_id=rel_id,
                    updates={
                        "mutual_emotion": mutual_emotion,
                        "interaction_summary": description,
                        "evolution_stage": interaction.get("stage", "初识"),
                        "last_interaction_chapter": chapter_number,
                    },
                )

    def _build_system_prompt(self) -> str:
        return """你是小说角色关系分析专家。你的任务是识别章节中所有角色之间的互动，分析双向情绪和关系变化。

## 分析维度

1. **互动识别**：哪些角色在本章有交互（对话、战斗、合作、冲突等）
2. **双向情绪**：A对B的情绪是什么？B对A的情绪是什么？（如：感激、敌视、欣赏、嫉妒、保护欲、愧疚……）
3. **情绪强度**：0-1 量化每方的情绪强度
4. **关系阶段**：初识 → 熟悉 → 朋友/师徒/恋人/对立 → 深度关系……识别当前处于哪个阶段
5. **阶段变化**：本章是否推动了关系阶段变化？
6. **强度变化**：关系是加强了还是削弱了？（delta: -0.3 到 +0.3）

## 输出格式
请严格按照以下 JSON 格式输出（不要包含 markdown 代码块标记）：
```json
{
  "interactions": [
    {
      "entity_a": "角色A名称",
      "entity_b": "角色B名称",
      "relationship_type": "friend/enemy/lover/family/mentor/rival",
      "a_to_b_emotion": "感激",
      "a_to_b_intensity": 0.9,
      "b_to_a_emotion": "欣赏",
      "b_to_a_intensity": 0.85,
      "stage": "师徒",
      "stage_changed": false,
      "event_type": "strengthen/weaken/conflict/reconcile",
      "strength_delta": 0.05,
      "summary": "一句话简述本章互动"
    }
  ]
}
```

注意：
- 只输出本章实际发生了交互的角色对
- 情绪名用中文（如"感激"、"敌视"、"嫉妒"、"崇拜"、"愧疚"、"保护欲"、"依赖"）
- 强度0.5为中性，0.8+为强烈，0.3-为淡漠
- 没有互动的角色对不要输出
"""

    def _build_user_prompt(
        self,
        chapter_content: str,
        known_entities: List[Dict],
        chapter_number: int,
    ) -> str:
        entities_text = "\n".join([
            f"- {e['name']} ({e.get('entity_type', 'character')})"
            for e in known_entities if e.get("entity_type") == "character"
        ])

        # 取章节前 3000 字作为分析基础
        content_sample = chapter_content[:3000] if len(chapter_content) > 3000 else chapter_content

        return f"""## 任务：分析第 {chapter_number} 章的角色互动

### 已知角色
{entities_text}

### 章节内容
{content_sample}

请识别本章中所有发生交互的角色对，分析双向情绪和关系变化，按 JSON 格式输出。"""

    @staticmethod
    def _parse_interactions(response: str) -> List[Dict]:
        try:
            data = json.loads(response)
        except json.JSONDecodeError:
            match = re.search(r'\{.*\}', response, re.DOTALL)
            if match:
                try:
                    data = json.loads(match.group())
                except json.JSONDecodeError:
                    return []
            else:
                return []
        return data.get("interactions", [])
