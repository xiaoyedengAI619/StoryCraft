"""
数据模型模块

包含项目中所有的数据结构定义
"""

from .character import (
    Character,
    CharacterAppearance,
    CharacterPersonality,
    CharacterBackground,
    CharacterAbilities,
    CharacterRelationship,
    CharacterArc,
    CharacterNarrativeFunction,
    CharacterRole,
    CharacterStatus,
    CharacterImportance,
    StatusChange,
    RelationshipType
)

from .project import (
    NovelProject,
    ProjectStatus,
    ProjectConfig,
    GenreType,
    TimeSettingType
)

from .outline import (
    Outline,
    DetailedOutline,
    ChapterOutline,
    OutlineSection,
    VolumeCreateRequest,
    VolumeUpdateRequest,
    VolumeBeatSheet,
    VolumeTimelineEntry,
    VolumeResponse,
    PowerSystemRealm,
    FactionInfo,
    LocationInfo,
    WorldSettingResponse,
    WorldSettingUpdateRequest,
)

__all__ = [
    # Character models
    "Character",
    "CharacterAppearance",
    "CharacterPersonality",
    "CharacterBackground",
    "CharacterAbilities",
    "CharacterRelationship",
    "CharacterArc",
    "CharacterNarrativeFunction",
    "CharacterRole",
    "CharacterStatus",
    "CharacterImportance",
    "StatusChange",
    "RelationshipType",

    # Project models
    "NovelProject",
    "ProjectStatus",
    "ProjectConfig",
    "GenreType",
    "TimeSettingType",

    # Outline models
    "Outline",
    "DetailedOutline",
    "ChapterOutline",
    "OutlineSection",

    # Volume models
    "VolumeCreateRequest",
    "VolumeUpdateRequest",
    "VolumeBeatSheet",
    "VolumeTimelineEntry",
    "VolumeResponse",

    # WorldSetting models
    "PowerSystemRealm",
    "FactionInfo",
    "LocationInfo",
    "WorldSettingResponse",
    "WorldSettingUpdateRequest",
]
