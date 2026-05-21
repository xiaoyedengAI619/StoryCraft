"""
项目状态数据模型

定义了小说生成过程中的所有状态追踪模型：
- 追读力系统（钩子、爽点）
- 节奏控制（Strand Weave）
- 时间线管理
- 伏笔追踪
"""

from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional, Literal, Dict, ClassVar
from enum import Enum


# ==================== 追读力系统 ====================

class HookType(str, Enum):
    """钩子类型（6种）"""
    CRISIS = "危机钩"      # 危险逼近，必须立刻知道结果
    MYSTERY = "悬念钩"     # 未解之谜，想知道答案
    EMOTION = "情绪钩"     # 情感冲击，期待情绪释放
    CHOICE = "选择钩"      # 两难抉择，想知道选择
    DESIRE = "渴望钩"      # 期待奖励，想看到获得
    REVERSAL = "反转钩"    # 剧情反转，想知道真相


class HookStrength(str, Enum):
    """钩子强度"""
    STRONG = "strong"      # 必须立刻知道
    MEDIUM = "medium"      # 想知道但可等
    WEAK = "weak"          # 维持惯性


class Hook(BaseModel):
    """章末钩子"""
    type: HookType
    strength: HookStrength
    content: str = Field(description="钩子的具体内容")
    genre_fit: float = Field(ge=0, le=1, description="题材适配度")


class CoolPointType(str, Enum):
    """爽点类型（12种模式）"""
    FLEX_COUNTER = "装逼打脸"
    UNDERDOG_REVEAL = "扮猪吃虎"
    UNDERDOG_VICTORY = "越级反杀"
    AUTHORITY_CHALLENGE = "打脸权威"
    VILLAIN_DOWNFALL = "反派翻车"
    SWEET_SURPRISE = "甜蜜超预期"
    MISUNDERSTANDING_ELEVATION = "迪化误解"
    IDENTITY_REVEAL = "身份掉马"
    POWER_DISPLAY = "实力展示"
    REVENGE_SUCCESS = "复仇成功"
    TREASURE_GAIN = "获得宝物"
    BREAKTHROUGH = "境界突破"


class CoolPoint(BaseModel):
    """爽点"""
    type: CoolPointType
    quality: Literal["high", "medium", "low"]
    description: str = Field(description="爽点的具体描述")
    chapter_position: Optional[Literal["开头", "中间", "结尾"]] = Field(None, description="在章节中的位置：开头/中间/结尾")


# ==================== 节奏控制系统 ====================

class StrandType(str, Enum):
    """Strand 类型"""
    QUEST = "quest"              # 主线剧情，目标60%
    FIRE = "fire"                # 感情线，目标20%
    CONSTELLATION = "constellation"  # 世界观/日常，目标20%


class StrandRecord(BaseModel):
    """Strand 记录"""
    chapter: int
    strand: StrandType


class StrandTracker(BaseModel):
    """Strand 追踪器"""
    recent_chapters: List[StrandRecord] = Field(default_factory=list, description="最近章节的 Strand 记录")
    quest_streak: int = Field(0, description="Quest 连续章节数")
    fire_gap: int = Field(0, description="Fire 断档章节数")
    constellation_gap: int = Field(0, description="Constellation 断档章节数")
    warnings: List[str] = Field(default_factory=list, description="节奏预警")

    # 红线规则（类常量）
    MAX_QUEST_STREAK: ClassVar[int] = 5         # Quest 连续不超过5章
    MAX_FIRE_GAP: ClassVar[int] = 10            # Fire 断档不超过10章
    MAX_CONSTELLATION_GAP: ClassVar[int] = 15   # Constellation 断档不超过15章
    MAX_TRACK_HISTORY: ClassVar[int] = 20       # 最多追踪最近20章


# ==================== 时间线管理 ====================

class TimeAnchor(BaseModel):
    """时间锚点"""
    description: str = Field(description="时间描述，如：末世第3天 黄昏")
    timestamp: Optional[str] = Field(None, description="可选的时间戳")
    chapter: int = Field(description="对应的章节号")


class CountdownEvent(BaseModel):
    """倒计时事件"""
    name: str = Field(description="事件名称")
    remaining_days: int = Field(description="剩余天数")
    deadline_chapter: Optional[int] = Field(None, description="截止章节")
    priority: Literal["urgent", "high", "medium", "low"] = "medium"


class Timeline(BaseModel):
    """时间线"""
    current_time_anchor: TimeAnchor
    countdown_events: List[CountdownEvent] = Field(default_factory=list)
    time_span: Optional[str] = Field(None, description="总时间跨度")


# ==================== 伏笔管理 ====================

class ForeshadowingPriority(str, Enum):
    """伏笔优先级"""
    OVERDUE = "overdue"    # 已逾期
    URGENT = "urgent"      # 紧急（剩余 <= 5章）
    HIGH = "high"          # 高（剩余 <= 10章）
    MEDIUM = "medium"      # 中（剩余 <= 20章）
    LOW = "low"            # 低（剩余 > 20章）


class Foreshadowing(BaseModel):
    """伏笔"""
    id: str
    content: str = Field(description="伏笔内容")
    planted_chapter: int = Field(description="埋下的章节")
    target_chapter: int = Field(description="目标回收章节")
    resolved_chapter: Optional[int] = Field(None, description="实际回收章节")
    priority: ForeshadowingPriority = Field(description="优先级")
    remaining: int = Field(description="剩余章节数")
    tags: List[str] = Field(default_factory=list, description="标签")


# ==================== 章节元数据 ====================

class ChapterMeta(BaseModel):
    """章节元数据"""
    chapter_number: int
    hook: Hook
    cool_points: List[CoolPoint] = Field(default_factory=list)
    strand: StrandType
    ending_emotion: str = Field(description="章末情绪")
    word_count: int = Field(0, description="字数")
    generated_at: Optional[str] = Field(None, description="生成时间")


# ==================== 项目完整状态 ====================

class ProjectState(BaseModel):
    """项目完整状态"""
    project_id: str

    # 基础进度
    progress: Dict = Field(default_factory=dict, description="进度信息")
    protagonist_state: Dict = Field(default_factory=dict, description="主角状态")

    # 核心追踪系统
    strand_tracker: StrandTracker = Field(default_factory=StrandTracker)
    timeline: Optional[Timeline] = Field(None, description="时间线")
    foreshadowing: List[Foreshadowing] = Field(default_factory=list)

    # 章节元数据
    chapter_meta: Dict[int, ChapterMeta] = Field(default_factory=dict)

    # 统计信息
    total_chapters: int = 0
    total_words: int = 0

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "project_id": "proj_123",
                "progress": {"current_chapter": 10},
                "protagonist_state": {"level": 5, "location": "天元城"},
                "strand_tracker": {
                    "recent_chapters": [
                        {"chapter": 8, "strand": "quest"},
                        {"chapter": 9, "strand": "quest"},
                        {"chapter": 10, "strand": "fire"}
                    ],
                    "quest_streak": 2,
                    "fire_gap": 0,
                    "constellation_gap": 5,
                    "warnings": []
                },
                "total_chapters": 10,
                "total_words": 30000
            }
        }
    )
