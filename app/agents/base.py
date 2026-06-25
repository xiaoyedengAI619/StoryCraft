"""
Agent 基类 — 所有 Agent 的抽象基类
"""

from abc import ABC, abstractmethod
from typing import Any


class BaseAgent(ABC):
    """Agent 基类，定义统一接口"""

    def __init__(self, name: str = ""):
        self.name = name or self.__class__.__name__

    @abstractmethod
    async def initialize(self) -> None:
        """初始化 Agent 资源"""
        ...

    @abstractmethod
    async def shutdown(self) -> None:
        """清理 Agent 资源"""
        ...

    def __repr__(self) -> str:
        return f"<{self.name}>"
