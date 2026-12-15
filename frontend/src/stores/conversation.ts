import { readConversationStream } from '@/utils/conversationStream'
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Conversation, ConversationMessage, TaskProposal } from '@/types'
import { conversationApi } from '@/api/conversations'

/** 工具调用轨迹里的一条（与后端 plan_view.trace_view 对齐） */
export interface ToolTraceEntry {
  tool: string
  args: Record<string, any>
  status: string
  result_status?: string
  result_excerpt: string
  result_chars?: number
  /** 写正文类工具的前后对比（后端 text_diff.diff_report） */
  diff?: {
    before_chars: number
    after_chars: number
    added_chars: number
    removed_chars: number
    added_lines: number
    removed_lines: number
    lines: { op: string; text: string }[]
    pairs: { old: string; new: string; segments: { op: string; text: string }[] }[]
    truncated: boolean
  }
}

/** 服务端持久化计划的步骤视图（与后端 app/core/plan_view.py 的 step_view 对齐） */
export interface PersistedPlanStep {
  step: number
  tool: string
  description: string
  permission_level: number
  state: 'pending' | 'completed' | 'error' | 'unverified'
  arg_hint: string
  result_status: string
  result_excerpt: string
  result_chars: number
  tool_call_count: number
  tool_trace?: ToolTraceEntry[]
}

export interface PersistedPlan {
  has_plan: boolean
  project_id: string
  intent: string
  user_message: string
  current_step: number
  steps: PersistedPlanStep[]
  progress: { total: number; pending: number; completed: number; error: number; unverified: number }
  unfinished_steps: number[]
  flags: {
    awaiting_approval: boolean
    budget_exceeded: string
    stop_requested: boolean
    plan_degraded: boolean
  }
}

export const useConversationStore = defineStore('conversation', () => {
  const conversations = ref<Conversation[]>([])
  const sessionId = ref<string | null>(null)
  const title = ref('')
  const messages = ref<ConversationMessage[]>([])
  const taskProposals = ref<TaskProposal[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  // 用户当前正在查看的章节：随消息带给后端，供规划器消歧
  // （"改正文"没指明章节时按这一章理解，避免它按"下一章"猜到一个空的占位章）
  const currentChapter = ref<number | null>(null)
  // 服务端持久化的计划（跨轮可见）：刷新页面或切回会话后仍能看到上一轮做到哪一步
  const persistedPlan = ref<PersistedPlan | null>(null)

  async function loadPlan() {
    const sid = sessionId.value
    if (!sid) return
    try {
      const res = await conversationApi.getPlan(sid)
      if (sessionId.value !== sid) return
      const data = (res as any).data || res
      persistedPlan.value = data?.has_plan ? (data as PersistedPlan) : null
    } catch (e: any) {
      // 计划面板是附加信息：读不到不该影响对话本身，也不该弹错
      console.warn('[conversation] 读取计划失败（忽略）:', e?.message || e)
      if (sessionId.value === sid) persistedPlan.value = null
    }
  }

  function setCurrentChapter(chapterNumber?: number | string | null) {
    const parsed = typeof chapterNumber === 'string' ? parseInt(chapterNumber, 10) : chapterNumber
    currentChapter.value = Number.isFinite(parsed as number) && parsed ? (parsed as number) : null
  }

  async function stopTurn(): Promise<boolean> {
    if (!sessionId.value) return false
    try {
      const result = await conversationApi.stopTurn(sessionId.value)
      return result.success && result.stopping
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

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
      persistedPlan.value = null
      return data
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function sendMessage(content: string, chapterNumber?: number) {
    if (!sessionId.value) throw new Error('对话未创建')
    loading.value = true

    messages.value.push({ role: 'user', content, timestamp: new Date().toISOString() })

    try {
      const res = await conversationApi.sendMessage(sessionId.value, content, chapterNumber ?? currentChapter.value ?? undefined)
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

  // 连接中断时服务端可能已经写入。只能核对历史，不能通过另一个接口再执行一次。
  async function runStream(
    sid: string,
    request: () => Promise<Response>,
    confirming: boolean,
    onEvent?: (event: any) => void,
  ) {
    loading.value = true
    let content = ''
    let approval = false
    let failure = ''
    const unknown = '执行结果未确认，请先查看对话历史和计划进度，避免重复执行'
    try {
      const response = await request().catch(() => { throw new Error(unknown) })
      if (!response.ok) {
        const body = await response.json().catch(() => null)
        const detail = typeof body?.detail === 'string' ? body.detail : ''
        throw new Error(response.status >= 500 ? unknown : detail || `HTTP ${response.status}`)
      }
      try {
        await readConversationStream(response, event => {
          if (sessionId.value !== sid) return
          onEvent?.(event)
          if (event.type === 'error') {
            failure = event.data?.message || '执行失败'
          } else if (event.type === 'result') {
            content = event.data?.content || ''
          } else if (!confirming && event.type === 'approval') {
            const proposals = event.data?.task_proposals
            if (Array.isArray(proposals) && proposals.length) {
              taskProposals.value = proposals.map((p: any) => ({ ...p, status: p.status || 'pending' }))
              approval = true
            }
          } else if (confirming && event.type === 'step_done') {
            const proposal = taskProposals.value.find(p => p.status === 'pending' || p.status === 'approved')
            const step = proposal?.params?.plan?.[(event.data.step || 1) - 1]
            if (step) step.status = event.data.status || 'completed'
          }
        })
      } catch {
        if (!content && !approval) throw new Error(failure || unknown)
      }
      if (sessionId.value !== sid) return
      if (failure) throw new Error(failure)
      if (!content && !approval) throw new Error(unknown)
      if (content) messages.value.push({ role: 'agent', content, timestamp: new Date().toISOString() })
      if (confirming) taskProposals.value = []
      return { message: { content } }
    } catch (e: any) {
      if (sessionId.value === sid) error.value = e.message
      throw e
    } finally {
      if (sessionId.value === sid) {
        loading.value = false
        await loadPlan()
      }
    }
  }

  async function sendMessageStream(content: string, onEvent?: (event: any) => void, chapterNumber?: number) {
    const sid = sessionId.value
    if (!sid) throw new Error('对话未创建')
    messages.value.push({ role: 'user', content, timestamp: new Date().toISOString() })
    const chapter = chapterNumber ?? currentChapter.value ?? undefined
    return runStream(sid, () => conversationApi.sendStream(sid, content, chapter), false, onEvent)
  }

  async function confirmPlan(approved: boolean, onStep?: (event: any) => void) {
    const sid = sessionId.value
    if (!sid) throw new Error('对话未创建')
    return runStream(sid, () => conversationApi.resumeStream(sid, approved), true, onStep)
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
      // 切回历史会话：把那一轮的计划也取回来（否则界面只有聊天记录，看不出做到哪）
      await loadPlan()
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
    persistedPlan.value = null
    loading.value = false
    error.value = null
  }

  return {
    conversations, sessionId, title, messages, taskProposals, loading, error, currentChapter,
    persistedPlan,
    fetchConversations, createConversation, sendMessage, sendMessageStream, executeTask, confirmPlan, loadHistory, reset,
    setCurrentChapter, stopTurn, loadPlan,
  }
})
