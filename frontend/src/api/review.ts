import api from './index'
import type { ReviewResult, DiagnosticIssue, DiagnosticSummary, Pipeline, PipelineGraph } from '@/types'
import type {
  ReviewResultResponse, DiagnosticResponse, PipelineListResponse, PipelineGraphResponse,
} from '@/types/api'

export const reviewApi = {
  reviewChapter(projectId: string, chapterNumber: number, body: { content: string; context?: string }): Promise<ReviewResultResponse> {
    return api.post(`/projects/${projectId}/chapters/${chapterNumber}/review`, body)
  },

  getReview(projectId: string, chapterNumber: number): Promise<ReviewResultResponse> {
    return api.get(`/projects/${projectId}/chapters/${chapterNumber}/review`)
  },
}

export const diagnosticsApi = {
  runDiagnostics(projectId: string): Promise<DiagnosticResponse> {
    return api.post(`/projects/${projectId}/diagnostics`)
  },

  getDiagnostics(projectId: string): Promise<DiagnosticResponse> {
    return api.get(`/projects/${projectId}/diagnostics`)
  },
}

export const pipelineApi = {
  getGraph(projectId: string, pipeline: string = 'chapter_generation'): Promise<PipelineGraphResponse> {
    return api.get(`/projects/${projectId}/pipeline/graph`, { params: { pipeline } })
  },

  listPipelines(projectId: string): Promise<PipelineListResponse> {
    return api.get(`/projects/${projectId}/pipelines`)
  },
}
