import { ref, onMounted, onUnmounted } from 'vue'

export interface UndoRedoState {
  /** 当前内容 */
  current: string
  /** 撤销栈 */
  undoStack: string[]
  /** 重做栈 */
  redoStack: string[]
}

/**
 * 编辑内容撤销/重做
 *
 * @param getContent 获取当前内容的函数
 * @param setContent 设置内容的函数
 * @param maxHistory 最大历史步数（默认 50）
 */
export function useUndoRedo(
  getContent: () => string,
  setContent: (val: string) => void,
  maxHistory: number = 50,
) {
  const undoStack = ref<string[]>([])
  const redoStack = ref<string[]>([])
  const canUndo = ref(false)
  const canRedo = ref(false)

  /** 记录当前状态到撤销栈（在内容变化前调用） */
  function pushState() {
    const val = getContent()
    if (!val) return
    // 避免连续相同内容
    const last = undoStack.value[undoStack.value.length - 1]
    if (last === val) return

    undoStack.value.push(val)
    if (undoStack.value.length > maxHistory) {
      undoStack.value.shift()
    }
    redoStack.value = []
    canUndo.value = undoStack.value.length > 0
    canRedo.value = false
  }

  function undo() {
    if (undoStack.value.length === 0) return
    const prev = undoStack.value.pop()!
    redoStack.value.push(getContent())
    setContent(prev)
    canUndo.value = undoStack.value.length > 0
    canRedo.value = true
  }

  function redo() {
    if (redoStack.value.length === 0) return
    const next = redoStack.value.pop()!
    undoStack.value.push(getContent())
    setContent(next)
    canUndo.value = true
    canRedo.value = redoStack.value.length > 0
  }

  function reset() {
    undoStack.value = []
    redoStack.value = []
    canUndo.value = false
    canRedo.value = false
  }

  // 监听快捷键
  function handleKeydown(e: KeyboardEvent) {
    if (e.ctrlKey && e.key === 'z') {
      e.preventDefault()
      if (e.shiftKey) {
        redo()
      } else {
        undo()
      }
    } else if (e.ctrlKey && e.key === 'y') {
      e.preventDefault()
      redo()
    }
  }

  onMounted(() => {
    window.addEventListener('keydown', handleKeydown)
  })

  onUnmounted(() => {
    window.removeEventListener('keydown', handleKeydown)
  })

  return {
    undoStack,
    redoStack,
    canUndo,
    canRedo,
    pushState,
    undo,
    redo,
    reset,
  }
}
