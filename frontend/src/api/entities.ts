import api from './index'
import type {
  Entity, EntityCreateRequest, EntityUpdateRequest,
  Relationship, RelationshipCreateRequest,
  GraphData, SubplotCommunity,
  CharacterStatusSummary, EntityStatus,
  EntityStatusUpdateRequest,
} from '@/types'
import type {
  EntityListResponse, EntityDetailResponse, EntityCreateResponse,
  EntitySearchResponse, RelationshipListResponse,
  GraphDataResponse, SubplotResponse,
  StatusSummaryResponse, StatusHistoryResponse,
} from '@/types/api'

// 后端 entity_routes 挂载于 /api/v1/projects/{project_id}
// 统一使用项目作用域前缀
export const entityApi = {
  // 实体 CRUD
  list(projectId: string, filters?: { type?: string; role?: string }): Promise<EntityListResponse> {
    const params: Record<string, string> = {}
    if (filters?.type) params.entity_type = filters.type
    return api.get(`/projects/${projectId}/entities`, { params })
  },

  get(projectId: string, entityId: string): Promise<EntityDetailResponse> {
    return api.get(`/projects/${projectId}/entities/${entityId}`)
  },

  create(projectId: string, data: EntityCreateRequest): Promise<EntityCreateResponse> {
    return api.post(`/projects/${projectId}/entities`, data)
  },

  update(projectId: string, entityId: string, data: EntityUpdateRequest): Promise<EntityDetailResponse> {
    return api.put(`/projects/${projectId}/entities/${entityId}`, data)
  },

  delete(projectId: string, entityId: string): Promise<void> {
    return api.delete(`/projects/${projectId}/entities/${entityId}`)
  },

  search(projectId: string, query: string, topK: number = 5): Promise<EntitySearchResponse> {
    return api.get(`/projects/${projectId}/entities/search`, {
      params: { query, top_k: topK }
    })
  },

  // 状态管理
  updateStatus(projectId: string, entityId: string, data: EntityStatusUpdateRequest): Promise<void> {
    return api.put(`/projects/${projectId}/entities/${entityId}/status`, data)
  },

  // POST /projects/{id}/entities/{eid}/status/{status_id}/lock
  lockStatus(projectId: string, entityId: string, statusId: string): Promise<void> {
    return api.post(`/projects/${projectId}/entities/${entityId}/status/${statusId}/lock`)
  },

  // POST /projects/{id}/entities/{eid}/status/{status_id}/unlock
  unlockStatus(projectId: string, entityId: string, statusId: string): Promise<void> {
    return api.post(`/projects/${projectId}/entities/${entityId}/status/${statusId}/unlock`)
  },

  getStatusHistory(projectId: string, entityId: string): Promise<StatusHistoryResponse> {
    return api.get(`/projects/${projectId}/entities/${entityId}/status-history`)
  },

  getStatusSummary(projectId: string): Promise<StatusSummaryResponse> {
    return api.get(`/projects/${projectId}/entities/status-board`)
  },

  // 关系（项目级查询 + 创建）
  listRelationships(projectId: string): Promise<RelationshipListResponse> {
    return api.get(`/projects/${projectId}/relationships`)
  },

  // POST /projects/{projectId}/relationships
  createRelationship(projectId: string, data: RelationshipCreateRequest): Promise<void> {
    return api.post(`/projects/${projectId}/relationships`, data)
  },

  // 图谱
  getGraph(projectId: string, params?: { depth?: number; focus_entity?: string }): Promise<GraphDataResponse> {
    return api.get(`/projects/${projectId}/graph`, { params })
  },

  getSubplots(projectId: string): Promise<SubplotResponse> {
    return api.get(`/projects/${projectId}/graph/subplots`)
  },
}
