import api from './index'
import type { Outline, DetailedOutline, RhythmBudget } from '@/types'
import type {
  OutlineResponse, DetailedOutlineResponse, RhythmBudgetResponse,
} from '@/types/api'

// 后端 outline_routes 挂载于 /api/v1/projects/{project_id}
export const outlineApi = {
  // 大纲
  // GET 与 PUT 由不同模块提供：GET 来自 project_routes.get_outline，
  // PUT 来自 outline_routes.save_outline（project_routes 先注册，因此路径不冲突）。
  getOutline(projectId: string): Promise<OutlineResponse> {
    return api.get(`/projects/${projectId}/outline`)
  },

  /**
   * PUT 后端要求 {outline, chapters} 两段（SaveOutlineRequest），
   * 其中 chapters 是必填的 List[ChapterData]；只传 {content} 会 422。
   * 返回体只有 {success, message}，不含 outline，调用方不要用它覆盖本地状态。
   */
  updateOutline(
    projectId: string,
    data: {
      outline: Record<string, any>
      chapters: Array<{ chapter_number: number; title: string; word_count?: number }>
    },
  ): Promise<{ success: boolean; message: string }> {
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
