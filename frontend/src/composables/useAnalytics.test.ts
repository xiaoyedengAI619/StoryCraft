import { afterEach, describe, expect, it, vi } from 'vitest'

describe('useAnalytics', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
    vi.resetModules()
  })

  it('启用埋点但未配置端点时不请求不存在的后端接口', async () => {
    vi.stubEnv('VITE_ENABLE_ANALYTICS', 'true')
    vi.stubEnv('VITE_ANALYTICS_ENDPOINT', '')
    const fetchMock = vi.fn()
    globalThis.fetch = fetchMock

    const { useAnalytics } = await import('./useAnalytics')
    useAnalytics().track('chapter_generated')

    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('只向显式配置的埋点端点发送事件', async () => {
    vi.stubEnv('VITE_ENABLE_ANALYTICS', 'true')
    vi.stubEnv('VITE_ANALYTICS_ENDPOINT', 'https://metrics.example.test/events')
    const fetchMock = vi.fn().mockResolvedValue({ ok: true })
    globalThis.fetch = fetchMock

    const { useAnalytics } = await import('./useAnalytics')
    useAnalytics().track('chapter_generated', { chapter: 2 })

    expect(fetchMock).toHaveBeenCalledWith(
      'https://metrics.example.test/events',
      expect.objectContaining({ method: 'POST' }),
    )
  })
})
