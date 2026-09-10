import { describe, it, expect, vi } from 'vitest'
import { useUndoRedo } from './useUndoRedo'

// mock onMounted/onUnmounted
vi.mock('vue', async () => {
  const actual = await vi.importActual('vue')
  return {
    ...actual,
    onMounted: (fn: () => void) => fn(),
    onUnmounted: () => {},
  }
})

describe('useUndoRedo', () => {
  it('pushState / undo / redo 基本流程', () => {
    let content = 'A'
    const { pushState, undo, redo, canUndo, canRedo } = useUndoRedo(
      () => content,
      (val) => { content = val },
    )

    // pushState 应在内容变化前调用，保存将要被覆盖的当前状态
    pushState()          // 保存 'A'
    content = 'B'
    pushState()          // 保存 'B'
    content = 'C'

    // undoStack = ['A', 'B']
    expect(canUndo.value).toBe(true)

    undo()               // 弹出 'B'，当前 'C' 入 redo，content = 'B'
    expect(content).toBe('B')
    expect(canRedo.value).toBe(true)

    redo()               // 弹出 'C'，当前 'B' 入 undo，content = 'C'
    expect(content).toBe('C')
  })

  it('maxHistory 上限', () => {
    let content = ''
    const { pushState, undoStack } = useUndoRedo(
      () => content,
      (val) => { content = val },
      3,
    )

    for (let i = 0; i < 5; i++) {
      content = `v${i}`
      pushState()
    }

    expect(undoStack.value.length).toBeLessThanOrEqual(3)
  })

  it('重复内容不压栈', () => {
    let content = 'same'
    const { pushState, undoStack } = useUndoRedo(
      () => content,
      (val) => { content = val },
    )

    // 第一次 pushState 会压入（栈为空时无 last 可比较）
    pushState()
    // 后续相同内容不压入
    pushState()
    pushState()

    expect(undoStack.value.length).toBe(1)
  })
})
