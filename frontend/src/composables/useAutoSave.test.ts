import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { useAutoSave } from './useAutoSave'

describe('useAutoSave', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('debounce 生效 — 立即调用不触发保存', () => {
    const saveFn = vi.fn()
    let content = 'hello'
    const { trigger } = useAutoSave(() => content, saveFn, 1000)

    trigger()
    expect(saveFn).not.toHaveBeenCalled()

    vi.advanceTimersByTime(999)
    expect(saveFn).not.toHaveBeenCalled()

    vi.advanceTimersByTime(1)
    expect(saveFn).toHaveBeenCalledWith('hello')
  })

  it('相同内容不保存', async () => {
    const saveFn = vi.fn().mockResolvedValue(undefined)
    let content = 'same'
    const { trigger, lastSaved } = useAutoSave(() => content, saveFn, 500)

    trigger()
    await vi.runAllTimersAsync()
    expect(saveFn).toHaveBeenCalledTimes(1)
    expect(lastSaved.value).toBe('same')

    trigger()
    await vi.runAllTimersAsync()
    expect(saveFn).toHaveBeenCalledTimes(1)
  })

  it('saveFn 抛异常 → hasUnsavedChanges = true', async () => {
    const saveFn = vi.fn().mockRejectedValue(new Error('网络错误'))
    let content = 'data'
    const { trigger, hasUnsavedChanges } = useAutoSave(() => content, saveFn, 500)

    trigger()
    await vi.runAllTimersAsync()

    expect(hasUnsavedChanges.value).toBe(true)
  })
})
