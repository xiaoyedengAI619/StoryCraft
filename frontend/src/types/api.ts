// API 请求/响应类型补充定义

import type {
  Project, ProjectCreateRequest, ProjectUpdateRequest,
  Entity, EntityCreateRequest, EntityUpdateRequest,
  Relationship, GraphData, SubplotCommunity,
  Outline, DetailedOutline, RhythmBudget,
  Volume, VolumeCreateRequest, BeatSheet, Timeline,
  Chapter, ChapterCreateRequest, ChapterGenerateRequest,
  WritingBrief, PostProcessingResult,
  ReviewResult, ReviewDimension,
  DiagnosticIssue, DiagnosticSummary,
  ProjectStateVars, ForeshadowingRecord, StrandStats, TrendDataPoint,
  Conversation, ConversationMessage, TaskProposal,
  WorldSetting, HardRule,
  PipelineGraph, Pipeline,
  CharacterStatusSummary, EntityStatusUpdateRequest,
  ApiResponse, EntityStatus
} from './index'

// 具体 API 响应类型
export type ProjectListResponse = ApiResponse<Project[]>
export type ProjectDetailResponse = ApiResponse<Project>
export type ProjectCreateResponse = ApiResponse<Project>

export type EntityListResponse = ApiResponse<Entity[]>
export type EntityDetailResponse = ApiResponse<Entity>
export type EntityCreateResponse = ApiResponse<Entity>
export type EntitySearchResponse = ApiResponse<Entity[]>

export type RelationshipListResponse = ApiResponse<Relationship[]>
export type GraphDataResponse = ApiResponse<GraphData>
export type SubplotResponse = ApiResponse<SubplotCommunity[]>
export type StatusSummaryResponse = ApiResponse<CharacterStatusSummary[]>
export type StatusHistoryResponse = ApiResponse<EntityStatus[]>

export type OutlineResponse = ApiResponse<Outline>
export type DetailedOutlineResponse = ApiResponse<DetailedOutline>
export type RhythmBudgetResponse = ApiResponse<RhythmBudget>

export type VolumeListResponse = ApiResponse<Volume[]>
export type VolumeDetailResponse = ApiResponse<Volume>
export type BeatSheetResponse = ApiResponse<BeatSheet>
export type TimelineResponse = ApiResponse<Timeline>

export type ChapterListResponse = ApiResponse<Chapter[]>
export type ChapterDetailResponse = ApiResponse<Chapter>
export type ChapterGenerateResponse = ApiResponse<{
  chapter: Chapter
  post_result: PostProcessingResult
}>

export type ReviewResultResponse = ApiResponse<ReviewResult>
export type DiagnosticResponse = ApiResponse<{
  issues: DiagnosticIssue[]
  summary: DiagnosticSummary
}>

export type StateResponse = ApiResponse<ProjectStateVars>
export type ForeshadowingListResponse = ApiResponse<ForeshadowingRecord[]>
export type StrandStatsResponse = ApiResponse<StrandStats[]>
export type TrendsResponse = ApiResponse<TrendDataPoint[]>

export type ConversationListResponse = ApiResponse<Conversation[]>
export type ConversationDetailResponse = ApiResponse<{
  session_id: string
  title: string
  messages: ConversationMessage[]
  task_proposals: TaskProposal[]
}>

export type WorldSettingResponse = ApiResponse<WorldSetting>

export type PipelineGraphResponse = ApiResponse<PipelineGraph>
export type PipelineListResponse = ApiResponse<Pipeline[]>
