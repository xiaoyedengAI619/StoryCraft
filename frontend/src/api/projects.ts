import api from './index'
import type {
  Project, ProjectCreateRequest, ProjectUpdateRequest,
} from '@/types'
import type {
  ProjectListResponse, ProjectDetailResponse, ProjectCreateResponse,
} from '@/types/api'

export const projectApi = {
  list(): Promise<ProjectListResponse> {
    return api.get('/projects')
  },

  create(data: ProjectCreateRequest): Promise<ProjectCreateResponse> {
    return api.post('/projects', data)
  },

  get(projectId: string): Promise<ProjectDetailResponse> {
    return api.get(`/projects/${projectId}`)
  },

  // 后端重构后新增
  update(projectId: string, data: ProjectUpdateRequest): Promise<ProjectDetailResponse> {
    return api.put(`/projects/${projectId}`, data)
  },

  // 后端重构后新增
  delete(projectId: string): Promise<void> {
    return api.delete(`/projects/${projectId}`)
  },

  updateStatus(projectId: string, status: string): Promise<void> {
    return api.put(`/projects/${projectId}/status`, { status })
  },
}
