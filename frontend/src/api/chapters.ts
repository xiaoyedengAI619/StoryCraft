import api from './index'
import type { Chapter, ChapterCreateRequest } from '@/types'
import type {
  ChapterListResponse, ChapterDetailResponse,
} from '@/types/api'

// 后端 chapter_routes 挂载于 /api/v1/projects/{project_id}/chapters
// 使用 chapter_number（非 UUID）作为路径参数
export const chapterApi = {
  list(projectId: string): Promise<ChapterListResponse> {
    return api.get(`/projects/${projectId}/chapters`)
  },

  // 按章节号获取
  get(projectId: string, chapterNumber: number): Promise<ChapterDetailResponse> {
    return api.get(`/projects/${projectId}/chapters/${chapterNumber}`)
  },

  create(projectId: string, data: ChapterCreateRequest): Promise<ChapterDetailResponse> {
    return api.post(`/projects/${projectId}/chapters`, data)
  },

  // 按章节号保存
  save(projectId: string, chapterNumber: number, data: { content?: string; title?: string; chapter_outline?: string }): Promise<ChapterDetailResponse> {
    return api.put(`/projects/${projectId}/chapters/${chapterNumber}`, data)
  },

  // 按章节号删除
  delete(projectId: string, chapterNumber: number): Promise<void> {
    return api.delete(`/projects/${projectId}/chapters/${chapterNumber}`)
  },

  // 章节排序
  reorder(projectId: string, data: { chapter_order: number[] }): Promise<void> {
    return api.put(`/projects/${projectId}/chapters/reorder`, data)
  },

  // 按章节号获取 RAG 上下文
  getRagContext(projectId: string, chapterNumber: number): Promise<any> {
    return api.get(`/projects/${projectId}/chapters/${chapterNumber}/rag-context`)
  },
}
