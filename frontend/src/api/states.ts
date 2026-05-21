import api from './index'
import type { ProjectStateVars, ForeshadowingRecord, StrandStats, TrendDataPoint } from '@/types'
import type {
  StateResponse, ForeshadowingListResponse, StrandStatsResponse, TrendsResponse,
} from '@/types/api'

// 后端 state_routes 挂载于 /api/v1/projects/{project_id}
export const stateApi = {
  getProjectState(projectId: string): Promise<StateResponse> {
    return api.get(`/projects/${projectId}/state`)
  },

  // 伏笔
  listForeshadowing(projectId: string, filters?: { status?: string }): Promise<ForeshadowingListResponse> {
    return api.get(`/projects/${projectId}/foreshadowing`, { params: filters })
  },

  // 支线（路径从 /strand-stats 简化为 /strands）
  getStrandStats(projectId: string): Promise<StrandStatsResponse> {
    return api.get(`/projects/${projectId}/strands`)
  },

  // 趋势（路径从 /reading-power/trends 简化为 /trends）
  getTrends(projectId: string): Promise<TrendsResponse> {
    return api.get(`/projects/${projectId}/trends`)
  },
}
