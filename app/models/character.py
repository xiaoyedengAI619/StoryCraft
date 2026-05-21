"""
人物相关数据模型

面试考点：
1. Pydantic 的使用和数据验证
2. 枚举类型的应用
3. 嵌套模型的设计
4. Optional 和默认值的处理
"""

from typing import Optional, List
from pydantic import BaseModel, Field, ConfigDict
from enum import Enum


class CharacterRole(str, Enum):
    """
    人物角色类型

    面试可能问：为什么继承 str 和 Enum？
    答：继承 str 使枚举值可以直接序列化为 JSON，方便 API 传输
    """
    PROTAGONIST = "protagonist"  # 主角
    ANTAGONIST = "antagonist"    # 反派
    SUPPORTING = "supporting"    # 配角
    MINOR = "minor"              # 次要角色


class CharacterStatus(str, Enum):
    """角色当前状态（BRAINSTORM §11.1）"""
    HEALTHY = "healthy"        # 健康
    INJURED = "injured"        # 受伤
    CRITICAL = "critical"      # 重伤
    DEAD = "dead"              # 死亡
    MISSING = "missing"        # 失踪
    SECLUDED = "secluded"      # 闭关/修炼中
    SEALED = "sealed"          # 封印
    CAPTURED = "captured"      # 被俘

    @classmethod
    def unavailable_for_scene(cls) -> set["CharacterStatus"]:
        """不能出场的状态集合"""
        return {cls.DEAD, cls.SEALED, cls.MISSING}

    @classmethod
    def limited_mobility(cls) -> set["CharacterStatus"]:
        """行动受限的状态集合"""
        return {cls.INJURED, cls.CRITICAL, cls.CAPTURED, cls.SECLUDED}


class CharacterImportance(int, Enum):
    """角色重要性等级"""
    S = 5   # 核心主角
    A = 4   # 主要角色
    B = 3   # 重要配角
    C = 2   # 功能性角色
    D = 1   # 一次性龙套


class StatusChange(BaseModel):
    """角色状态变更记录（BRAINSTORM §11.2）"""
    from_status: CharacterStatus
    to_status: CharacterStatus
    chapter_number: int
    reason: str = ""             # AI 提取的状态变化原因
    evidence: str = ""           # 原文证据片段
    timestamp: str = ""          # ISO 时间戳
    is_manual: bool = False      # 是否人工修改（防止 AI 误改覆盖）


class RelationshipType(str, Enum):
    """人物关系类型"""
    FAMILY = "family"      # 家人
    FRIEND = "friend"      # 朋友
    ENEMY = "enemy"        # 敌人
    LOVER = "lover"        # 恋人
    MENTOR = "mentor"      # 师徒
    RIVAL = "rival"        # 竞争对手
    COLLEAGUE = "colleague"  # 同事/同门


class CharacterAppearance(BaseModel):
    """
    人物外貌

    面试考点：Field 的使用
    - description: 生成 API 文档
    - ge/le: 数值范围验证
    - examples: 提供示例值
    """
    age: int = Field(..., ge=0, le=200, description="年龄")
    gender: str = Field(..., description="性别")
    height: Optional[str] = Field(None, description="身高", examples=["175cm"])
    appearance_desc: str = Field(..., description="外貌描述")
    distinctive_features: List[str] = Field(
        default_factory=list,
        description="特征标签",
        examples=[["剑眉星目", "身材修长"]]
    )


class CharacterPersonality(BaseModel):
    """人物性格"""
    traits: List[str] = Field(
        default_factory=list,
        description="性格标签",
        examples=[["冷静", "果断", "重情重义"]]
    )
    strengths: List[str] = Field(default_factory=list, description="优点")
    weaknesses: List[str] = Field(default_factory=list, description="缺点")
    habits: List[str] = Field(
        default_factory=list,
        description="习惯、口头禅",
        examples=[["喜欢摸鼻子", "口头禅：有意思"]]
    )


class CharacterBackground(BaseModel):
    """人物背景"""
    origin: str = Field(..., description="出身")
    family: str = Field(..., description="家庭背景")
    education: Optional[str] = Field(None, description="教育经历")
    key_experiences: List[str] = Field(
        default_factory=list,
        description="关键经历"
    )


class CharacterAbilities(BaseModel):
    """人物能力（适用于玄幻、科幻等）"""
    power_level: Optional[str] = Field(None, description="实力等级")
    skills: List[str] = Field(default_factory=list, description="技能")
    special_abilities: List[str] = Field(
        default_factory=list,
        description="特殊能力"
    )


class CharacterRelationship(BaseModel):
    """
    人物关系

    面试考点：关系型数据的设计
    - 使用 ID 引用而非嵌套对象（避免循环引用）
    - 亲密度量化（便于后续算法处理）
    """
    target_character_id: str = Field(..., description="目标人物 ID")
    target_character_name: str = Field(..., description="目标人物名称")
    relationship_type: RelationshipType = Field(..., description="关系类型")
    description: str = Field(..., description="关系描述")
    intimacy_level: int = Field(
        50,
        ge=0,
        le=100,
        description="亲密度 (0-100)"
    )


class CharacterArc(BaseModel):
    """
    人物弧光（发展轨迹）

    面试考点：什么是人物弧光？
    答：人物在故事中的成长和变化轨迹，是优秀故事的核心要素
    """
    initial_state: str = Field(..., description="初始状态")
    goal: str = Field(..., description="目标")
    conflict: str = Field(..., description="冲突")
    transformation: str = Field(..., description="转变过程")
    final_state: Optional[str] = Field(None, description="最终状态")


class CharacterNarrativeFunction(BaseModel):
    """人物在叙事中的功能"""
    plot_role: str = Field(..., description="在情节中的作用")
    theme_representation: Optional[str] = Field(
        None,
        description="代表的主题"
    )
    conflict_source: List[str] = Field(
        default_factory=list,
        description="制造的冲突"
    )


class Character(BaseModel):
    """
    完整的人物模型

    面试考点：
    1. 复杂数据模型的设计
    2. 嵌套模型的使用
    3. 如何设计可扩展的数据结构
    """
    character_id: str = Field(..., description="人物唯一标识")
    project_id: str = Field(..., description="所属项目 ID")

    # 基础信息
    name: str = Field(..., description="姓名")
    alias: List[str] = Field(
        default_factory=list,
        description="别名、称号"
    )
    role: CharacterRole = Field(..., description="角色定位")
    importance: CharacterImportance = Field(CharacterImportance.C, description="重要性等级（S/A/B/C/D）")
    status: CharacterStatus = Field(CharacterStatus.HEALTHY, description="当前状态")
    status_history: List[StatusChange] = Field(default_factory=list, description="状态变更历史")
    status_locked: bool = Field(False, description="是否锁定状态（防止 AI 误改）")

    # 详细信息（嵌套模型）
    appearance: CharacterAppearance = Field(..., description="外貌")
    personality: CharacterPersonality = Field(..., description="性格")
    background: CharacterBackground = Field(..., description="背景")
    abilities: Optional[CharacterAbilities] = Field(
        None,
        description="能力（可选）"
    )

    # 关系和发展
    relationships: List[CharacterRelationship] = Field(
        default_factory=list,
        description="人物关系"
    )
    character_arc: Optional[CharacterArc] = Field(
        None,
        description="人物弧光"
    )
    narrative_function: Optional[CharacterNarrativeFunction] = Field(
        None,
        description="叙事功能"
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "character_id": "char_001",
                "project_id": "proj_001",
                "name": "林枫",
                "alias": ["剑圣", "北域之主"],
                "role": "protagonist",
                "appearance": {
                    "age": 25,
                    "gender": "男",
                    "height": "180cm",
                    "appearance_desc": "剑眉星目，身材修长",
                    "distinctive_features": ["眉心有剑痕"]
                },
                "personality": {
                    "traits": ["冷静", "果断", "重情重义"],
                    "strengths": ["意志坚定", "天赋异禀"],
                    "weaknesses": ["过于执着", "不善言辞"],
                    "habits": ["思考时会摸剑柄"]
                },
                "background": {
                    "origin": "北域小村庄",
                    "family": "父母早亡，由师父抚养长大",
                    "education": "天剑宗弟子",
                    "key_experiences": ["家族被灭", "拜入天剑宗", "获得神剑认可"]
                }
            }
        }
    )
