import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

// mock ElMessage
vi.mock('element-plus', () => ({
  ElMessage: {
    warning: vi.fn(),
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  },
}))

import { useNetworkStatus } from './useNetworkStatus'

describe('useNetworkStatus', () => {
  beforeEach(() => {
    // 重置 navigator.onLine
    Object.defineProperty(navigator, 'onLine', {
      configurable: true,
      value: true,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('初始状态 online', () => {
    const { online } = useNetworkStatus()
    expect(online()).toBe(true)
  })

  it('offline 事件触发状态切换', () => {
    const { online, wasOffline } = useNetworkStatus()

    Object.defineProperty(navigator, 'onLine', { configurable: true, value: false })
    window.dispatchEvent(new Event('offline'))

    expect(online()).toBe(false)
    expect(wasOffline()).toBe(true)
  })

  it('online 事件恢复状态', () => {
    const { online } = useNetworkStatus()

    Object.defineProperty(navigator, 'onLine', { configurable: true, value: false })
    window.dispatchEvent(new Event('offline'))

    Object.defineProperty(navigator, 'onLine', { configurable: true, value: true })
    window.dispatchEvent(new Event('online'))

    expect(online()).toBe(true)
  })
})
