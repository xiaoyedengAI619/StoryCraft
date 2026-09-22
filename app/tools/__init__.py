"""
工具层 — LangChain @tool 装饰器 + 注册表 + 权限
"""

from .registry import (
    TOOL_REGISTRY,
    TOOL_DEPENDENCIES,
    register_tool,
    get_tool,
    get_level,
    get_tools_for_level,
    resolve_tool_dependencies,
)
from .query_tools import (
    query_character,
    query_world_setting,
    query_previous_chapters,
    query_relationships,
    search_project_memory,
    search_reference_knowledge,
    get_project_status,
    get_outline,
    get_chapter_detail,
    get_volume_structure,
    diagnose_story_health,
    set_services,
)
from .execute_tools import (
    create_project,
    assemble_writing_context,
    generate_chapter_content,
    save_chapter,
    extract_entities,
    analyze_relationships,
    review_chapter_quality,
    review_genre_compliance,
    generate_overall_outline,
    generate_volume_structure,
    generate_chapter_outline,
    update_outline,
    update_chapter_content,
    delete_chapter,
)
from .manage_tools import (
    update_character,
    update_world_setting,
    update_project_config,
    upload_reference_material,
    manage_references,
    delete_entity,
    rollback_chapter,
)
from .patch_tools import apply_chapter_patch

__all__ = [
    # 注册表
    "TOOL_REGISTRY",
    "TOOL_DEPENDENCIES",
    "register_tool",
    "get_tool",
    "get_level",
    "get_tools_for_level",
    "resolve_tool_dependencies",
    # L1 查询
    "query_character",
    "query_world_setting",
    "query_previous_chapters",
    "query_relationships",
    "search_project_memory",
    "search_reference_knowledge",
    "get_project_status",
    "get_outline",
    "get_chapter_detail",
    "get_volume_structure",
    "diagnose_story_health",
    "set_services",
    # L2 执行
    "create_project",
    "assemble_writing_context",
    "generate_chapter_content",
    "save_chapter",
    "extract_entities",
    "analyze_relationships",
    "review_chapter_quality",
    "review_genre_compliance",
    "generate_overall_outline",
    "generate_volume_structure",
    "generate_chapter_outline",
    "update_outline",
    "update_chapter_content",
    "delete_chapter",
    # L2/L3 管理
    "update_character",
    "update_world_setting",
    "update_project_config",
    "upload_reference_material",
    "manage_references",
    "delete_entity",
    "rollback_chapter",
    # L2 补丁式改写
    "apply_chapter_patch",
]
