import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Conversation, ConversationMessage, TaskProposal } from '@/types'
import { conversationApi } from '@/api/conversations'

export const useConversationStore = defineStore('conversation', () => {
  const conversations = ref<Conversation[]>([])
  const sessionId = ref<string | null>(null)
  const title = ref('')
  const messages = ref<ConversationMessage[]>([])
  const taskProposals = ref<TaskProposal[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchConversations(projectId: string) {
    loading.value = true
    try {
      const res = await conversationApi.list(projectId)
      conversations.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function createConversation(projectId: string, convTitle: string) {
    loading.value = true
    try {
      const res = await conversationApi.create(projectId, { title: convTitle || '新对话' })
      const data = (res as any).data || res
      sessionId.value = data.session_id
      title.value = data.title
      messages.value = []
      taskProposals.value = []
      return data
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function sendMessage(content: string) {
    if (!sessionId.value) throw new Error('对话未创建')
    loading.value = true

    messages.value.push({ role: 'user', content, timestamp: new Date().toISOString() })

    try {
      const res = await conversationApi.sendMessage(sessionId.value, content)
      const data = (res as any).data || res

      messages.value.push({
        role: data.message.role,
        content: data.message.content,
        timestamp: data.message.timestamp,
      })

      if (data.task_proposals?.length) {
        taskProposals.value = data.task_proposals.map((p: any) => ({
          ...p,
          status: p.status || 'pending',
        }))
      }

      return data
    } catch (e: any) {
      error.value = e.message
      messages.value.pop()
      throw e
    } finally {
      loading.value = false
    }
  }

  async function executeTask(taskId: string, params?: Record<string, any>) {
    if (!sessionId.value) throw new Error('对话未创建')
    loading.value = true

    try {
      const res = await conversationApi.executeTask(sessionId.value, taskId, params)
      const data = (res as any).data || res

      const proposal = taskProposals.value.find(p => p.task_id === taskId)
      if (proposal) {
        proposal.status = data.status
        proposal.result = data.result
      }

      if (data.status === 'executed') {
        messages.value.push({
          role: 'system',
          content: `任务「${proposal?.title || taskId}」已完成`,
          timestamp: new Date().toISOString(),
        })
      }

      return data
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function confirmPlan(approved: boolean, onStep?: (event: any) => void) {
    if (!sessionId.value) throw new Error('对话未创建')
    loading.value = true

    try {
      // 使用 SSE 流式恢复，实时接收步骤进度
      const response = await conversationApi.resumeStream(sessionId.value, approved)
      if (!response.ok) throw new Error(`HTTP ${response.status}`)

      const reader = response.body?.getReader()
      if (!reader) throw new Error('无法读取响应流')

      const decoder = new TextDecoder()
      let buffer = ''
      let resultContent = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const event = JSON.parse(line.slice(6))
              if (onStep) onStep(event)

              if (event.type === 'step_done') {
                // 找到当前 pending 的提案（而非硬编码第一个）
                const proposal = taskProposals.value.find(
                  p => p.status === 'pending' || p.status === 'approved'
                )
                if (proposal?.params?.plan) {
                  const idx = (event.data.step || 1) - 1
                  if (idx >= 0 && idx < proposal.params.plan.length) {
                    proposal.params.plan[idx].status = event.data.status || 'completed'
                  }
                }
              }

              if (event.type === 'result') {
                resultContent = event.data?.content || ''
              }
            } catch { /* skip parse errors */ }
          }
        }
      }

      // 记录 AI 响应
      if (resultContent) {
        messages.value.push({
          role: 'agent',
          content: resultContent,
          timestamp: new Date().toISOString(),
        })
      }

      // 清除待确认的提案
      taskProposals.value = []

      return { message: { content: resultContent } }
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function loadHistory(sid: string) {
    loading.value = true
    try {
      const res = await conversationApi.getHistory(sid)
      const data = (res as any).data || res
      sessionId.value = data.session_id
      title.value = data.title
      messages.value = data.messages || []
      taskProposals.value = data.task_proposals || []
      return data
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  function reset() {
    sessionId.value = null
    title.value = ''
    messages.value = []
    taskProposals.value = []
    loading.value = false
    error.value = null
  }

  return {
    conversations, sessionId, title, messages, taskProposals, loading, error,
    fetchConversations, createConversation, sendMessage, executeTask, confirmPlan, loadHistory, reset,
  }
})
