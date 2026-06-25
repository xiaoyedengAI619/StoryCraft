"""
工具权限管理器 - 3 级权限模型

Level 1 — auto：只读查询，Agent 自主调用，无需用户确认
Level 2 — confirm：写入操作，需用户确认后执行
Level 3 — double-confirm：破坏性操作，需二次确认
"""

from enum import IntEnum
from typing import Any


class PermissionLevel(IntEnum):
    AUTO = 1             # 只读查询，无需确认
    CONFIRM = 2          # 写入操作，需确认
    DOUBLE_CONFIRM = 3   # 破坏性操作，需二次确认


class PermissionManager:
    """统一管理工具权限级别和用户确认状态"""

    def __init__(self):
        self._confirmed_actions: set[str] = set()
        self._double_confirmed: set[str] = set()

    def get_level(self, tool_name: str, registry: dict[str, dict[str, Any]]) -> PermissionLevel:
        """获取工具的权限级别"""
        info = registry.get(tool_name, {})
        level = info.get("level", 1)
        return PermissionLevel(level)

    def is_auto(self, tool_name: str, registry: dict[str, dict[str, Any]]) -> bool:
        """工具是否为自动级别（无需确认）"""
        return self.get_level(tool_name, registry) == PermissionLevel.AUTO

    def needs_confirmation(self, tool_name: str, registry: dict[str, dict[str, Any]]) -> bool:
        """工具是否需要用户确认"""
        return self.get_level(tool_name, registry) >= PermissionLevel.CONFIRM

    def needs_double_confirm(self, tool_name: str, registry: dict[str, dict[str, Any]]) -> bool:
        """工具是否需要二次确认"""
        return self.get_level(tool_name, registry) >= PermissionLevel.DOUBLE_CONFIRM

    def confirm(self, action_key: str):
        """标记操作为已确认"""
        self._confirmed_actions.add(action_key)

    def double_confirm(self, action_key: str):
        """标记操作为已二次确认"""
        self._double_confirmed.add(action_key)

    def is_confirmed(self, action_key: str) -> bool:
        return action_key in self._confirmed_actions

    def is_double_confirmed(self, action_key: str) -> bool:
        return action_key in self._double_confirmed

    def reset(self):
        """重置所有确认状态"""
        self._confirmed_actions.clear()
        self._double_confirmed.clear()


permission_manager = PermissionManager()
