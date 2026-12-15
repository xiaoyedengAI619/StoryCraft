"""
实体管理器
负责管理项目中的所有实体（人物、地点、物品、势力）
实现防幻觉机制：别名映射、关系图谱、状态追踪
"""

import asyncio
import uuid
from typing import Optional, List, Dict, Any
from datetime import datetime
from loguru import logger

from app.db import (
    DatabaseManager,
    Entity,
    Alias,
    Relationship,
    RelationshipEvent,
    StateChange,
    Appearance
)

# 别名，兼容代码中使用 EntityModel 的地方
EntityModel = Entity

# ── 实体类型白名单与别名归一 ──
# 全项目都是按精确字符串过滤的（list_entities(entity_type="character")，关系分析、
# 故事诊断、审查链路也都写死 "character"/"location"/"item"/"faction"）。
# 如果模型把类型写成"角色""人物""Character"，实体照样落库，但**永远查不到它**：
# 角色名单里没有、关系分析忽略、审查拿不到人设 —— 静默的数据不一致。
ENTITY_TYPES = ("character", "location", "item", "faction", "organization", "concept", "event")

_ENTITY_TYPE_ALIASES = {
    "角色": "character", "人物": "character", "主角": "character", "配角": "character",
    "角色卡": "character", "person": "character", "characters": "character",
    "地点": "location", "位置": "location", "场景": "location", "地方": "location",
    "locations": "location", "place": "location",
    "物品": "item", "道具": "item", "装备": "item", "宝物": "item", "物件": "item",
    "items": "item", "object": "item",
    "势力": "faction", "阵营": "faction", "门派": "faction", "家族": "faction", "宗族": "faction",
    "组织": "organization", "公司": "organization", "organisation": "organization",
    "organizations": "organization",
    "概念": "concept", "设定": "concept", "规则": "concept", "能力": "concept",
    "体系": "concept", "concepts": "concept",
    "事件": "event", "剧情": "event", "events": "event",
}


def normalize_entity_type(raw: str) -> "tuple[str, bool]":
    """把实体类型归一到白名单。

    Returns:
        (归一后的类型, 是否在白名单内)。未知类型原样返回并置 False，
        由调用方决定是拒绝（工具层给模型纠正机会）还是告警后继续（兜底路径）。
    """
    text = str(raw or "").strip().lower()
    if not text:
        return "character", False
    if text in ENTITY_TYPES:
        return text, True
    if text in _ENTITY_TYPE_ALIASES:
        return _ENTITY_TYPE_ALIASES[text], True
    return text, False


class EntityManager:
    """实体管理器"""

    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
        logger.info("实体管理器初始化完成")

    async def create_entity(
        self,
        project_id: str,
        entity_type: str,
        name: str,
        description: Optional[str] = None,
        attributes: Optional[Dict[str, Any]] = None,
        first_appearance_chapter: Optional[int] = None
    ) -> str:
        """
        创建实体

        Args:
            project_id: 项目 ID
            entity_type: 实体类型（character/location/item/faction）
            name: 实体名称
            description: 实体描述
            attributes: 实体属性（JSON）
            first_appearance_chapter: 首次出场章节

        Returns:
            entity_id: 实体 ID
        """
        try:
            # 类型归一：把"角色/人物/Character"等写法收敛到白名单，
            # 否则按类型过滤的代码路径（角色名单、关系、审查）永远看不到这个实体。
            raw_type = entity_type
            entity_type, known_type = normalize_entity_type(entity_type)
            if not known_type:
                logger.warning(
                    f"[Entity] 未知实体类型 '{raw_type}'（已按原样保存）："
                    f"按 {ENTITY_TYPES} 过滤的路径将查不到它，建议改用白名单取值"
                )

            entity_id = f"{entity_type[:4]}_{uuid.uuid4().hex[:8]}"

            with self.db.get_session() as session:
                # 幂等：同一项目里同类型同名已存在就返回它，不再造一条重复实体。
                # 为什么必要：创建实体是"写新行"，重放/重启后重复执行不会像改正文那样
                # 撞版本冲突，而是**悄悄多出一个同名实体**（后续按名字查会命中哪一条不确定）。
                existing = (
                    session.query(EntityModel)
                    .filter_by(project_id=project_id, entity_type=entity_type, name=name)
                    .first()
                )
                if existing:
                    logger.info(
                        f"[Entity] {name}({entity_type}) 已存在，复用 {existing.entity_id}"
                        f"（未重复创建）"
                    )
                    return existing.entity_id

                entity = Entity(
                    entity_id=entity_id,
                    project_id=project_id,
                    entity_type=entity_type,
                    name=name,
                    description=description,
                    attributes=attributes or {},
                    first_appearance_chapter=first_appearance_chapter
                )
                session.add(entity)

            logger.info(f"实体创建成功: {name} ({entity_id})")
            return entity_id

        except Exception as e:
            logger.error(f"创建实体失败: {e}")
            raise

    # ── 状态机：热点管理 ──

    async def mark_appearance(self, entity_id: str, chapter_number: int) -> bool:
        """标记实体在指定章节出场"""
        try:
            with self.db.get_session() as session:
                entity = session.query(EntityModel).filter_by(entity_id=entity_id).first()
                if entity:
                    entity.last_appearance_chapter = max(entity.last_appearance_chapter or 0, chapter_number)
                    if chapter_number >= (entity.last_appearance_chapter or 0) - 3:
                        entity.is_hot = True
                    session.commit()
                    return True
            return False
        except Exception as e:
            logger.warning(f"标记出场失败: {e}")
            return False

    async def get_hot_entities(self, project_id: str, entity_type: str = None) -> List[Dict[str, Any]]:
        """获取热点实体（is_hot=True + status != dead/destroyed），按优先级排序"""
        try:
            with self.db.get_session() as session:
                q = session.query(EntityModel).filter(
                    EntityModel.project_id == project_id,
                    EntityModel.is_hot == True,
                    ~EntityModel.status.in_(["dead", "destroyed", "archived"]),
                )
                if entity_type:
                    q = q.filter(EntityModel.entity_type == entity_type)
                
                entities = q.order_by(EntityModel.last_appearance_chapter.desc()).limit(20).all()
                result = []
                for e in entities:
                    result.append({
                        "entity_id": e.entity_id,
                        "name": e.name,
                        "entity_type": e.entity_type,
                        "status": e.status or "active",
                        "priority": self._calc_priority(e),
                    })
                # 按优先级降序
                result.sort(key=lambda x: x["priority"], reverse=True)
                return result[:8]  # 最多 8 个
        except Exception as e:
            logger.warning(f"获取热点实体失败: {e}")
            return []

    def _calc_priority(self, entity) -> int:
        """计算实体加载优先级"""
        score = 0
        if entity.is_hot: score += 10
        if entity.last_appearance_chapter:
            score += max(0, 8 - (0 if not entity.last_appearance_chapter else 0))  # 简化：热点已+10
        if entity.status in ("active", "alive"): score += 5
        return score

    async def get_active_rules(self, project_id: str, chapter_number: int) -> List[str]:
        """获取当前章节生效的世界规则"""
        try:
            with self.db.get_session() as session:
                from app.db.models import WorldRule
                rules = session.query(WorldRule).filter(
                    WorldRule.project_id == project_id,
                    WorldRule.is_active == True,
                ).all()
                result = []
                for r in rules:
                    # scope 过滤
                    if r.scope == "global":
                        result.append(f"- {r.content}（违反：{r.consequence}）" if r.consequence else f"- {r.content}")
                    elif r.scope == "volume":
                        result.append(f"[本卷限定] {r.content}")
                    elif r.scope == "chapter":
                        try:
                            if int(r.scope_ref) == chapter_number:
                                result.append(f"[本章限定] {r.content}")
                        except ValueError:
                            pass
                return result[:8]
        except Exception as e:
            logger.warning(f"获取世界规则失败: {e}")
            return []

    async def get_entity(
        self,
        entity_id: str
    ) -> Optional[Dict[str, Any]]:
        """获取实体详情"""
        try:
            with self.db.get_session() as session:
                entity = session.query(Entity).filter_by(entity_id=entity_id).first()
                if not entity:
                    return None

                # 获取别名
                aliases = session.query(Alias).filter_by(entity_id=entity_id).all()

                return {
                    "entity_id": entity.entity_id,
                    "project_id": entity.project_id,
                    "entity_type": entity.entity_type,
                    "name": entity.name,
                    "description": entity.description,
                    "attributes": entity.attributes,
                    "first_appearance_chapter": entity.first_appearance_chapter,
                    "aliases": [{"alias": a.alias, "context": a.context} for a in aliases],
                    "created_at": entity.created_at.isoformat()
                }

        except Exception as e:
            logger.error(f"获取实体失败: {e}")
            return None

    async def list_entities(
        self,
        project_id: str,
        entity_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        获取项目的所有实体

        Args:
            project_id: 项目 ID
            entity_type: 实体类型过滤（可选）
        """
        try:
            with self.db.get_session() as session:
                query = session.query(Entity).filter_by(project_id=project_id)
                if entity_type:
                    query = query.filter_by(entity_type=entity_type)

                entities = query.all()

                result = []
                for entity in entities:
                    # 获取别名
                    aliases = session.query(Alias).filter_by(entity_id=entity.entity_id).all()

                    result.append({
                        "entity_id": entity.entity_id,
                        "entity_type": entity.entity_type,
                        "name": entity.name,
                        "description": entity.description,
                        "attributes": entity.attributes,
                        "first_appearance_chapter": entity.first_appearance_chapter,
                        "aliases": [a.alias for a in aliases]
                    })

                return result

        except Exception as e:
            logger.error(f"获取实体列表失败: {e}")
            return []

    async def find_entity_by_name(
        self,
        project_id: str,
        name: str,
        entity_type: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        ?????????? DataAgent ????
        """
        try:
            normalized_name = (name or "").strip()
            if not normalized_name:
                return None

            def _query_entity():
                with self.db.get_session() as session:
                    query = session.query(Entity).filter_by(
                        project_id=project_id,
                        name=normalized_name
                    )
                    if entity_type:
                        query = query.filter_by(entity_type=entity_type)

                    entity = query.first()
                    if not entity:
                        return None

                    return {
                        "entity_id": entity.entity_id,
                        "project_id": entity.project_id,
                        "entity_type": entity.entity_type,
                        "name": entity.name,
                        "description": entity.description,
                        "attributes": entity.attributes,
                        "first_appearance_chapter": entity.first_appearance_chapter,
                    }

            # ?????????????? SQLAlchemy ???
            return await asyncio.to_thread(_query_entity)

        except Exception as e:
            logger.error(f"?????????: {e}")
            return None

    async def add_alias(
        self,
        entity_id: str,
        alias: str,
        context: Optional[str] = None
    ) -> bool:
        """
        为实体添加别名

        Args:
            entity_id: 实体 ID
            alias: 别名（如"老李"、"李总"）
            context: 使用场景
        """
        try:
            alias_id = f"alias_{uuid.uuid4().hex[:8]}"

            with self.db.get_session() as session:
                alias_obj = Alias(
                    alias_id=alias_id,
                    entity_id=entity_id,
                    alias=alias,
                    context=context
                )
                session.add(alias_obj)

            logger.info(f"别名添加成功: {alias} -> {entity_id}")
            return True

        except Exception as e:
            logger.error(f"添加别名失败: {e}")
            return False

    async def resolve_alias(
        self,
        project_id: str,
        alias: str
    ) -> Optional[str]:
        """
        解析别名，返回实体 ID

        Args:
            project_id: 项目 ID
            alias: 别名

        Returns:
            entity_id: 实体 ID（如果找到）
        """
        try:
            with self.db.get_session() as session:
                # 先尝试精确匹配别名
                alias_obj = session.query(Alias).join(Entity).filter(
                    Entity.project_id == project_id,
                    Alias.alias == alias
                ).first()

                if alias_obj:
                    return alias_obj.entity_id

                # 如果没找到，尝试匹配实体名称
                entity = session.query(Entity).filter_by(
                    project_id=project_id,
                    name=alias
                ).first()

                if entity:
                    return entity.entity_id

                return None

        except Exception as e:
            logger.error(f"解析别名失败: {e}")
            return None

    async def create_relationship(
        self,
        project_id: str,
        source_entity_id: str = "",
        target_entity_id: str = "",
        relation_type: str = "",
        strength: float = 0.5,
        stage: Optional[str] = None,
        emotion: Optional[Dict[str, Any]] = None,
        summary: str = "",
        # 向后兼容旧参数名
        entity_a_id: str = "",
        entity_b_id: str = "",
        relationship_type: str = "",
        description: Optional[str] = None,
    ) -> str:
        """创建实体关系，支持 Phase 2 扩展字段"""
        try:
            # 兼容旧参数名
            src_id = source_entity_id or entity_a_id
            tgt_id = target_entity_id or entity_b_id
            rel_type = relation_type or relationship_type

            if not src_id or not tgt_id:
                raise ValueError("source_entity_id 和 target_entity_id 不能为空")

            relationship_id = f"rel_{uuid.uuid4().hex[:8]}"

            with self.db.get_session() as session:
                relationship = Relationship(
                    relationship_id=relationship_id,
                    project_id=project_id,
                    entity_a_id=src_id,
                    entity_b_id=tgt_id,
                    relationship_type=rel_type,
                    strength=strength,
                    description=description or summary,
                    evolution_stage=stage,
                    mutual_emotion=emotion,
                    interaction_summary=summary,
                )
                session.add(relationship)

            logger.info(f"关系创建成功: {src_id} <-> {tgt_id} ({rel_type})")
            return relationship_id

        except Exception as e:
            logger.error(f"创建关系失败: {e}")
            raise

    async def get_entity_relationships(
        self,
        entity_id: str
    ) -> List[Dict[str, Any]]:
        """获取实体的所有关系"""
        try:
            with self.db.get_session() as session:
                # 查询该实体作为 A 或 B 的所有关系
                relationships = session.query(Relationship).filter(
                    (Relationship.entity_a_id == entity_id) |
                    (Relationship.entity_b_id == entity_id)
                ).all()

                result = []
                for rel in relationships:
                    # 确定对方实体
                    other_entity_id = rel.entity_b_id if rel.entity_a_id == entity_id else rel.entity_a_id
                    other_entity = session.query(Entity).filter_by(entity_id=other_entity_id).first()

                    result.append({
                        "relationship_id": rel.relationship_id,
                        "other_entity": {
                            "entity_id": other_entity.entity_id,
                            "name": other_entity.name,
                            "entity_type": other_entity.entity_type
                        },
                        "relationship_type": rel.relationship_type,
                        "strength": rel.strength,
                        "description": rel.description
                    })

                return result

        except Exception as e:
            logger.error(f"获取实体关系失败: {e}")
            return []

    async def update_relationship_strength(
        self,
        relationship_id: str,
        chapter_id: str,
        event_type: str,
        strength_change: float,
        description: Optional[str] = None
    ) -> bool:
        """
        更新关系强度（记录关系演化事件）

        Args:
            relationship_id: 关系 ID
            chapter_id: 章节 ID
            event_type: 事件类型（strengthen/weaken/conflict/reconcile）
            strength_change: 强度变化（-1 到 1）
            description: 事件描述
        """
        try:
            event_id = f"event_{uuid.uuid4().hex[:8]}"

            with self.db.get_session() as session:
                # 更新关系强度
                relationship = session.query(Relationship).filter_by(
                    relationship_id=relationship_id
                ).first()

                if not relationship:
                    return False

                relationship.strength = max(0.0, min(1.0, relationship.strength + strength_change))

                # 记录事件
                event = RelationshipEvent(
                    event_id=event_id,
                    relationship_id=relationship_id,
                    chapter_id=chapter_id,
                    event_type=event_type,
                    description=description,
                    strength_change=strength_change
                )
                session.add(event)

            logger.info(f"关系强度更新: {relationship_id} ({strength_change:+.2f})")
            return True

        except Exception as e:
            logger.error(f"更新关系强度失败: {e}")
            return False

    async def record_state_change(
        self,
        entity_id: str,
        chapter_id: str,
        change_type: str,
        old_value: Optional[str],
        new_value: str,
        description: Optional[str] = None
    ) -> bool:
        """
        记录实体状态变化

        Args:
            entity_id: 实体 ID
            chapter_id: 章节 ID
            change_type: 变化类型（location/status/emotion/ability）
            old_value: 旧值
            new_value: 新值
            description: 变化描述
        """
        try:
            change_id = f"change_{uuid.uuid4().hex[:8]}"

            with self.db.get_session() as session:
                state_change = StateChange(
                    change_id=change_id,
                    entity_id=entity_id,
                    chapter_id=chapter_id,
                    change_type=change_type,
                    old_value=old_value,
                    new_value=new_value,
                    description=description
                )
                session.add(state_change)

            logger.info(f"状态变化记录: {entity_id} {change_type} {old_value} -> {new_value}")
            return True

        except Exception as e:
            logger.error(f"记录状态变化失败: {e}")
            return False

    async def get_entity_state_history(
        self,
        entity_id: str,
        change_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """获取实体的状态变化历史"""
        try:
            with self.db.get_session() as session:
                query = session.query(StateChange).filter_by(entity_id=entity_id)
                if change_type:
                    query = query.filter_by(change_type=change_type)

                changes = query.order_by(StateChange.created_at.desc()).all()

                return [{
                    "change_id": c.change_id,
                    "chapter_id": c.chapter_id,
                    "change_type": c.change_type,
                    "old_value": c.old_value,
                    "new_value": c.new_value,
                    "description": c.description,
                    "created_at": c.created_at.isoformat()
                } for c in changes]

        except Exception as e:
            logger.error(f"获取状态历史失败: {e}")
            return []

    async def get_entity_current_state(
        self,
        entity_id: str
    ) -> Dict[str, Any]:
        """
        获取实体的当前状态（最新的状态变化）

        Returns:
            {
                "location": "最新位置",
                "status": "最新状态",
                "emotion": "最新情绪",
                "ability": "最新能力"
            }
        """
        try:
            with self.db.get_session() as session:
                state = {}

                for change_type in ["location", "status", "emotion", "ability"]:
                    latest_change = session.query(StateChange).filter_by(
                        entity_id=entity_id,
                        change_type=change_type
                    ).order_by(StateChange.created_at.desc()).first()

                    if latest_change:
                        state[change_type] = latest_change.new_value

                return state

        except Exception as e:
            logger.error(f"获取当前状态失败: {e}")
            return {}

    async def update_entity(
        self,
        entity_id: str,
        updates: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        更新实体信息

        Args:
            entity_id: 实体 ID
            updates: 要更新的字段字典

        Returns:
            更新后的实体字典，失败返回 None
        """
        try:
            with self.db.get_session() as session:
                entity = session.query(Entity).filter_by(entity_id=entity_id).first()
                if not entity:
                    logger.warning(f"实体不存在: {entity_id}")
                    return None

                # 更新允许的字段
                allowed_fields = ["name", "description", "attributes", "entity_type", "status"]
                for field in allowed_fields:
                    if field in updates:
                        setattr(entity, field, updates[field])

                logger.info(f"实体更新成功: {entity_id}")
                return await self.get_entity(entity_id)

        except Exception as e:
            logger.error(f"更新实体失败: {e}")
            return None

    async def update_character_status(
        self,
        entity_id: str,
        new_status: str,
        chapter_id: str = "",
        reason: str = "",
        force: bool = False,
    ) -> bool:
        """更新角色状态（含防误改保护）"""
        try:
            entity = await self.get_entity(entity_id)
            if not entity:
                return False

            # 防误改：锁定的状态不可被 AI 修改
            attrs = entity.get("attributes", {})
            if attrs.get("status_locked") and not force:
                logger.info(f"角色 {entity['name']} 状态已锁定，跳过自动更新")
                return False

            old_status = attrs.get("status", "healthy")
            if old_status == new_status:
                return False

            # 更新 attributes 中的 status
            attrs["status"] = new_status
            await self.update_entity(entity_id, {"attributes": attrs})

            # 记录到 state_change 表
            if chapter_id:
                await self.record_state_change(
                    entity_id=entity_id,
                    chapter_id=chapter_id,
                    change_type="status",
                    old_value=old_status,
                    new_value=new_status,
                    description=reason,
                )

            logger.info(f"角色状态更新: {entity['name']} {old_status} → {new_status}")
            return True
        except Exception as e:
            logger.error(f"更新角色状态失败: {e}")
            return False

    async def delete_entity(
        self,
        entity_id: str
    ) -> bool:
        """
        删除实体（级联删除别名、关系、状态变化）

        Args:
            entity_id: 实体 ID

        Returns:
            是否成功
        """
        try:
            with self.db.get_session() as session:
                # 删除别名
                session.query(Alias).filter_by(entity_id=entity_id).delete()
                # 删除关系
                session.query(Relationship).filter(
                    (Relationship.entity_a_id == entity_id) |
                    (Relationship.entity_b_id == entity_id)
                ).delete()
                # 删除状态变化
                session.query(StateChange).filter_by(entity_id=entity_id).delete()
                # 删除出场记录
                session.query(Appearance).filter_by(entity_id=entity_id).delete()
                # 删除实体本身
                result = session.query(Entity).filter_by(entity_id=entity_id).delete()

                if result:
                    logger.info(f"实体已删除: {entity_id}")
                    return True
                else:
                    logger.warning(f"实体不存在: {entity_id}")
                    return False

        except Exception as e:
            logger.error(f"删除实体失败: {e}")
            return False

    # ============================================================
    # Phase 2 新增：关系升级方法
    # ============================================================

    async def find_relationship(
        self,
        project_id: str,
        entity_a_id: str,
        entity_b_id: str,
    ) -> Optional[Dict[str, Any]]:
        """查找两个实体之间的现有关系（方向无关）"""
        try:
            with self.db.get_session() as session:
                rel = session.query(Relationship).filter(
                    Relationship.project_id == project_id,
                    (
                        (Relationship.entity_a_id == entity_a_id) &
                        (Relationship.entity_b_id == entity_b_id)
                    ) | (
                        (Relationship.entity_a_id == entity_b_id) &
                        (Relationship.entity_b_id == entity_a_id)
                    )
                ).first()

                if not rel:
                    return None

                return {
                    "relationship_id": rel.relationship_id,
                    "relationship_type": rel.relationship_type,
                    "strength": rel.strength,
                    "description": rel.description,
                    "mutual_emotion": rel.mutual_emotion,
                    "interaction_summary": rel.interaction_summary,
                    "evolution_stage": rel.evolution_stage,
                    "last_interaction_chapter": rel.last_interaction_chapter,
                }
        except Exception as e:
            logger.error(f"查找关系失败: {e}")
            return None

    async def update_relationship_fields(
        self,
        relationship_id: str,
        updates: Dict[str, Any],
    ) -> bool:
        """直接更新关系表的任意字段"""
        try:
            with self.db.get_session() as session:
                rel = session.query(Relationship).filter_by(
                    relationship_id=relationship_id
                ).first()
                if not rel:
                    return False

                for field, value in updates.items():
                    if hasattr(rel, field):
                        setattr(rel, field, value)

            logger.debug(f"关系字段更新: {relationship_id} {list(updates.keys())}")
            return True
        except Exception as e:
            logger.error(f"更新关系字段失败: {e}")
            return False

    async def get_project_relationships(
        self,
        project_id: str,
    ) -> List[Dict[str, Any]]:
        """获取项目所有关系"""
        try:
            with self.db.get_session() as session:
                from app.db import Relationship as DBRelationship
                rels = session.query(DBRelationship).filter_by(
                    project_id=project_id
                ).all()
                return [
                    {
                        "relationship_id": r.relationship_id,
                        "project_id": r.project_id,
                        "source_entity_id": r.entity_a_id,
                        "target_entity_id": r.entity_b_id,
                        "relation_type": r.relationship_type,
                        "strength": r.strength,
                        "stage": getattr(r, "evolution_stage", None),
                        "emotion": getattr(r, "mutual_emotion", None),
                        "summary": getattr(r, "interaction_summary", None),
                    }
                    for r in rels
                ]
        except Exception as e:
            logger.error(f"获取项目关系列表失败: {e}")
            return []

    async def get_all_relationships_graph(
        self,
        project_id: str,
    ) -> Dict[str, Any]:
        """
        获取项目的关系图数据（nodes + edges），供前端可视化

        Returns:
            {"nodes": [...], "edges": [...]}
        """
        try:
            with self.db.get_session() as session:
                # 获取所有角色实体作为节点
                entities = session.query(Entity).filter_by(
                    project_id=project_id, entity_type="character"
                ).all()

                nodes = []
                entity_ids = set()
                for e in entities:
                    nodes.append({
                        "id": e.entity_id,
                        "name": e.name,
                        "type": e.entity_type,
                        "description": e.description or "",
                    })
                    entity_ids.add(e.entity_id)

                # 获取所有涉及这些实体的关系
                all_rels = session.query(Relationship).filter(
                    Relationship.project_id == project_id,
                    Relationship.entity_a_id.in_(entity_ids),
                    Relationship.entity_b_id.in_(entity_ids),
                ).all()

                edges = []
                for rel in all_rels:
                    edges.append({
                        "id": rel.relationship_id,
                        "source": rel.entity_a_id,
                        "target": rel.entity_b_id,
                        "type": rel.relationship_type,
                        "strength": rel.strength or 0.5,
                        "stage": rel.evolution_stage or "",
                        "emotion": rel.mutual_emotion or {},
                        "summary": rel.interaction_summary or "",
                        "last_chapter": rel.last_interaction_chapter,
                    })

                return {"nodes": nodes, "edges": edges}
        except Exception as e:
            logger.error(f"获取关系图数据失败: {e}")
            return {"nodes": [], "edges": []}
