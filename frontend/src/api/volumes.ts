import api from './index'
import type { Volume, VolumeCreateRequest, BeatSheet, Timeline } from '@/types'
import type {
  VolumeListResponse, VolumeDetailResponse, BeatSheetResponse, TimelineResponse,
} from '@/types/api'

// 后端 volume_routes 挂载于 /api/v1/projects/{project_id}/volumes
export const volumeApi = {
  list(projectId: string): Promise<VolumeListResponse> {
    return api.get(`/projects/${projectId}/volumes`)
  },

  get(projectId: string, volumeId: string): Promise<VolumeDetailResponse> {
    return api.get(`/projects/${projectId}/volumes/${volumeId}`)
  },

  create(projectId: string, data: VolumeCreateRequest): Promise<VolumeDetailResponse> {
    return api.post(`/projects/${projectId}/volumes`, data)
  },

  update(projectId: string, volumeId: string, data: Partial<VolumeCreateRequest>): Promise<VolumeDetailResponse> {
    return api.put(`/projects/${projectId}/volumes/${volumeId}`, data)
  },

  delete(projectId: string, volumeId: string): Promise<void> {
    return api.delete(`/projects/${projectId}/volumes/${volumeId}`)
  },

  // 节拍表（路径改为 /beats）
  getBeatSheet(projectId: string, volumeId: string): Promise<BeatSheetResponse> {
    return api.get(`/projects/${projectId}/volumes/${volumeId}/beats`)
  },

  saveBeatSheet(projectId: string, volumeId: string, data: { beats: any[] }): Promise<BeatSheetResponse> {
    return api.put(`/projects/${projectId}/volumes/${volumeId}/beats`, data)
  },

  // 时间线
  getTimeline(projectId: string, volumeId: string): Promise<TimelineResponse> {
    return api.get(`/projects/${projectId}/volumes/${volumeId}/timeline`)
  },

  saveTimeline(projectId: string, volumeId: string, data: { entries: any[] }): Promise<TimelineResponse> {
    return api.put(`/projects/${projectId}/volumes/${volumeId}/timeline`, data)
  },

  // 章节分配（按 chapter_number）
  assignChapter(projectId: string, volumeId: string, chapterNumber: number): Promise<void> {
    return api.post(`/projects/${projectId}/volumes/${volumeId}/chapters/${chapterNumber}`)
  },
}
