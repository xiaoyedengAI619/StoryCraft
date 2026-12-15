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
  // expected_revision：读取接口返回的 revision（读-改-写基准），过期返回 409 且不写入。
  // expected_outline_revision：章纲的**独立**基准（章纲改了、正文没改时它也变）。
  // chapter_id：稳定章节 ID。章号会被重排改变，后端据此校验"这个章号现在还是那一章吗"。
  save(projectId: string, chapterNumber: number, data: { content?: string; title?: string; chapter_outline?: string; expected_revision?: string; expected_outline_revision?: string; chapter_id?: string }): Promise<ChapterDetailResponse> {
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

  // 回收站：删除只删记录，正文与版本都还在，所以能列出来恢复
  listDeleted(projectId: string): Promise<{ data: { chapters: any[] } }> {
    return api.get(`/projects/${projectId}/chapters/deleted`)
  },

  restore(projectId: string, data: { chapter_id: string; chapter_number?: number; title?: string }): Promise<{ data: any }> {
    return api.post(`/projects/${projectId}/chapters/restore`, data)
  },

  // 按章节号获取 RAG 上下文
  getRagContext(projectId: string, chapterNumber: number): Promise<any> {
    return api.get(`/projects/${projectId}/chapters/${chapterNumber}/rag-context`)
  },
}
