import { describe, it, expect, vi, afterEach } from 'vitest'
import { useGeneration } from './useGeneration'

// mock ElMessage
vi.mock('element-plus', () => ({
  ElMessage: {
    warning: vi.fn(),
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  },
}))

// mock useNetworkStatus
vi.mock('@/composables/useNetworkStatus', () => ({
  useNetworkStatus: () => ({
    online: () => true,
    wasOffline: () => false,
    resetWasOffline: vi.fn(),
  }),
}))

/**
 * 创建 mock fetch，返回模拟的 SSE reader
 * 不依赖 happy-dom 的 ReadableStream 实现
 */
function makeMockFetch(events: { type: string; data: any }[]) {
  const chunks = events.map(e => `data: ${JSON.stringify({ type: e.type, data: e.data })}\n\n`)
  const encoder = new TextEncoder()

  return vi.fn(async () => ({
    ok: true,
    body: {
      getReader: () => {
        let i = 0
        return {
          read: async () => {
            if (i < chunks.length) {
              return { done: false, value: encoder.encode(chunks[i++]) }
            }
            return { done: true, value: undefined }
          },
        }
      },
    },
  }))
}

describe('useGeneration', () => {
  it('有部分正文但没有完成事件时保留草稿并报错', async () => {
    const mockFetch = makeMockFetch([{ type: 'content', data: '部分正文' }])
    globalThis.fetch = mockFetch as any
    const { startGeneration, getState } = useGeneration()
    const onDone = vi.fn()
    await startGeneration('interrupted', 1, '第1章', { url: '/test', onDone })
    expect(getState('interrupted', 1).status).toBe('error')
    expect(getState('interrupted', 1).streamingText).toBe('部分正文')
    expect(onDone).not.toHaveBeenCalled()
    expect(mockFetch).toHaveBeenCalledTimes(1)
  })

  it('生成 POST 断网时不得自动重发造成重复生成', async () => {
    const mockFetch = vi.fn().mockRejectedValue(new TypeError('网络中断'))
    globalThis.fetch = mockFetch
    const { startGeneration, getState } = useGeneration()
    await startGeneration('failed-post', 1, '第1章', { url: '/test' })
    expect(mockFetch).toHaveBeenCalledTimes(1)
    expect(getState('failed-post', 1).status).toBe('error')
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('状态机：idle → generating → done', async () => {
    globalThis.fetch = makeMockFetch([{ type: 'done', data: { word_count: 100 } }]) as any

    const { startGeneration, getState } = useGeneration()
    const state = getState('proj1', 1)
    expect(state.status).toBe('idle')

    await startGeneration('proj1', 1, '第1章', { url: '/test' })
    expect(state.status).toBe('done')
  })

  it('onDone 抛异常 → 状态变 error', async () => {
    globalThis.fetch = makeMockFetch([{ type: 'done', data: {} }]) as any

    const { startGeneration, getState } = useGeneration()
    const state = getState('proj2', 1)

    await startGeneration('proj2', 1, '第1章', {
      url: '/test',
      onDone: async () => { throw new Error('保存炸了') },
    })

    expect(state.status).toBe('error')
    expect(state.errorMsg).toContain('保存炸了')
  })

  it('stopGeneration 清空状态', () => {
    const { stopGeneration, getState } = useGeneration()
    const state = getState('proj3', 5)
    state.status = 'generating'
    state.streamingText = '残留内容'
    state.errorMsg = '旧错误'

    stopGeneration('proj3', 5)

    expect(state.status).toBe('idle')
    expect(state.streamingText).toBe('')
    expect(state.errorMsg).toBe('')
    expect(state.elapsed).toBe(0)
  })

  it('多章独立状态', () => {
    const { getState } = useGeneration()
    const s1 = getState('proj4', 1)
    const s2 = getState('proj4', 2)

    s1.status = 'generating'
    expect(s2.status).toBe('idle')
  })

  it('正文生成与章纲生成互不干扰（同一章号，Codex 2026-09 P2 #18）', () => {
    const { getState } = useGeneration()
    const chapter = getState('proj6', 1)
    const outline = getState('proj6', 1, 'outline')

    chapter.status = 'generating'

    // 章纲的任务不能被正文的"正在生成"误判，否则章纲自动保存会被错误抑制
    expect(outline.status).toBe('idle')
    // 同一个键取回来的仍是同一份状态（含任务类型）
    expect(getState('proj6', 1).status).toBe('generating')
    expect(getState('proj6', 1, 'outline').status).toBe('idle')
    // 其它章也不受影响
    expect(getState('proj6', 2, 'outline').status).toBe('idle')
  })

  it('生成中不重复启动', async () => {
    const mockFetch = makeMockFetch([])
    globalThis.fetch = mockFetch as any

    const { startGeneration, getState } = useGeneration()
    const state = getState('proj5', 1)
    state.status = 'generating'

    await startGeneration('proj5', 1, '第1章', { url: '/test' })
    expect(mockFetch).not.toHaveBeenCalled()
  })
})
