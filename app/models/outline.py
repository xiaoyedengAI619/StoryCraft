"""
大纲相关数据模型

面试考点：
1. 层次化数据结构设计
2. 递归数据结构
3. 版本控制设计
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime


class OutlineSection(BaseModel):
    """
    大纲章节

    面试考点：树形结构的设计
    - 可以嵌套子章节
    - 适用于多层级大纲
    """
    section_id: str = Field(..., description="章节 ID")
    title: str = Field(..., description="章节标题")
    summary: str = Field(..., description="章节摘要")
    key_events: List[str] = Field(
        default_factory=list,
        description="关键事件"
    )
    involved_characters: List[str] = Field(
        default_factory=list,
        description="涉及人物 ID"
    )
    order: int = Field(..., description="顺序")

    # 支持嵌套子章节
    subsections: List["OutlineSection"] = Field(
        default_factory=list,
        description="子章节"
    )


# 解决 Pydantic 的前向引用问题
OutlineSection.model_rebuild()


class Outline(BaseModel):
    """
    大纲

    面试考点：
    1. 如何设计可扩展的内容模型
    2. 版本控制的实现
    """
    outline_id: str = Field(..., description="大纲 ID")
    project_id: str = Field(..., description="所属项目 ID")

    # 基本信息
    title: str = Field(..., description="大纲标题")
    theme: str = Field(..., description="主题")
    core_conflict: str = Field(..., description="核心冲突")

    # 结构
    sections: List[OutlineSection] = Field(
        default_factory=list,
        description="章节列表"
    )

    # 元数据
    version: int = Field(1, description="版本号")
    is_ai_generated: bool = Field(True, description="是否 AI 生成")
    generation_prompt: Optional[str] = Field(
        None,
        description="生成时使用的提示词"
    )

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "outline_id": "outline_001",
                "project_id": "proj_001",
                "title": "剑道至尊大纲",
                "theme": "逆袭成长",
                "core_conflict": "主角从废材到剑道至尊的蜕变",
                "sections": [
                    {
                        "section_id": "sec_001",
                        "title": "第一卷：崛起",
                        "summary": "主角从废材开始逆袭",
                        "key_events": ["获得神秘传承", "突破境界"],
                        "involved_characters": ["char_001", "char_002"],
                        "order": 1,
                        "subsections": []
                    }
                ]
            }
        }
    )


class DetailedOutlineSection(BaseModel):
    """
    细纲章节

    面试考点：细纲与大纲的区别
    - 细纲更详细，包含具体场景和对话要点
    - 细纲是大纲的细化，不是简单的扩展
    """
    section_id: str = Field(..., description="章节 ID")
    outline_section_id: str = Field(..., description="对应的大纲章节 ID")

    title: str = Field(..., description="章节标题")
    summary: str = Field(..., description="详细摘要")

    # 详细内容
    scenes: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="场景列表",
        examples=[[{
            "scene_id": "scene_001",
            "location": "天剑宗山门",
            "time": "清晨",
            "characters": ["char_001", "char_002"],
            "description": "主角第一次来到宗门",
            "key_dialogues": ["你就是新来的弟子？"],
            "mood": "紧张、期待"
        }]]
    )

    character_development: Dict[str, str] = Field(
        default_factory=dict,
        description="人物发展",
        examples=[{"char_001": "从自卑到自信的转变"}]
    )

    plot_points: List[str] = Field(
        default_factory=list,
        description="情节要点"
    )

    foreshadowing: List[str] = Field(
        default_factory=list,
        description="伏笔"
    )

    order: int = Field(..., description="顺序")


class DetailedOutline(BaseModel):
    """细纲"""
    detailed_outline_id: str = Field(..., description="细纲 ID")
    project_id: str = Field(..., description="所属项目 ID")
    outline_id: str = Field(..., description="对应的大纲 ID")

    sections: List[DetailedOutlineSection] = Field(
        default_factory=list,
        description="细纲章节列表"
    )

    version: int = Field(1, description="版本号")
    is_ai_generated: bool = Field(True, description="是否 AI 生成")

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class ChapterOutline(BaseModel):
    """
    章纲

    面试考点：章纲的特点
    - 以单章为单位
    - 更具体的场景和对话
    - 直接指导正文写作
    """
    chapter_outline_id: str = Field(..., description="章纲 ID")
    project_id: str = Field(..., description="所属项目 ID")
    detailed_section_id: str = Field(..., description="对应的细纲章节 ID")

    chapter_number: int = Field(..., description="章节号")
    title: str = Field(..., description="章节标题")

    # 章节目标
    chapter_goal: str = Field(..., description="本章目标")
    hook: str = Field(..., description="开头钩子")
    cliffhanger: Optional[str] = Field(None, description="结尾悬念")

    # 详细场景
    scenes: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="场景详细列表"
    )

    # 写作要点
    writing_notes: List[str] = Field(
        default_factory=list,
        description="写作注意事项"
    )

    word_count_target: int = Field(
        2000,
        description="目标字数"
    )

    version: int = Field(1, description="版本号")
    is_ai_generated: bool = Field(True, description="是否 AI 生成")

    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class GenerateOutlineRequest(BaseModel):
    """生成大纲请求"""
    project_id: str = Field(..., description="项目 ID")
    user_input: Optional[str] = Field(
        None,
        description="用户补充输入"
    )
    regenerate: bool = Field(
        False,
        description="是否重新生成"
    )


class GenerateDetailedOutlineRequest(BaseModel):
    """生成细纲请求"""
    project_id: str = Field(..., description="项目 ID")
    outline_id: str = Field(..., description="大纲 ID")
    user_input: Optional[str] = Field(None, description="用户补充输入")


# ==================== 卷级（Volume）模型 ====================


class VolumeCreateRequest(BaseModel):
    """创建卷请求"""
    volume_number: int = Field(..., ge=1, description="卷号")
    title: str = Field(..., description="卷名")
    chapter_start: int = Field(..., ge=1, description="起始章节号")
    chapter_end: int = Field(..., ge=1, description="结束章节号")


class VolumeUpdateRequest(BaseModel):
    """更新卷请求"""
    title: Optional[str] = Field(None, description="卷名")
    chapter_start: Optional[int] = Field(None, ge=1, description="起始章节号")
    chapter_end: Optional[int] = Field(None, ge=1, description="结束章节号")


class VolumeBeatSheet(BaseModel):
    """卷节拍表"""
    core_conflict: str = Field(default="", description="核心冲突")
    climax: str = Field(default="", description="卷末高潮")
    promise: Dict[str, Any] = Field(default_factory=dict, description="开卷承诺：读者承诺+兑现类型")
    catalyst: Dict[str, Any] = Field(default_factory=dict, description="催化事件：事件+不可逆变化+目标")
    crisis_chain: List[Dict[str, Any]] = Field(default_factory=list, description="升级危机链（≥3节点）")
    mid_reversal: Dict[str, Any] = Field(default_factory=dict, description="中段反转：事件+新认知")
    lowest_point: Dict[str, Any] = Field(default_factory=dict, description="卷末最低谷：事件+代价+选择")
    payoff: Dict[str, Any] = Field(default_factory=dict, description="卷末兑现+新钩子")


class VolumeTimelineEntry(BaseModel):
    """卷时间线条目"""
    chapter: int = Field(..., description="章节号")
    time_anchor: str = Field(default="", description="时间锚点，如'末世第3天 黄昏'")
    chapter_span: str = Field(default="", description="章内时间跨度，如'4小时'")
    gap_with_prev: str = Field(default="", description="与上章时间间隔，如'跨夜'")


class VolumeResponse(BaseModel):
    """卷响应"""
    volume_id: str
    project_id: str
    volume_number: int
    title: str
    chapter_start: int
    chapter_end: int
    core_conflict: str = ""
    climax: str = ""
    promise: Dict[str, Any] = Field(default_factory=dict)
    catalyst: Dict[str, Any] = Field(default_factory=dict)
    crisis_chain: List[Dict[str, Any]] = Field(default_factory=list)
    mid_reversal: Dict[str, Any] = Field(default_factory=dict)
    lowest_point: Dict[str, Any] = Field(default_factory=dict)
    payoff: Dict[str, Any] = Field(default_factory=dict)
    timeline: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


# ==================== 设定集（WorldSetting）模型 ====================


class PowerSystemRealm(BaseModel):
    """力量体系境界"""
    realm: str = Field(..., description="境界名")
    layers: int = Field(ge=1, default=1, description="层数")
    description: str = Field(default="", description="描述")
    abilities: List[str] = Field(default_factory=list, description="可用能力/技能")


class FactionInfo(BaseModel):
    """势力信息"""
    name: str = Field(..., description="势力名")
    type: str = Field(default="", description="类型：宗门/家族/帝国/组织")
    influence: str = Field(default="", description="影响力范围")
    leader: str = Field(default="", description="领导者")
    description: str = Field(default="", description="势力描述")


class LocationInfo(BaseModel):
    """地点信息"""
    name: str = Field(..., description="地点名")
    type: str = Field(default="", description="类型：山脉/城市/秘境/宗门")
    description: str = Field(default="", description="描述")


class WorldSettingResponse(BaseModel):
    """世界观设定响应"""
    setting_id: str
    project_id: str
    world_name: str = ""
    world_description: str = ""
    power_system: List[Dict[str, Any]] = Field(default_factory=list)
    factions: List[Dict[str, Any]] = Field(default_factory=list)
    locations: List[Dict[str, Any]] = Field(default_factory=list)
    hard_rules: List[str] = Field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class WorldSettingUpdateRequest(BaseModel):
    """更新世界观设定请求"""
    world_name: Optional[str] = None
    world_description: Optional[str] = None
    power_system: Optional[List[Dict[str, Any]]] = None
    factions: Optional[List[Dict[str, Any]]] = None
    locations: Optional[List[Dict[str, Any]]] = None
    hard_rules: Optional[List[str]] = None


class GenerateChapterOutlineRequest(BaseModel):
    """生成章纲请求"""
    project_id: str = Field(..., description="项目 ID")
    detailed_outline_id: str = Field(..., description="细纲 ID")
    chapter_number: int = Field(..., description="章节号")
