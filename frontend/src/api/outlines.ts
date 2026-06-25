import api from './index'
import type { Outline, DetailedOutline, RhythmBudget } from '@/types'
import type {
  OutlineResponse, DetailedOutlineResponse, RhythmBudgetResponse,
} from '@/types/api'

// 后端 outline_routes 挂载于 /api/v1/projects/{project_id}
export const outlineApi = {
  // 大纲
  getOutline(projectId: string): Promise<OutlineResponse> {
    return api.get(`/projects/${projectId}/outline`)
  },

  updateOutline(projectId: string, data: { outline: Record<string, any>; chapters: Array<{ chapter_number: number; title: string; word_count?: number }> }): Promise<OutlineResponse> {
    return api.put(`/projects/${projectId}/outline`, data)
  },

  // 细纲（后端重构后新增 REST 端点）
  getDetailedOutline(projectId: string): Promise<DetailedOutlineResponse> {
    return api.get(`/projects/${projectId}/detailed-outline`)
  },

  updateDetailedOutline(projectId: string, data: { content: string }): Promise<DetailedOutlineResponse> {
    return api.put(`/projects/${projectId}/detailed-outline`, data)
  },

  // 节奏预算（路径从 rhythm-prediction 改为 rhythm-budget）
  getRhythmBudget(projectId: string): Promise<RhythmBudgetResponse> {
    return api.get(`/projects/${projectId}/rhythm-budget`)
  },
}
