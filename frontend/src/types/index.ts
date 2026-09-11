// ============================================================
// StoryCraft 核心类型定义
// ============================================================

// --- 项目 ---
export interface Project {
  project_id: string
  title: string
  genre: string
  status: 'created' | 'outline_generating' | 'outline_completed' | 'detailed_generating' | 'detailed_completed' | 'chapter_outline_generating' | 'chapter_outline_completed' | 'writing' | 'completed' | 'archived'
  current_chapter: number
  total_chapters: number
  target_word_count: number
  created_at: string
  updated_at: string
  description?: string
  tags?: string[]
  // config 原始字段（从后端 config JSON 映射）
  time_setting?: string
  world_setting?: string
  custom_rules?: string
  temperature?: number
  max_tokens?: number
  emotion_tags?: string[]
}

export type ProjectStatus = Project['status']

/** 前端展示用的状态标签映射 */
export const PROJECT_STATUS_LABELS: Record<string, string> = {
  created: '已创建',
  outline_generating: '生成大纲中',
  outline_completed: '大纲完成',
  detailed_generating: '生成细纲中',
  detailed_completed: '细纲完成',
  chapter_outline_generating: '生成章纲中',
  chapter_outline_completed: '章纲完成',
  writing: '写作中',
  completed: '已完成',
  archived: '已归档',
}

export interface ProjectCreateRequest {
  title: string
  description?: string
  config: {
    genre: string
    time_setting: string
    plot_tags?: string[]
    emotion_tags?: string[]
    max_tokens?: number
    temperature?: number
    world_setting?: string
    custom_rules?: string
    target_word_count?: number
  }
}

export interface ProjectUpdateRequest {
  title?: string
  description?: string
  status?: ProjectStatus
  genre?: string
  time_setting?: string
  plot_tags?: string[]
  emotion_tags?: string[]
  max_tokens?: number
  temperature?: number
  world_setting?: string
  custom_rules?: string
  target_word_count?: number
}

// --- 实体（角色/地点/物品） ---
export type EntityType = 'character' | 'location' | 'item' | 'faction'

export interface EntityAttribute {
  name: string
  value: string
  stage?: string
  locked?: boolean
}

export interface EntityStatus {
  status_id: string
  entity_id: string
  status_type: string
  value: string
  timestamp: string
  locked: boolean
  chapter_number?: number
  note?: string
}

export interface Entity {
  entity_id: string
  project_id: string
  name: string
  type: EntityType
  description?: string
  aliases?: string[]
  attributes?: EntityAttribute[]
  statuses?: EntityStatus[]
  created_at: string
  updated_at: string
}

export interface EntityCreateRequest {
  name: string
  type: EntityType
  description?: string
  aliases?: string[]
  attributes?: { name: string; value: string }[]
}

export interface EntityUpdateRequest {
  name?: string
  type?: EntityType
  description?: string
  aliases?: string[]
  attributes?: { name: string; value: string }[]
}

export interface EntityStatusUpdateRequest {
  status_type: string
  value: string
  chapter_number?: number
  note?: string
  locked?: boolean
}

// --- 关系 ---
export interface Relationship {
  relationship_id: string
  project_id: string
  source_entity_id: string
  target_entity_id: string
  relation_type: string
  strength: number
  stage?: string
  emotion?: EmotionPair
  summary?: string
  created_at: string
  updated_at: string
}

export interface EmotionPair {
  'a→b': DirectionalEmotion
  'b→a': DirectionalEmotion
}

export interface DirectionalEmotion {
  emotion: string
  intensity: number
  description?: string
}

export interface RelationshipCreateRequest {
  source_entity_id: string
  target_entity_id: string
  relation_type: string
  strength?: number
  stage?: string
  emotion?: EmotionPair
  summary?: string
}

// --- 图数据 ---
export interface GraphNode {
  id: string
  name: string
  type: string
  group?: string
  attributes?: Record<string, any>
}

export interface GraphEdge {
  id?: string
  source: string
  target: string
  type: string
  strength: number
  stage?: string
  emotion?: EmotionPair
  summary?: string
}

export interface GraphData {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface SubplotCommunity {
  id: string
  name: string
  nodes: string[]
  density: number
  description?: string
}

// --- 大纲 ---
/**
 * 项目总纲 —— 对应 GET /api/v1/projects/{id}/outline
 * （project_routes.py:get_outline 读 outlines 表，返回 title/theme/core_conflict/sections/content）
 * 注意：后端不返回 version / updated_at，这两个字段仅为历史兼容保留为可选。
 */
export interface Outline {
  outline_id: string
  project_id: string
  title: string
  theme?: string
  core_conflict?: string
  sections?: Record<string, any>[]
  content: string
  created_at: string
  version?: number
  generated_at?: string
  updated_at?: string
}

/**
 * 细纲 —— 对应 GET /api/v1/projects/{id}/detailed-outline。
 * `content` 现在是持久化的 markdown 真源（outlines/detailed_outlines 的 content 列）；
 * 后端不返回 version / generated_at，故为可选保留。
 */
export interface DetailedOutline {
  detailed_id: string
  project_id: string
  outline_id?: string
  sections?: Record<string, any>[]
  content: string
  created_at?: string
  version?: number
  generated_at?: string
}

export interface RhythmBudget {
  project_id: string
  total_words: number
  chapters: ChapterBudget[]
  generated_at?: string
}

export interface ChapterBudget {
  chapter_number: number
  target_words: number
  rhythm_label: 'setup' | 'build' | 'climax' | 'resolution'
  key_scenes: string[]
}

// --- 分卷 ---
/**
 * Element Plus 组件的 `type` 属性取值（el-tag / el-button 等）。
 * 注意：空字符串 '' 不是合法取值，语义上的"默认/主色"应写作 'primary'。
 * 之前若干 helper 返回 '' 来表达"默认样式"，会被类型检查拒绝。
 */
export type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

export interface Volume {
  volume_id: string
  project_id: string
  volume_number: number
  title: string
  description?: string
  chapter_start?: number
  chapter_end?: number
  created_at: string
  updated_at: string
  // 卷级规划（节拍表）—— 后端 volumes 表与 VolumeManager._volume_to_dict 均返回这些字段
  core_conflict?: string
  climax?: string
  promise?: Record<string, any>
  catalyst?: Record<string, any>
  crisis_chain?: CrisisChainEntry[]
  mid_reversal?: VolumeBeatEvent
  lowest_point?: VolumeBeatEvent
  payoff?: VolumePayoff
  timeline?: Record<string, any>[]
}

/** 升级危机链节点：crisis_chain 的元素 */
export interface CrisisChainEntry {
  crisis?: string
  resolution?: string
  chapter?: string | number
}

/** mid_reversal / lowest_point 的形状 */
export interface VolumeBeatEvent {
  event?: string
  impact?: string
  description?: string
  chapter?: string | number
}

/** payoff 的形状（setup → payoff 兑现） */
export interface VolumePayoff {
  setup?: string
  payoff?: string
  chapter?: string | number
}

export interface VolumeCreateRequest {
  volume_number: number
  title: string
  description?: string
  chapter_start: number
  chapter_end: number
}

/**
 * 卷节拍表 —— 对应后端 GET /volumes/{id}/beats。
 * 注意：后端返回的是**扁平**结构（VolumeManager.get_beat_sheet），
 * 没有 beats 数组；VolumeDetail.vue 的 loadBeats() 负责把它转换成本地 Beat 列表。
 */
export interface BeatSheet {
  volume_id: string
  volume_number?: number
  title?: string
  core_conflict?: string
  climax?: string
  promise?: Record<string, any>
  catalyst?: Record<string, any>
  crisis_chain?: CrisisChainEntry[]
  mid_reversal?: VolumeBeatEvent
  lowest_point?: VolumeBeatEvent
  payoff?: VolumePayoff
}

/**
 * 节拍表编辑器中的一条节拍（组件本地模型，非后端结构）。
 * 由 VolumeDetail.vue loadBeats() 从 BeatSheet 的
 * crisis_chain / mid_reversal / lowest_point / payoff 合并而来。
 */
export interface Beat {
  id: number
  type: '危机' | '反转' | '至暗' | '回报'
  event: string
  resolution: string
  chapter?: string | number
}

export interface Timeline {
  volume_id: string
  entries: TimelineEntry[]
}

export interface TimelineEntry {
  entry_id: string
  chapter_number: number
  timepoint: string
  event: string
  duration?: string
  character_focus?: string[]
}

// --- 章节 ---
export interface Chapter {
  chapter_id: string
  project_id: string
  chapter_number: number
  title: string
  content: string
  word_count: number
  status: 'draft' | 'writing' | 'completed' | 'reviewed'
  version: number
  user_instruction?: string
  generated_at?: string
  created_at: string
  updated_at: string
}

export interface ChapterCreateRequest {
  chapter_number: number
  title: string
  content?: string
  volume_id?: string
}

export interface ChapterGenerateRequest {
  project_id: string
  chapter_number: number
  genre?: string
  user_instruction?: string
  current_context?: string
}

// --- 写作简报 ---
export interface WritingBrief {
  core_task: string
  hook_strategy: string
  character_constraints: CharacterConstraint[]
  scene_constraints: SceneConstraint
  world_constraints: WorldConstraint[]
  time_constraints: TimeConstraint[]
  style_guide: StyleGuide
  continuity_foreshadowing: ContinuityForeshadowing
  reading_power_target: ReadingPowerTarget
  rhythm_control: RhythmControl
}

export interface CharacterConstraint {
  entity_id: string
  name: string
  must_appear: boolean
  goal_this_chapter: string
  status_requirement: string
  dialogue_tone?: string
}

export interface SceneConstraint {
  location_entity_id?: string
  location_name?: string
  time_of_day: string
  weather?: string
  atmosphere: string
}

export interface WorldConstraint {
  rule_name: string
  constraint: string
  priority: 'must' | 'should' | 'may'
}

export interface TimeConstraint {
  constraint_type: 'flashback' | 'present' | 'foreshadowing'
  timepoint: string
  description: string
}

export interface StyleGuide {
  pov: string
  prose_style: string
  sentence_pacing: string
  dialogue_ratio: string
  description_density: string
}

export interface ContinuityForeshadowing {
  callback_items: CallbackItem[]
  new_planting: NewPlanting[]
  continuity_checks: string[]
}

export interface CallbackItem {
  from_chapter: number
  foreshadowing_id: string
  content: string
  resolution_type: 'full' | 'partial' | 'hint'
}

export interface NewPlanting {
  content: string
  target_chapter: number | null
  importance: 'critical' | 'major' | 'minor'
}

export interface ReadingPowerTarget {
  overall_score: number
  opening_power: number
  mid_chapter_power: number
  closing_power: number
  strategies: string[]
}

export interface RhythmControl {
  chapter_tempo: 'slow' | 'medium' | 'fast'
  action_ratio: number
  dialogue_ratio_target: number
  description_ratio: number
  word_count_target: number
}

// --- 后处理结果 ---
export interface PostProcessingResult {
  word_count: number
  status?: 'success' | 'partial_failed'
  failed_components?: string[]
  failures?: Array<{ component: string; error_type: string; message: string; hint?: string }>
  new_entities: EntityCreateRequest[]
  relationship_changes: RelationshipCreateRequest[]
  foreshadowing_updates: ForeshadowingUpdate[]
  state_changes: StateChange[]
}

export interface ForeshadowingUpdate {
  foreshadowing_id?: string
  content: string
  status: 'planted' | 'partial' | 'resolved'
  chapter_number: number
}

export interface StateChange {
  entity_id: string
  status_type: string
  old_value?: string
  new_value: string
  reason: string
}

// --- 审查 ---
export interface ReviewResult {
  chapter_id: string
  overall_score: number
  dimensions: ReviewDimension[]
  issues: ReviewIssue[]
  suggestions: string[]
  reviewed_at: string
}

export interface ReviewDimension {
  name: string
  label: string
  score: number
  max_score: number
  comments: string[]
}

export interface ReviewIssue {
  issue_id: string
  type: 'error' | 'warning' | 'suggestion'
  category: string
  description: string
  location?: string
  severity: number
}

// --- 诊断 ---
export interface DiagnosticIssue {
  issue_id: string
  project_id: string
  category: DiagnosticCategory
  severity: 'critical' | 'warning' | 'info'
  title: string
  description: string
  affected_chapters?: number[]
  suggested_fix?: string
}

export type DiagnosticCategory =
  | 'plot_coherence'
  | 'character_consistency'
  | 'world_consistency'
  | 'pacing_balance'
  | 'foreshadowing_gap'

export interface DiagnosticSummary {
  total: number
  critical: number
  warnings: number
  info: number
  categories: Record<DiagnosticCategory, number>
}

// --- 状态追踪 ---
export interface ProjectStateVars {
  project_id: string
  reading_power: number
  current_rhythm: string
  timeline_position: string
  active_strands: number
  resolved_foreshadowings: number
  pending_foreshadowings: number
}

export interface ForeshadowingRecord {
  foreshadowing_id: string
  content: string
  planted_chapter: number
  target_chapter: number | null
  resolved_chapter: number | null
  status: 'planted' | 'partial' | 'resolved'
  importance: 'critical' | 'major' | 'minor'
  related_entities: string[]
  created_at: string
}

export interface StrandStats {
  strand_id: string
  name: string
  total_chapters: number
  completed_chapters: number
  status: 'active' | 'paused' | 'completed'
  alerts: StrandAlert[]
}

export interface StrandAlert {
  type: 'neglect' | 'imbalance' | 'conflict'
  message: string
  severity: 'low' | 'medium' | 'high'
}

export interface TrendDataPoint {
  chapter_number: number
  reading_power: number
  word_count: number
  entities_count: number
  foreshadowings_active: number
  timestamp: string
}

// --- 对话 ---
export interface Conversation {
  session_id: string
  project_id: string
  title: string
  created_at: string
  updated_at: string
  message_count?: number
}

export interface ConversationMessage {
  role: 'user' | 'agent' | 'assistant' | 'system'
  content: string
  timestamp: string
  metadata?: Record<string, any>
}

export interface TaskProposal {
  task_id: string
  intent?: string
  title: string
  description: string
  status: 'pending' | 'approved' | 'executed' | 'rejected'
  /** 执行参数；resume 时前端会把计划步骤写回 params.plan（见 stores/conversation.ts） */
  params?: Record<string, any>
  /** 后端 conversation_routes.py 在返回 task_proposals 时附带 get_permission(intent) 的结果 */
  permission?: string
  result?: any
}

// --- 世界观 ---
export interface WorldSetting {
  project_id: string
  cultivation_system?: CultivationSystem
  factions?: Faction[]
  locations?: WorldLocation[]
  hard_rules?: HardRule[]
  updated_at: string
}

export interface CultivationSystem {
  realms: CultivationRealm[]
  power_cap: string
  rules: string[]
}

export interface CultivationRealm {
  name: string
  order: number
  description: string
  abilities: string[]
  lifespan?: string
}

export interface Faction {
  faction_id: string
  name: string
  type: string
  description: string
  influence: number
  headquarters?: string
  leader?: string
  members?: string[]
}

export interface WorldLocation {
  location_id: string
  name: string
  type: string
  description: string
  significance: string
  parent_location?: string
}

export interface HardRule {
  rule_id: string
  content: string
  category: string
  priority: 'immutable' | 'strong' | 'soft'
  consequences_of_breaking?: string
}

// --- 管道调试 ---
export interface PipelineNode {
  node_id: string
  label: string
  type: string
  status: 'idle' | 'running' | 'completed' | 'error'
  metadata?: Record<string, any>
}

export interface PipelineEdge {
  source: string
  target: string
  label?: string
}

export interface PipelineGraph {
  nodes: PipelineNode[]
  edges: PipelineEdge[]
}

export interface Pipeline {
  pipeline_id: string
  name: string
  status: string
  steps: PipelineStep[]
}

export interface PipelineStep {
  step_id: string
  name: string
  status: string
  started_at?: string
  completed_at?: string
  error?: string
}

// --- 角色状态总览 ---
export interface CharacterStatusSummary {
  entity_id: string
  name: string
  type: EntityType
  active_statuses: EntityStatus[]
  locked_statuses: EntityStatus[]
}

// --- API 通用响应 ---
export interface ApiResponse<T = any> {
  data: T
  message?: string
  success: boolean
}

export interface PaginatedResponse<T> extends ApiResponse<T[]> {
  total: number
  page: number
  page_size: number
}

// --- SSE 事件类型 ---
export type SSEEventType =
  | 'start'
  | 'progress'
  | 'complete'
  | 'brief'
  | 'content'
  | 'post_processing'
  | 'result'
  | 'done'
  | 'error'
  | 'intent'
  | 'plan'
  | 'step_start'
  | 'step_done'
  | 'approval'

export interface SSEEvent<T = any> {
  type: SSEEventType
  data: T
}
