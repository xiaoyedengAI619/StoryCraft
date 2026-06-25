"""
设定集管理器（Setting Manager）
负责世界观设定、力量体系、势力格局的结构化存储与读取
支持"设定即物理"防幻觉机制
"""

import uuid
from typing import Optional, List, Dict, Any
from datetime import datetime
from loguru import logger

from app.db import DatabaseManager, WorldSetting as DBWorldSetting


class SettingManager:
    """设定集管理器"""

    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
        logger.info("设定集管理器初始化完成")

    async def get_world_setting(self, project_id: str) -> Optional[Dict[str, Any]]:
        """获取项目的世界观设定"""
        try:
            with self.db.get_session() as session:
                setting = (
                    session.query(DBWorldSetting)
                    .filter_by(project_id=project_id)
                    .first()
                )
                if not setting:
                    return None
                return self._to_dict(setting)
        except Exception as e:
            logger.error(f"获取世界观设定失败: {e}")
            return None

    @staticmethod
    def _normalize_list(val) -> List[str]:
        """确保列表内元素都是字符串，防止 AI 返回对象数组"""
        if not val:
            return []
        result = []
        for v in val:
            if isinstance(v, str):
                result.append(v)
            elif isinstance(v, dict):
                result.append(v.get("name", v.get("title", str(v)[:50])))
            else:
                result.append(str(v) if v else "")
        return result

    async def create_or_update_world_setting(
        self,
        project_id: str,
        data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """创建或更新世界观设定"""
        try:
            with self.db.get_session() as session:
                setting = (
                    session.query(DBWorldSetting)
                    .filter_by(project_id=project_id)
                    .first()
                )
                if setting:
                    # 更新
                    if "world_name" in data:
                        setting.world_name = data["world_name"]
                    if "world_description" in data:
                        setting.world_description = data["world_description"]
                    if "power_system" in data:
                        setting.power_system = data["power_system"]
                    if "factions" in data:
                        setting.factions = self._normalize_list(data["factions"])
                    if "locations" in data:
                        setting.locations = self._normalize_list(data["locations"])
                    if "hard_rules" in data:
                        setting.hard_rules = self._normalize_list(data["hard_rules"])
                    setting.updated_at = datetime.now()
                else:
                    # 创建
                    setting = DBWorldSetting(
                        setting_id=f"ws_{uuid.uuid4().hex[:8]}",
                        project_id=project_id,
                        world_name=data.get("world_name", ""),
                        world_description=data.get("world_description", ""),
                        power_system=data.get("power_system", []),
                        factions=self._normalize_list(data.get("factions", [])),
                        locations=self._normalize_list(data.get("locations", [])),
                        hard_rules=self._normalize_list(data.get("hard_rules", [])),
                    )
                    session.add(setting)
                session.commit()
                return self._to_dict(setting)
        except Exception as e:
            logger.error(f"保存世界观设定失败: {e}")
            raise

    async def get_hard_rules(self, project_id: str) -> List[str]:
        """获取硬规则列表（"设定即物理"的核心数据）"""
        try:
            with self.db.get_session() as session:
                setting = (
                    session.query(DBWorldSetting)
                    .filter_by(project_id=project_id)
                    .first()
                )
                if not setting:
                    return []
                return setting.hard_rules or []
        except Exception as e:
            logger.error(f"获取硬规则失败: {e}")
            return []

    async def update_hard_rules(
        self,
        project_id: str,
        hard_rules: List[str],
    ) -> List[str]:
        """更新硬规则"""
        try:
            with self.db.get_session() as session:
                setting = (
                    session.query(DBWorldSetting)
                    .filter_by(project_id=project_id)
                    .first()
                )
                if setting:
                    setting.hard_rules = hard_rules
                    setting.updated_at = datetime.now()
                else:
                    setting = DBWorldSetting(
                        setting_id=f"ws_{uuid.uuid4().hex[:8]}",
                        project_id=project_id,
                        hard_rules=hard_rules,
                    )
                    session.add(setting)
                session.commit()
                return setting.hard_rules or []
        except Exception as e:
            logger.error(f"更新硬规则失败: {e}")
            return []

    async def get_power_system_context(self, project_id: str) -> str:
        """生成力量体系文本摘要（供 ContextAgent 使用）"""
        try:
            with self.db.get_session() as session:
                setting = (
                    session.query(DBWorldSetting)
                    .filter_by(project_id=project_id)
                    .first()
                )
                if not setting or not setting.power_system:
                    return ""

                power = setting.power_system
                # 兼容 JSON 字符串（旧数据可能未解析）
                if isinstance(power, str):
                    import json
                    power = json.loads(power)
                if not isinstance(power, list):
                    return ""

                lines = ["## 力量体系约束"]
                for realm in power:
                    name = realm.get("realm", "?")
                    desc = realm.get("description", "")
                    abilities = realm.get("abilities", [])
                    lines.append(f"- {name}: {desc}")
                    if abilities:
                        lines.append(f"  可用: {', '.join(abilities)}")

                rules = setting.hard_rules or []
                if rules:
                    lines.append("\n## 硬规则")
                    for rule in rules:
                        lines.append(f"- {rule}")

                return "\n".join(lines)
        except Exception as e:
            logger.warning(f"生成力量体系上下文失败: {e}")
            return ""

    # ── 内部方法 ──

    def _to_dict(self, setting: DBWorldSetting) -> Dict[str, Any]:
        return {
            "setting_id": setting.setting_id,
            "project_id": setting.project_id,
            "world_name": setting.world_name or "",
            "world_description": setting.world_description or "",
            "power_system": setting.power_system or [],
            "factions": setting.factions or [],
            "locations": setting.locations or [],
            "hard_rules": setting.hard_rules or [],
            "created_at": setting.created_at.isoformat() if setting.created_at else None,
            "updated_at": setting.updated_at.isoformat() if setting.updated_at else None,
        }
