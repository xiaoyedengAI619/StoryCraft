"""
项目相关数据模型

面试考点：
1. 枚举类型管理配置选项
2. 项目状态机设计
3. 配置与数据分离
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict
from enum import Enum
from datetime import datetime


class GenreType(str, Enum):
    """
    小说题材类型

    面试可能问：为什么要用枚举而不是字符串？
    答：
    1. 类型安全：编译时检查，避免拼写错误
    2. 代码提示：IDE 自动补全
    3. 文档生成：自动生成可选值列表
    4. 易于维护：修改时只需改一处
    """
    ROMANCE = "言情"
    REALITY = "现实情感"
    SUSPENSE = "悬疑"
    THRILLER = "惊悚"
    SCIFI = "科幻"
    WUXIA = "武侠"
    CREATIVE = "脑洞"
    SPACE_OPERA = "太空歌剧"
    CYBERPUNK = "赛博朋克"
    GAME = "游戏"
    XIANXIA = "仙侠"
    HISTORY = "历史"
    XUANHUAN = "玄幻"
    FANTASY = "奇幻"
    URBAN = "都市"
    MILITARY = "军事"
    ESPORTS = "电竞"
    SPORTS = "体育"
    INFINITE = "诸天无限"
    QUICK_TRANSMIGRATION = "快穿"


class TimeSettingType(str, Enum):
    """时空背景"""
    ANCIENT = "古代"
    MODERN = "现代"
    FUTURE = "未来"
    ALTERNATE = "架空"
    REPUBLIC = "民国"


class ProjectStatus(str, Enum):
    """
    项目状态

    面试考点：状态机设计
    - 明确的状态转换流程
    - 便于权限控制和流程管理
    """
    CREATED = "created"              # 刚创建
    OUTLINE_GENERATING = "outline_generating"  # 生成大纲中
    OUTLINE_COMPLETED = "outline_completed"    # 大纲完成
    DETAILED_GENERATING = "detailed_generating"  # 生成细纲中
    DETAILED_COMPLETED = "detailed_completed"    # 细纲完成
    CHAPTER_OUTLINE_GENERATING = "chapter_outline_generating"  # 生成章纲中
    CHAPTER_OUTLINE_COMPLETED = "chapter_outline_completed"    # 章纲完成
    WRITING = "writing"              # 写作中
    COMPLETED = "completed"          # 已完成
    ARCHIVED = "archived"            # 已归档


class ProjectConfig(BaseModel):
    """
    项目配置

    面试考点：配置与数据分离的设计模式
    - 配置：影响生成行为的参数
    - 数据：实际生成的内容
    """
    # 题材标签
    genre: GenreType = Field(..., description="题材类型")
    plot_tags: List[str] = Field(
        default_factory=list,
        description="情节标签",
        examples=[["重生", "逆袭", "争霸"]]
    )
    emotion_tags: List[str] = Field(
        default_factory=list,
        description="情绪标签",
        examples=[["爽文", "热血"]]
    )
    time_setting: TimeSettingType = Field(..., description="时空背景")

    # 生成参数
    max_tokens: int = Field(2000, ge=100, le=8000, description="最大 token 数")
    temperature: float = Field(0.8, ge=0.0, le=2.0, description="创造性参数")

    # 自定义设定
    world_setting: Optional[str] = Field(None, description="世界观设定")
    custom_rules: Optional[str] = Field(None, description="自定义规则")

    # 目标参数
    target_word_count: Optional[int] = Field(None, description="目标字数")

    # 模板选择
    template_id: Optional[str] = Field(None, description="使用的模板 ID")


class NovelProject(BaseModel):
    """
    小说项目主模型

    面试考点：
    1. 如何设计一个完整的业务模型
    2. 时间戳的处理
    3. 元数据的设计
    """
    project_id: str = Field(..., description="项目唯一标识")
    user_id: str = Field(..., description="用户 ID")

    # 基本信息
    title: str = Field(..., description="项目标题")
    description: Optional[str] = Field(None, description="项目描述")
    status: ProjectStatus = Field(
        ProjectStatus.CREATED,
        description="项目状态"
    )

    # 配置
    config: ProjectConfig = Field(..., description="项目配置")

    # 内容 ID 引用（而非嵌套完整内容）
    outline_id: Optional[str] = Field(None, description="大纲 ID")
    detailed_outline_id: Optional[str] = Field(None, description="细纲 ID")
    character_ids: List[str] = Field(
        default_factory=list,
        description="人物 ID 列表"
    )
    chapter_ids: List[str] = Field(
        default_factory=list,
        description="章节 ID 列表"
    )

    # 元数据
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="扩展元数据"
    )

    # 时间戳
    created_at: datetime = Field(
        default_factory=datetime.now,
        description="创建时间"
    )
    updated_at: datetime = Field(
        default_factory=datetime.now,
        description="更新时间"
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "project_id": "proj_001",
                "user_id": "user_001",
                "title": "剑道至尊",
                "description": "一个关于剑修逆袭的故事",
                "status": "created",
                "config": {
                    "genre": "玄幻",
                    "plot_tags": ["重生", "逆袭"],
                    "emotion_tags": ["爽文", "热血"],
                    "time_setting": "架空",
                    "max_tokens": 2000,
                    "temperature": 0.8
                }
            }
        }
    )


class ProjectCreateRequest(BaseModel):
    """
    创建项目请求

    面试考点：请求/响应模型分离
    - 请求模型：用户输入的数据
    - 数据模型：完整的业务数据（包含自动生成的字段）
    """
    title: str = Field(..., description="项目标题")
    description: Optional[str] = Field(None, description="项目描述")
    config: ProjectConfig = Field(..., description="项目配置")


class ProjectUpdateRequest(BaseModel):
    """更新项目请求"""
    title: Optional[str] = Field(None, description="项目标题")
    description: Optional[str] = Field(None, description="项目描述")
    status: Optional[ProjectStatus] = Field(None, description="项目状态")
    # config 内字段（扁平化，方便前端直接传）
    genre: Optional[str] = Field(None, description="题材类型")
    time_setting: Optional[str] = Field(None, description="时空背景")
    plot_tags: Optional[List[str]] = Field(None, description="情节标签")
    emotion_tags: Optional[List[str]] = Field(None, description="情绪标签")
    max_tokens: Optional[int] = Field(None, description="最大 token 数")
    temperature: Optional[float] = Field(None, description="创造性参数")
    world_setting: Optional[str] = Field(None, description="世界观设定")
    custom_rules: Optional[str] = Field(None, description="自定义规则")
    target_word_count: Optional[int] = Field(None, description="目标字数")


class ProjectResponse(BaseModel):
    """
    项目响应

    面试考点：为什么需要单独的响应模型？
    答：
    1. 可以添加额外的计算字段
    2. 可以隐藏敏感信息
    3. 可以格式化数据展示
    """
    project: NovelProject
    character_count: int = Field(..., description="人物数量")
    chapter_count: int = Field(..., description="章节数量")
    current_chapter: int = Field(0, description="当前写作章节")
    progress: float = Field(..., ge=0.0, le=100.0, description="完成进度 %")


class CharacterCreateRequest(BaseModel):
    """创建人物请求"""
    name: str = Field(..., description="人物名称")
    role: Optional[str] = Field(None, description="人物角色")
    description: Optional[str] = Field(None, description="人物描述")
    attributes: Optional[Dict[str, Any]] = Field(None, description="人物属性")
