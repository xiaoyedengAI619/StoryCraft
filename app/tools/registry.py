"""
工具注册表 — 权限标记 + 依赖声明 + 自动解析

每个工具注册项：
  tool:        可调用对象（@tool 装饰的函数）
  level:       权限级别 1=auto / 2=confirm / 3=double-confirm
  is_lightweight: 是否轻量查询（仅 Level 1 工具需要，用于快速通道判断）
"""

from typing import Any
from loguru import logger


# ── 工具依赖声明（requires / suggests）──
# requires: 缺少则自动插入到计划中
# suggests: 缺少则提示但不强制

TOOL_DEPENDENCIES: dict[str, dict[str, list[str]]] = {
    # 大纲工具（严格序列依赖）
    "generate_overall_outline": {"requires": ["create_project"], "suggests": []},
    "generate_volume_structure": {"requires": ["generate_overall_outline"], "suggests": []},
    "generate_chapter_outline": {
        "requires": ["generate_volume_structure"],
        "suggests": ["query_previous_chapters"],
    },
    # 写作工具
    "assemble_writing_context": {
        "requires": [],
        "suggests": ["query_previous_chapters", "query_character", "query_world_setting"],
    },
    "generate_chapter_content": {
        "requires": ["assemble_writing_context"],
        "suggests": [
            "query_previous_chapters", "query_character",
            "search_project_memory", "search_reference_knowledge",
        ],
    },
    # 后处理工具
    "save_chapter": {"requires": ["generate_chapter_content"], "suggests": []},
    "extract_entities": {"requires": ["save_chapter"], "suggests": []},
    "analyze_relationships": {"requires": ["extract_entities"], "suggests": []},
    "review_chapter_quality": {"requires": ["save_chapter"], "suggests": []},
    "review_genre_compliance": {"requires": ["save_chapter"], "suggests": []},
}

# ── 空注册表，由各工具模块填充 ──
TOOL_REGISTRY: dict[str, dict[str, Any]] = {}


def register_tool(
    name: str,
    tool: Any,
    level: int = 1,
    is_lightweight: bool | None = None,
) -> None:
    """注册工具到全局注册表"""
    if is_lightweight is None:
        is_lightweight = (level == 1)

    TOOL_REGISTRY[name] = {
        "tool": tool,
        "level": level,
        "is_lightweight": is_lightweight,
    }
    logger.debug(f"[ToolRegistry] 注册工具: {name} (Level {level})")


def get_tool(name: str) -> Any | None:
    """获取工具可调用对象"""
    entry = TOOL_REGISTRY.get(name)
    return entry["tool"] if entry else None


def get_level(name: str) -> int:
    """获取工具权限级别"""
    return TOOL_REGISTRY.get(name, {}).get("level", 99)


def get_tools_for_level(max_level: int) -> list[Any]:
    """获取所有 <= max_level 的工具"""
    tools = []
    for name, entry in TOOL_REGISTRY.items():
        if entry["level"] <= max_level:
            tools.append(entry["tool"])
    return tools


def resolve_tool_dependencies(requested_tools: list[str]) -> list[str]:
    """
    根据 requires 和 suggests 展开工具链。

    规则:
    1. requires 中缺失的工具 → 自动插入到依赖工具之前
    2. suggests 中的工具 → 标记为"建议"但不强制插入
    3. 递归解析：插入的工具自身的 requires 也展开
    4. 去重：同一工具不重复添加
    5. 环形依赖检测：最多递归 10 层
    """
    resolved: list[str] = []
    visited: set[str] = set()

    def add_with_deps(tool_name: str, depth: int = 0):
        if depth > 10:
            logger.error(f"[ToolDep] 环形依赖检测: {tool_name}")
            return
        if tool_name in visited:
            return
        visited.add(tool_name)

        deps = TOOL_DEPENDENCIES.get(tool_name, {})
        # 先插入 requires
        for dep in deps.get("requires", []):
            add_with_deps(dep, depth + 1)
        # 再插入自身
        resolved.append(tool_name)
        # suggests 不自动插入
        if deps.get("suggests"):
            logger.info(f"[ToolDep] '{tool_name}' 建议前置: {deps['suggests']}")

    for tool in requested_tools:
        add_with_deps(tool)

    # 稳定排序：Level 1 在前，Level 2/3 在后
    resolved.sort(key=lambda n: get_level(n))

    # 校验 requires 前后关系
    executed: set[str] = set()
    for tool in list(resolved):
        for dep in TOOL_DEPENDENCIES.get(tool, {}).get("requires", []):
            if dep not in executed:
                resolved.remove(dep)
                resolved.insert(resolved.index(tool), dep)
                logger.warning(f"[ToolDep] 排序修正: '{dep}' 移到 '{tool}' 之前")
        executed.add(tool)

    return resolved
