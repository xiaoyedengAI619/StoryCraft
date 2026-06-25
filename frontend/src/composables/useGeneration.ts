/**
 * 全局章节/大纲生成管理器
 *
 * 核心设计（对标 Sudowrite / NovelAI）：
 * - 每章独立生成状态，切换章节不中断、不串内容
 * - SSE 连接挂在模块级 reactive 上，页面卸载不影响后台生成
 * - 页面只负责触发和读取状态，不持有连接生命周期
 */
import { reactive } from 'vue'
import { ElMessage } from 'element-plus'

export type GenStatus = 'idle' | 'generating' | 'done' | 'error'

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

function stateKey(projectId: string, key: string | number): string {
  return `${projectId}:${key}`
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

export function useGeneration() {

  /** 获取某章/大纲的生成状态 */
  function getState(projectId: string, key: string | number): GenState {
    return ensureState(stateKey(projectId, key), String(key))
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
      onContent?: (text: string) => void
      /** 自定义 SSE 事件处理（用于非标准事件），返回 true 表示已处理 */
      onEvent?: (eventType: string, data: any) => boolean
      /** done 回调，返回 false 表示不自动 toast；可为 async */
      onDone?: (result: any, fullText: string) => Promise<boolean | void> | boolean | void
    },
  ): Promise<void> {
    const k = stateKey(projectId, key)
    const state = ensureState(k, label)

    if (state.status === 'generating') {
      ElMessage.warning(`${label} 正在生成中，请等待完成`)
      return
    }

    // 重置状态
    state.status = 'generating'
    state.streamingText = ''
    state.elapsed = 0
    state.errorMsg = ''

    const abort = new AbortController()
    activeAborts.set(k, abort)

    // 计时器
    const tickMs = 100
    const timer = setInterval(() => {
      state.elapsed += tickMs
    }, tickMs)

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
            // JSON 解析失败，跳过
            continue
          }
          const eventType = parsed.type || 'message'
          const data = parsed.data ?? parsed

          // 先交给页面自定义处理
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
              // complete: 章纲生成的完成事件，outline 在 data.outline 中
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
              return
            }
            case 'error':
              state.errorMsg = data?.message || '未知错误'
              state.status = 'error'
              ElMessage.error(`${label} 生成失败：${state.errorMsg}`)
              return
          }
        }
      }

      // 流式连接意外关闭（无 done 事件）
      if (state.streamingText) {
        state.status = 'done'
        ElMessage.success(`${label} 生成完成`)
      } else {
        state.status = 'error'
        state.errorMsg = '连接意外关闭'
      }
    } catch (e: any) {
      if (e.name !== 'AbortError') {
        state.errorMsg = e.message || '网络错误'
        state.status = 'error'
        ElMessage.error(`${label} 生成失败：${state.errorMsg}`)
      }
    } finally {
      clearInterval(timer)
      activeAborts.delete(k)
      state.elapsed = 0
    }
  }

  /** 停止指定生成 */
  function stopGeneration(projectId: string, key: string | number) {
    const k = stateKey(projectId, key)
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
