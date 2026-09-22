import { describe, it, expect, vi, beforeEach } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

// 计划接口是"附加信息"：这里既验证取值，也验证读不到时不会影响对话本身
vi.mock('@/api/conversations', () => ({
  conversationApi: {
    getPlan: vi.fn(),
    getHistory: vi.fn(),
  },
}))

import { conversationApi } from '@/api/conversations'
import { useConversationStore } from './conversation'

const planPayload = {
  data: {
    has_plan: true,
    user_message: '保存第 3 章',
    steps: [
      { step: 1, tool: 'get_chapter_detail', description: '读正文', state: 'completed' },
      { step: 2, tool: 'save_chapter', description: '保存', state: 'pending' },
    ],
    progress: { total: 2, pending: 1, completed: 1, error: 0, unverified: 0 },
    flags: { awaiting_approval: false, budget_exceeded: '', stop_requested: false, plan_degraded: false },
  },
}

describe('conversation store · 计划持久化', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('loadPlan 取回跨轮计划', async () => {
    const store = useConversationStore()
    store.sessionId = 's1'
    vi.mocked(conversationApi.getPlan).mockResolvedValue(planPayload as any)

    await store.loadPlan()

    expect(conversationApi.getPlan).toHaveBeenCalledWith('s1')
    expect(store.persistedPlan?.steps).toHaveLength(2)
    expect(store.persistedPlan?.progress.pending).toBe(1)
  })

  it('没有计划时置空（has_plan=false 不显示空面板）', async () => {
    const store = useConversationStore()
    store.sessionId = 's1'
    vi.mocked(conversationApi.getPlan).mockResolvedValue({ data: { has_plan: false, steps: [] } } as any)

    await store.loadPlan()

    expect(store.persistedPlan).toBeNull()
  })

  it('接口失败不抛错、不置全局 error（计划面板不应打断对话）', async () => {
    const store = useConversationStore()
    store.sessionId = 's1'
    vi.mocked(conversationApi.getPlan).mockRejectedValue(new Error('503'))

    await expect(store.loadPlan()).resolves.toBeUndefined()
    expect(store.persistedPlan).toBeNull()
    expect(store.error).toBeNull()
  })

  it('没有会话时不请求', async () => {
    const store = useConversationStore()
    await store.loadPlan()
    expect(conversationApi.getPlan).not.toHaveBeenCalled()
  })

  it('切回历史会话会刷新计划', async () => {
    const store = useConversationStore()
    vi.mocked(conversationApi.getHistory).mockResolvedValue({
      data: { session_id: 's2', title: '旧对话', messages: [], task_proposals: [] },
    } as any)
    vi.mocked(conversationApi.getPlan).mockResolvedValue(planPayload as any)

    await store.loadHistory('s2')

    expect(conversationApi.getPlan).toHaveBeenCalledWith('s2')
    expect(store.persistedPlan?.has_plan).toBe(true)
  })

  it('reset 清掉计划（换项目不该残留上一个项目上次计划）', async () => {
    const store = useConversationStore()
    store.sessionId = 's1'
    vi.mocked(conversationApi.getPlan).mockResolvedValue(planPayload as any)
    await store.loadPlan()
    expect(store.persistedPlan).not.toBeNull()

    store.reset()

    expect(store.persistedPlan).toBeNull()
    expect(store.sessionId).toBeNull()
  })
})
