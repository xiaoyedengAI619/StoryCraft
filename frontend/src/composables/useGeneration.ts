/**
 * 全局章节/大纲生成管理器
 *
 * 核心设计（对标 Sudowrite / NovelAI）：
 * - 每章独立生成状态，切换章节不中断、不串内容
 * - SSE 连接挂在模块级 reactive 上，页面卸载不影响后台生成
 * - 页面只负责触发和读取状态，不持有连接生命周期
 * - 生成 POST 不自动重发，避免断网时重复生成和覆盖正文
 */
import { reactive } from 'vue'
import { ElMessage } from 'element-plus'
import { useNetworkStatus } from '@/composables/useNetworkStatus'

export type GenStatus = 'idle' | 'generating' | 'done' | 'error'

/** 生成任务类型：正文 or 章纲。两者状态必须分开记（同章号会撞键）。 */
export type GenKind = 'chapter' | 'outline'

export interface GenState {
  status: GenStatus
  streamingText: string
  elapsed: number
  errorMsg: string
  chapterLabel: string  // "第5章" 或 "总纲" 等
}

// 模块级单例 — 不随组件销毁
const states = reactive<Record<string, GenState>>({})
const activeAborts = new Map<string, AbortController>()

// 记录每个生成任务的原始 options，用于重连
const pendingOptions = new Map<string, {
  projectId: string
  key: string | number
  label: string
  options: any
}>()

const MAX_RETRIES = 2

/**
 * 生成任务的键必须带**任务类型**：正文生成与章纲生成都以"项目 + 章号"为键时，
 * 两个任务会互相误判"正在生成"（章纲自动保存还会被正文生成错误抑制）。
 * 默认 'chapter' 保持旧调用方语义不变。
 */
function stateKey(projectId: string, key: string | number, kind: GenKind = 'chapter'): string {
  return `${projectId}:${kind}:${key}`
}

function ensureState(key: string, label: string): GenState {
  if (!states[key]) {
    states[key] = reactive({
      status: 'idle',
      streamingText: '',
      elapsed: 0,
      errorMsg: '',
      chapterLabel: label,
    })
  }
  return states[key]
}

async function sleep(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms))
}

export function useGeneration() {

  /** 获取某章（kind='chapter'）或该章章纲（kind='outline'）的生成状态 */
  function getState(projectId: string, key: string | number, kind: GenKind = 'chapter'): GenState {
    return ensureState(stateKey(projectId, key, kind), String(key))
  }

  /** 是否有任何生成正在进行 */
  function hasAnyActive(projectId: string): boolean {
    const prefix = `${projectId}:`
    return Object.keys(states).some(k => k.startsWith(prefix) && states[k].status === 'generating')
  }

  /** 检查是否可以开始（同名任务不重复启动） */
  function canStart(projectId: string, key: string | number): boolean {
    const s = getState(projectId, key)
    return s.status !== 'generating'
  }

  /**
   * 启动全局生成
   *
   * @param projectId   项目 ID
   * @param key         标识符（章节号或 'outline'/'detailed-outline' 等）
   * @param label       显示标签
   * @param options     SSE 连接参数 + 回调
   */
  async function startGeneration(
    projectId: string,
    key: string | number,
    label: string,
    options: {
      url: string
      method?: string
      body?: any
      /** 任务类型：正文 'chapter'（默认）或章纲 'outline'，用于隔离两者的状态键 */
      kind?: GenKind
      onContent?: (text: string) => void
      /** 自定义 SSE 事件处理（用于非标准事件），返回 true 表示已处理 */
      onEvent?: (eventType: string, data: any) => boolean
      /** done 回调，返回 false 表示不自动 toast；可为 async */
      onDone?: (result: any, fullText: string) => Promise<boolean | void> | boolean | void
    },
  ): Promise<void> {
    const kind: GenKind = options.kind || 'chapter'
    const k = stateKey(projectId, key, kind)
    const state = ensureState(k, label)

    if (state.status === 'generating') {
      ElMessage.warning(`${label} 正在生成中，请等待完成`)
      return
    }

    // 记录 options 以便重连
    pendingOptions.set(k, { projectId, key, label, options })

    // 重置状态
    state.status = 'generating'
    state.streamingText = ''
    state.elapsed = 0
    state.errorMsg = ''

    await runWithRetry(k, state, label, options, 0)
  }

  /**
   * 带重连的 SSE 执行
   * 网络中断（非用户 abort）时指数退避重试，最多 MAX_RETRIES 次
   */
  async function runWithRetry(
    k: string,
    state: GenState,
    label: string,
    options: any,
    retryCount: number,
  ): Promise<void> {
    const { online } = useNetworkStatus()
    const abort = activeAborts.get(k) ?? new AbortController()
    activeAborts.set(k, abort)

    // 计时器
    const tickMs = 100
    let timer: ReturnType<typeof setInterval> | null = setInterval(() => {
      state.elapsed += tickMs
    }, tickMs)

    let userAborted = false

    try {
      const resp = await fetch(options.url, {
        method: options.method || 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: options.body ? JSON.stringify(options.body) : undefined,
        signal: abort.signal,
      })

      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`)
      }

      const reader = resp.body?.getReader()
      if (!reader) throw new Error('无法读取流')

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
          const jsonStr = line.slice(6).trim()
          if (!jsonStr) continue
          let parsed: any
          try {
            parsed = JSON.parse(jsonStr)
          } catch {
            continue
          }
          const eventType = parsed.type || 'message'
          const data = parsed.data ?? parsed

          if (options.onEvent?.(eventType, data)) continue

          switch (eventType) {
            case 'content':
              state.streamingText += typeof data === 'string' ? data : (data.content || '')
              options.onContent?.(typeof data === 'string' ? data : (data.content || ''))
              break
            case 'progress':
            case 'post_processing':
            case 'brief':
              break
            case 'result':
            case 'done':
            case 'complete': {
              const fullText = state.streamingText
              let silent: boolean | void = false
              try {
                silent = await options.onDone?.(data, fullText)
              } catch (e: any) {
                state.errorMsg = e?.message || '保存失败'
                state.status = 'error'
                ElMessage.error(`${label} 保存失败：${state.errorMsg}`)
                return
              }
              if (silent !== false) {
                ElMessage.success(`${label} 生成完成`)
              }
              state.status = 'done'
              pendingOptions.delete(k)
              return
            }
            case 'error':
              state.errorMsg = data?.message || '未知错误'
              state.status = 'error'
              ElMessage.error(`${label} 生成失败：${state.errorMsg}`)
              pendingOptions.delete(k)
              return
          }
        }
      }

      // 保留收到的草稿，但没有服务端完成事件不能认定生成和保存成功。
      throw new Error('连接提前结束，未收到完成确认；请检查已保存内容后再重试')
    } catch (e: any) {
      if (e.name === 'AbortError') {
        userAborted = true
        // 用户主动中止 → 不重连
        return
      }

      // 网络错误 → 尝试重连
      if ((options.method || 'POST').toUpperCase() === 'GET' && !state.streamingText && retryCount < MAX_RETRIES && !userAborted) {
        const delay = Math.pow(2, retryCount) * 1000 // 1s, 2s

        // 离线时等待恢复
        if (!online()) {
          ElMessage.info(`${label} 网络已断开，恢复后自动重连`)
          await waitForOnline()
        }

        ElMessage.info(`${label} 正在重连... (${retryCount + 1}/${MAX_RETRIES})`)
        await sleep(delay)
        if (abort.signal.aborted) return

        // 重建 AbortController
        activeAborts.delete(k)
        const newAbort = new AbortController()
        activeAborts.set(k, newAbort)

        await runWithRetry(k, state, label, options, retryCount + 1)
        return
      }

      state.errorMsg = e.message || '网络错误'
      state.status = 'error'
      ElMessage.error(`${label} 生成失败：${state.errorMsg}`)
      pendingOptions.delete(k)
    } finally {
      if (timer) {
        clearInterval(timer)
        timer = null
      }
      activeAborts.delete(k)
      state.elapsed = 0
    }
  }

  /** 等待网络恢复（轮询，最多等 30 秒） */
  async function waitForOnline(): Promise<void> {
    const { online } = useNetworkStatus()
    for (let i = 0; i < 60; i++) {
      if (online()) return
      await sleep(500)
    }
  }

  /** 停止指定生成 */
  function stopGeneration(projectId: string, key: string | number, kind: GenKind = 'chapter') {
    const k = stateKey(projectId, key, kind)
    activeAborts.get(k)?.abort()
    activeAborts.delete(k)
    if (states[k]) {
      states[k].status = 'idle'
      states[k].elapsed = 0
      states[k].streamingText = ''
      states[k].errorMsg = ''
    }
  }

  return {
    getState,
    hasAnyActive,
    canStart,
    startGeneration,
    stopGeneration,
  }
}
