"""
SQLite 数据库模型定义
使用 SQLAlchemy ORM
"""
from sqlalchemy import Column, String, Integer, Float, DateTime, JSON, Text, ForeignKey, UniqueConstraint, Boolean
from sqlalchemy.orm import relationship, declarative_base
from datetime import datetime

Base = declarative_base()


class Project(Base):
    """项目表"""
    __tablename__ = 'projects'

    project_id = Column(String(50), primary_key=True)
    user_id = Column(String(50), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text)
    status = Column(String(50), nullable=False)
    config = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    # 关系
    state = relationship("ProjectState", back_populates="project", uselist=False)
    outlines = relationship("Outline", back_populates="project")
    chapters = relationship("Chapter", back_populates="project")
    entities = relationship("Entity", back_populates="project")
    foreshadowings = relationship("Foreshadowing", back_populates="project")
    volumes = relationship("Volume", back_populates="project", cascade="all, delete-orphan")
    world_setting = relationship("WorldSetting", back_populates="project", uselist=False, cascade="all, delete-orphan")


class ProjectState(Base):
    """项目状态表"""
    __tablename__ = 'project_states'

    project_id = Column(String(50), ForeignKey('projects.project_id'), primary_key=True)
    current_chapter = Column(Integer, default=0)
    characters_state = Column(JSON)  # 人物当前状态
    world_state = Column(JSON)  # 世界状态
    foreshadowing = Column(JSON)  # 伏笔列表
    strand_stats = Column(JSON)  # 节奏统计（Quest/Fire/Constellation）
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    # 关系
    project = relationship("Project", back_populates="state")


class Outline(Base):
    """大纲表"""
    __tablename__ = 'outlines'

    outline_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False)
    title = Column(String(200), nullable=False)
    theme = Column(Text)
    core_conflict = Column(Text)
    sections = Column(JSON)  # 章节规划（结构化真源）
    # markdown 真源：前端大纲编辑器直接编辑 markdown，sections 由它派生。
    # 没有这一列时，编辑器保存的内容无处可存（PUT /outline 只读 sections），
    # 而 PUT /detailed-outline 会把 markdown 塞成 {"raw_text": ...} 并覆盖结构化数据。
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    project = relationship("Project", back_populates="outlines")
    detailed_outlines = relationship("DetailedOutline", back_populates="outline")


class DetailedOutline(Base):
    """细纲表"""
    __tablename__ = 'detailed_outlines'

    detailed_outline_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False)
    outline_id = Column(String(50), ForeignKey('outlines.outline_id'), nullable=False)
    sections = Column(JSON)  # 详细场景规划（结构化真源）
    # markdown 真源，同上：DetailedOutlineView 编辑的是 markdown
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    outline = relationship("Outline", back_populates="detailed_outlines")


class Chapter(Base):
    """章节表"""
    __tablename__ = 'chapters'

    chapter_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False)
    chapter_number = Column(Integer, nullable=False)
    title = Column(String(200))
    status = Column(String(50), nullable=False)
    word_count = Column(Integer, default=0)
    file_path = Column(String(500))  # 正文文件路径
    summary = Column(Text)  # 章节摘要
    chapter_outline = Column(JSON)  # 章纲: {goal, conflict, key_scenes, pov_character, ...}
    content_hash = Column(String(64), default="")  # P3: SHA256 内容哈希，用于缓存跳过
    volume_id = Column(String(50), ForeignKey('volumes.volume_id'), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    project = relationship("Project", back_populates="chapters")
    volume = relationship("Volume", back_populates="chapters")
    scenes = relationship("Scene", back_populates="chapter")
    review_metrics = relationship("ReviewMetric", back_populates="chapter", uselist=False)
    relationship_events = relationship("RelationshipEvent", back_populates="chapter")
    state_changes = relationship("StateChange", back_populates="chapter")

    __table_args__ = (
        UniqueConstraint('project_id', 'chapter_number', name='uq_project_chapter'),
    )


class Scene(Base):
    """场景表"""
    __tablename__ = 'scenes'

    scene_id = Column(String(50), primary_key=True)
    chapter_id = Column(String(50), ForeignKey('chapters.chapter_id'), nullable=False)
    scene_number = Column(Integer, nullable=False)
    description = Column(Text)
    location = Column(String(200))  # 场景地点
    characters = Column(JSON)  # 出场人物
    content = Column(Text)  # 场景内容
    start_position = Column(Integer)  # 在章节中的起始位置
    end_position = Column(Integer)  # 在章节中的结束位置

    # 关系
    chapter = relationship("Chapter", back_populates="scenes")
    appearances = relationship("Appearance", back_populates="scene")


class Entity(Base):
    """实体表（人物、地点、物品、势力）"""
    __tablename__ = 'entities'

    entity_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False, index=True)
    entity_type = Column(String(50), nullable=False)  # character/location/item/faction
    name = Column(String(200), nullable=False)
    description = Column(Text)
    attributes = Column(JSON)  # 实体属性
    first_appearance_chapter = Column(Integer)
    last_appearance_chapter = Column(Integer, default=0)  # 最近一次出场
    is_hot = Column(Boolean, default=False)  # 是否为当前热点实体
    status = Column(String(50), default="active")  # active/missing/dead/destroyed/archived
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    project = relationship("Project", back_populates="entities")
    aliases = relationship("Alias", back_populates="entity")
    relationships_a = relationship("Relationship", foreign_keys="Relationship.entity_a_id", back_populates="entity_a")
    relationships_b = relationship("Relationship", foreign_keys="Relationship.entity_b_id", back_populates="entity_b")
    state_changes = relationship("StateChange", back_populates="entity")
    appearances = relationship("Appearance", back_populates="entity")


class Alias(Base):
    """别名表"""
    __tablename__ = 'aliases'

    alias_id = Column(String(50), primary_key=True)
    entity_id = Column(String(50), ForeignKey('entities.entity_id'), nullable=False)
    alias = Column(String(200), nullable=False)  # 别名（"老李"、"李总"）
    context = Column(Text)  # 使用场景

    # 关系
    entity = relationship("Entity", back_populates="aliases")

    __table_args__ = (
        UniqueConstraint('entity_id', 'alias', name='uq_entity_alias'),
    )


class Relationship(Base):
    """关系表（Phase 2 升级：增加情感、互动摘要、关系阶段）"""
    __tablename__ = 'relationships'

    relationship_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False)
    entity_a_id = Column(String(50), ForeignKey('entities.entity_id'), nullable=False)
    entity_b_id = Column(String(50), ForeignKey('entities.entity_id'), nullable=False)
    relationship_type = Column(String(50), nullable=False)  # friend/enemy/lover/family
    strength = Column(Float, default=0.5)  # 关系强度 0-1
    description = Column(Text)
    # Phase 2 新增字段
    mutual_emotion = Column(JSON)  # {"a→b": {"emotion":"感激","intensity":0.9}, "b→a":{...}}
    interaction_summary = Column(Text)  # "第45章探索秘境，第50章赠丹指导"
    evolution_stage = Column(String(50))  # "初识"→"师徒"→"亦师亦友"
    last_interaction_chapter = Column(Integer)  # 最近互动章节号
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    entity_a = relationship("Entity", foreign_keys=[entity_a_id], back_populates="relationships_a")
    entity_b = relationship("Entity", foreign_keys=[entity_b_id], back_populates="relationships_b")
    events = relationship("RelationshipEvent", back_populates="rel")


class RelationshipEvent(Base):
    """关系事件表"""
    __tablename__ = 'relationship_events'

    event_id = Column(String(50), primary_key=True)
    relationship_id = Column(String(50), ForeignKey('relationships.relationship_id'), nullable=False)
    chapter_id = Column(String(50), ForeignKey('chapters.chapter_id'), nullable=False)
    event_type = Column(String(50), nullable=False)  # strengthen/weaken/conflict/reconcile
    description = Column(Text)
    strength_change = Column(Float)  # 关系强度变化
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    rel = relationship("Relationship", back_populates="events")
    chapter = relationship("Chapter", back_populates="relationship_events")


class StateChange(Base):
    """状态变化表"""
    __tablename__ = 'state_changes'

    change_id = Column(String(50), primary_key=True)
    entity_id = Column(String(50), ForeignKey('entities.entity_id'), nullable=False)
    chapter_id = Column(String(50), ForeignKey('chapters.chapter_id'), nullable=False)
    change_type = Column(String(50), nullable=False)  # location/status/emotion/ability
    old_value = Column(Text)
    new_value = Column(Text)
    description = Column(Text)
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    entity = relationship("Entity", back_populates="state_changes")
    chapter = relationship("Chapter", back_populates="state_changes")


class Appearance(Base):
    """出场记录表"""
    __tablename__ = 'appearances'

    appearance_id = Column(String(50), primary_key=True)
    entity_id = Column(String(50), ForeignKey('entities.entity_id'), nullable=False, index=True)
    scene_id = Column(String(50), ForeignKey('scenes.scene_id'), nullable=False, index=True)
    role = Column(String(50))  # protagonist/supporting/mentioned

    # 关系
    entity = relationship("Entity", back_populates="appearances")
    scene = relationship("Scene", back_populates="appearances")


class ReviewMetric(Base):
    """审查指标表"""
    __tablename__ = 'review_metrics'

    metric_id = Column(String(50), primary_key=True)
    chapter_id = Column(String(50), ForeignKey('chapters.chapter_id'), nullable=False)
    consistency_score = Column(Float)  # 一致性评分
    ooc_score = Column(Float)  # OOC 评分
    pacing_score = Column(Float)  # 节奏评分
    reading_power = Column(Float)  # 追读力评分
    issues = Column(JSON)  # 发现的问题
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    chapter = relationship("Chapter", back_populates="review_metrics")


class Foreshadowing(Base):
    """伏笔表"""
    __tablename__ = 'foreshadowing'

    foreshadowing_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False)
    planted_chapter = Column(Integer)  # 埋伏笔的章节
    resolved_chapter = Column(Integer)  # 回收伏笔的章节（NULL 表示未回收）
    description = Column(Text)
    status = Column(String(50), nullable=False)  # planted/resolved/abandoned
    created_at = Column(DateTime, default=datetime.now)

    # 关系
    project = relationship("Project", back_populates="foreshadowings")


class Volume(Base):
    """卷表 — 支持总纲→卷→章三级结构"""
    __tablename__ = 'volumes'

    volume_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False, index=True)
    volume_number = Column(Integer, nullable=False)
    title = Column(String(200), nullable=False)
    chapter_start = Column(Integer, nullable=False)
    chapter_end = Column(Integer, nullable=False)

    # 卷级规划（节拍表）
    core_conflict = Column(Text, default="")
    climax = Column(Text, default="")
    promise = Column(JSON, default=dict)       # 开卷承诺
    catalyst = Column(JSON, default=dict)      # 催化事件
    crisis_chain = Column(JSON, default=list)  # 升级危机链（≥3节点）
    mid_reversal = Column(JSON, default=dict)  # 中段反转
    lowest_point = Column(JSON, default=dict)  # 卷末最低谷
    payoff = Column(JSON, default=dict)        # 卷末兑现+新钩子
    timeline = Column(JSON, default=list)      # 卷时间线（章节时间锚点表）

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    # 关系
    project = relationship("Project", back_populates="volumes")
    chapters = relationship("Chapter", back_populates="volume")

    __table_args__ = (
        UniqueConstraint('project_id', 'volume_number', name='uq_project_volume'),
    )


class WorldSetting(Base):
    """世界观设定表 — 结构化存储「设定即物理」所需数据"""
    __tablename__ = 'world_settings'

    setting_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False, index=True)

    # 世界基本信息
    world_name = Column(String(200), default="")
    world_description = Column(Text, default="")

    # 力量体系
    power_system = Column(JSON, default=list)
    # [{"realm": "练气", "layers": 9, "desc": "入门境界", "abilities": ["基础法术"]}, ...]

    # 势力格局
    factions = Column(JSON, default=list)
    # [{"name": "天云宗", "type": "宗门", "influence": "东域三宗之一", "leader": "..."}, ...]

    # 关键地点
    locations = Column(JSON, default=list)
    # [{"name": "天云山脉", "type": "山脉", "description": "..."}, ...]

    # 硬规则（防幻觉三定律的"设定即物理"）
    hard_rules = Column(JSON, default=list)
    # ["筑基不可越级使用金丹技能", ...]

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    # 关系
    project = relationship("Project", back_populates="world_setting", uselist=False)


class WorldRule(Base):
    """世界硬规则表 — 带作用域和过期条件"""
    __tablename__ = 'world_rules'

    rule_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False, index=True)
    content = Column(Text, nullable=False)          # 规则内容
    consequence = Column(Text, default="")           # 违反后果
    scope = Column(String(20), default="global")     # global / volume / chapter
    scope_ref = Column(String(100), default="")      # 作用域引用（卷号/章号）
    is_active = Column(Boolean, default=True)        # 是否当前生效
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


# ══════════════════════════════════════════════
# Phase D 补充表
# ══════════════════════════════════════════════

class BeatSheet(Base):
    """节拍表 — 每卷核心冲突/高潮/钩子"""
    __tablename__ = 'beat_sheets'

    beat_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False, index=True)
    volume_id = Column(String(50), ForeignKey('volumes.volume_id'), nullable=True)
    volume_number = Column(Integer, default=0)
    core_task = Column(Text, default="")
    core_conflict = Column(Text, default="")
    climax = Column(Text, default="")
    stinger = Column(Text, default="")
    beat_data = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)


class DeletedChapter(Base):
    """删除时的章节元数据，与正文版本分开保留。"""
    __tablename__ = 'deleted_chapters'
    chapter_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False, index=True)
    title = Column(String(200))
    chapter_outline = Column(JSON)
    deleted_at = Column(DateTime, default=datetime.now)


class ChapterVersion(Base):
    """章节版本历史 — 回退追踪"""
    __tablename__ = 'chapter_versions'

    version_id = Column(String(50), primary_key=True)
    chapter_id = Column(String(50), ForeignKey('chapters.chapter_id'), nullable=False, index=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False)
    chapter_number = Column(Integer, nullable=False)
    version_number = Column(Integer, default=1)
    content = Column(Text, default="")
    word_count = Column(Integer, default=0)
    change_summary = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now)


class UserPreference(Base):
    """用户偏好配置 — 写作风格/节奏/爽点权重"""
    __tablename__ = 'user_preferences'

    pref_id = Column(String(50), primary_key=True)
    user_id = Column(String(50), nullable=False, index=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=True)
    default_genre = Column(String(50), default="")
    style_priority = Column(JSON, default=dict)
    # {"pacing": 1.0, "shuang": 1.0, "consistency": 1.0,
    #  "character_depth": 1.0, "dialogue_ratio": 1.0}
    pacing_preference = Column(String(50), default="medium")  # slow/medium/fast
    temperature = Column(Float, default=0.8)
    max_chapter_words = Column(Integer, default=5000)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    __table_args__ = (
        UniqueConstraint('user_id', 'project_id', name='uq_user_project_pref'),
    )


class PendingChapterIndex(Base):
    """与章节重排同事务登记，索引同步完成后移除。"""
    __tablename__ = "pending_chapter_indexes"
    project_id = Column(String(50), primary_key=True)
    moves = Column(JSON, nullable=False)


class TaskExecutionDB(Base):
    """任务领取和完成分开提交。没有完成回执的任务必须先核对，不能重放。"""
    __tablename__ = "task_executions"
    session_id = Column(String(50), primary_key=True)
    task_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), nullable=False, index=True)
    request_hash = Column(String(64), nullable=False)
    response = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class ConversationSessionDB(Base):
    """对话会话（SQLite 持久化）"""
    __tablename__ = 'conversation_sessions'

    session_id = Column(String(50), primary_key=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=False, index=True)
    title = Column(String(200), default='新对话')
    novel_context = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    is_active = Column(Boolean, default=True)

    messages = relationship('ConversationMessageDB', back_populates='session',
                            cascade='all, delete-orphan', order_by='ConversationMessageDB.timestamp')


class ConversationMessageDB(Base):
    """对话消息（SQLite 持久化）"""
    __tablename__ = 'conversation_messages'

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(50), ForeignKey('conversation_sessions.session_id'), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # user / agent / system
    content = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.now)
    metadata_ = Column('metadata', JSON, default=dict)

    session = relationship('ConversationSessionDB', back_populates='messages')


class UserFeedbackLog(Base):
    """用户反馈记录 — 好评/差评/修改指令提炼摘要"""
    __tablename__ = 'user_feedback_logs'

    feedback_id = Column(String(50), primary_key=True)
    user_id = Column(String(50), nullable=False, index=True)
    project_id = Column(String(50), ForeignKey('projects.project_id'), nullable=True)
    session_id = Column(String(50), default="")
    feedback_type = Column(String(50), nullable=False)  # positive/negative/correction/suggestion
    original_message = Column(Text, default="")
    refined_instruction = Column(Text, default="")
    affected_tool = Column(String(100), default="")
    created_at = Column(DateTime, default=datetime.now)
