import api from './index'
import type { WorldSetting, HardRule } from '@/types'
import type { WorldSettingResponse } from '@/types/api'

// 后端 setting_routes 挂载于 /api/v1/projects/{project_id}
export const settingsApi = {
  // 世界观
  getWorldSetting(projectId: string): Promise<WorldSettingResponse> {
    return api.get(`/projects/${projectId}/world-setting`)
  },

  updateWorldSetting(projectId: string, data: Partial<WorldSetting>): Promise<WorldSettingResponse> {
    return api.put(`/projects/${projectId}/world-setting`, data)
  },

  // 硬性规则
  updateHardRules(projectId: string, rules: HardRule[]): Promise<void> {
    return api.put(`/projects/${projectId}/hard-rules`, { rules })
  },

  // 项目定义（在 project_routes 中）
  getDefinition(projectId: string): Promise<any> {
    return api.get(`/projects/${projectId}/definition`)
  },

  updateDefinition(projectId: string, data: any): Promise<any> {
    return api.put(`/projects/${projectId}/definition`, data)
  },
}
