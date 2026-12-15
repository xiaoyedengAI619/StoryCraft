import api from './index'
import type { Conversation, ConversationMessage, TaskProposal } from '@/types'
import type {
  ConversationListResponse, ConversationDetailResponse,
} from '@/types/api'

// 对话 API：
//   项目级端点（推荐）：GET/POST /api/v1/projects/{id}/conversations
//   独立端点（向后兼容）：/api/v1/conversations
export const conversationApi = {
  // GET /api/v1/projects/{projectId}/conversations
  list(projectId: string): Promise<ConversationListResponse> {
    return api.get(`/projects/${projectId}/conversations`)
  },

  // POST /api/v1/projects/{projectId}/conversations
  create(projectId: string, data: { title: string }): Promise<ConversationDetailResponse> {
    return api.post(`/projects/${projectId}/conversations`, data)
  },

  // GET /api/v1/conversations/{sessionId}/history
  getHistory(sessionId: string): Promise<ConversationDetailResponse> {
    return api.get(`/conversations/${sessionId}/history`)
  },

  // GET /api/v1/conversations/{sessionId}/plan
  // 服务端持久化的计划（存在 LangGraph checkpoint 里）：刷新页面/切走再回来
  // 也能看到上一轮做到哪一步，而不是只剩聊天记录
  getPlan(sessionId: string): Promise<any> {
    return api.get(`/conversations/${sessionId}/plan`)
  },

  // POST /api/v1/conversations/{sessionId}/chat  (非流式，作为流式失败时的兜底)
  sendMessage(sessionId: string, message: string, chapterNumber?: number): Promise<any> {
    return api.post(`/conversations/${sessionId}/chat`, {
      message,
      chapter_number: chapterNumber ?? null,
    })
  },

  // POST /api/v1/conversations/{sessionId}/chat/stream
  // 流式收到 intent / plan / step_* / approval / result / error，让用户能看到"它在想什么、打算怎么做"
  // chapterNumber：用户当前在看的章节——"改正文"没指明章节时用它消歧，避免规划器猜错章
  sendStream(sessionId: string, message: string, chapterNumber?: number): Promise<Response> {
    return fetch(`/api/v1/conversations/${sessionId}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, chapter_number: chapterNumber ?? null }),
    })
  },

  // POST /api/v1/conversations/{sessionId}/tasks/{taskId}/execute
  executeTask(sessionId: string, taskId: string, params?: Record<string, any>): Promise<any> {
    return api.post(`/conversations/${sessionId}/tasks/${taskId}/execute`, params ? { params } : {})
  },

  // POST /api/v1/conversations/{sessionId}/stop
  // 运行中打断：流式执行会在节点边界停下，并服务端生成"停在哪一步"的文案
  stopTurn(sessionId: string): Promise<{ success: boolean; stopping: boolean }> {
    return api.post(`/conversations/${sessionId}/stop`)
  },

  // POST /api/v1/conversations/{sessionId}/resume
  resume(sessionId: string, approved: boolean): Promise<any> {
    return api.post(`/conversations/${sessionId}/resume`, { approved })
  },

  // POST /api/v1/conversations/{sessionId}/resume/stream
  resumeStream(sessionId: string, approved: boolean): Promise<Response> {
    return fetch(`/api/v1/conversations/${sessionId}/resume/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approved }),
    })
  },
}
