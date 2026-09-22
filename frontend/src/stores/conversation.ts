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
    if (!sessionId.value) return
    try {
      const res = await conversationApi.getPlan(sessionId.value)
      const data = (res as any).data || res
      persistedPlan.value = data?.has_plan ? (data as PersistedPlan) : null
    } catch (e: any) {
      // 计划面板是附加信息：读不到不该影响对话本身，也不该弹错
      console.warn('[conversation] 读取计划失败（忽略）:', e?.message || e)
      persistedPlan.value = null
    }
  }

  function setCurrentChapter(chapterNumber?: number | string | null) {
    const parsed = typeof chapterNumber === 'string' ? parseInt(chapterNumber, 10) : chapterNumber
    currentChapter.value = Number.isFinite(parsed as number) && parsed ? (parsed as number) : null
  }

  async function stopTurn() {
    if (!sessionId.value) return
    try {
      await conversationApi.stopTurn(sessionId.value)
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

  /**
   * 流式发送：实时接收 intent / plan / step_* / approval / result / error。
   * 目的是让用户看到"Agent 在理解什么、打算怎么做、哪一步失败"，
   * 而不是发完消息干等一大坨结果；流不可用（HTTP 非 2xx / 无法读取）时回退到非流式接口。
   */
  async function sendMessageStream(content: string, onEvent?: (event: any) => void, chapterNumber?: number) {
    if (!sessionId.value) throw new Error('对话未创建')
    loading.value = true
    messages.value.push({ role: 'user', content, timestamp: new Date().toISOString() })

    let resultContent = ''
    let streamError = ''

    try {
      let response: Response
      try {
        response = await conversationApi.sendStream(sessionId.value, content, chapterNumber ?? currentChapter.value ?? undefined)
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
      } catch (streamUnavailable) {
        console.warn('[conversation] 流式接口不可用，回退到非流式:', streamUnavailable)
        // 这条用户消息上面已经 push 过了；sendMessage 会再 push 一次 → 界面上出现两条。
        // 这里先摘掉自己那条，交给非流式路径统一插入。
        messages.value.pop()
        return await sendMessage(content, chapterNumber)
      }

      const reader = response.body?.getReader()
      if (!reader) throw new Error('无法读取响应流')

      const decoder = new TextDecoder()
      let buffer = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          let event: any
          try {
            event = JSON.parse(line.slice(6))
          } catch (parseError) {
            // 以前这里是空 catch：SSE 里出现异常行时完全无声，排查无从下手
            console.warn('[conversation] SSE 事件解析失败:', line, parseError)
            continue
          }
          if (onEvent) onEvent(event)

          if (event.type === 'result') {
            resultContent = event.data?.content || ''
          } else if (event.type === 'approval') {
            // 待确认计划：用流里的数据填充提案，避免依赖非流式返回
            const proposals = event.data?.task_proposals
            if (Array.isArray(proposals) && proposals.length) {
              taskProposals.value = proposals.map((p: any) => ({ ...p, status: p.status || 'pending' }))
            }
          } else if (event.type === 'error') {
            // 关键修复：以前 error 事件无人处理，执行失败时界面静默停住
            streamError = event.data?.message || '执行失败'
          }
        }
      }

      if (streamError) throw new Error(streamError)

      if (resultContent) {
        messages.value.push({
          role: 'agent',
          content: resultContent,
          timestamp: new Date().toISOString(),
        })
      }
      return { message: { content: resultContent } }
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
      // 一轮结束后刷新持久化计划：这是"跨轮可见"的来源（刷新页面也还在）
      await loadPlan()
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
      let streamError = ''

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

              if (event.type === 'error') {
                // 以前 error 事件被丢弃：执行失败时用户看到界面"停住"，没有任何解释
                streamError = event.data?.message || '执行失败'
              }
            } catch (parseError) {
              console.warn('[conversation] SSE 事件解析失败:', line, parseError)
            }
          }
        }
      }

      if (streamError) {
        taskProposals.value = []
        throw new Error(streamError)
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
      await loadPlan()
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
