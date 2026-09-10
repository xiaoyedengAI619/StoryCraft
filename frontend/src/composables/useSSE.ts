import { ref } from 'vue'
import type { SSEStreamOptions } from '@/types/sse'

export function useSSE(maxRetries: number = 3) {
  const isConnected = ref(false)
  const error = ref<Error | null>(null)
  let abortController: AbortController | null = null
  let lastOptions: SSEStreamOptions | null = null
  let retryCount = 0

  async function connect(options: SSEStreamOptions): Promise<void> {
    lastOptions = options
    retryCount = 0
    await doConnect(options)
  }

  async function doConnect(options: SSEStreamOptions): Promise<void> {
    const {
      url,
      method = 'POST',
      body,
      headers = {},
      signal,
      onMessage,
      onError,
      onComplete,
    } = options

    abortController = new AbortController()
    const combinedSignal = signal
      ? combineSignals(signal, abortController.signal)
      : abortController.signal

    isConnected.value = true
    error.value = null

    try {
      const response = await fetch(url, {
        method,
        headers: {
          'Content-Type': 'application/json',
          ...headers,
        },
        body: body ? JSON.stringify(body) : undefined,
        signal: combinedSignal,
      })

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${response.statusText}`)
      }

      const reader = response.body?.getReader()
      if (!reader) {
        throw new Error('无法读取响应流')
      }

      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })

        // 解析 SSE 数据（data: {...} 格式）
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const jsonStr = line.slice(6).trim()
              if (!jsonStr) continue
              const parsed = JSON.parse(jsonStr)
              const eventType = parsed.type || parsed.event || 'message'
              const eventData = parsed.data || parsed
              onMessage(eventType, eventData)
            } catch (e) {
              // JSON 解析失败，跳过
              console.warn('SSE 解析失败:', line)
            }
          }
        }
      }

      // 处理剩余 buffer
      if (buffer.startsWith('data: ')) {
        try {
          const jsonStr = buffer.slice(6).trim()
          if (jsonStr) {
            const parsed = JSON.parse(jsonStr)
            const eventType = parsed.type || parsed.event || 'message'
            const eventData = parsed.data || parsed
            onMessage(eventType, eventData)
          }
        } catch {
          // 忽略
        }
      }

      onComplete?.()
      // 成功完成 → 重置重试计数
      retryCount = 0
    } catch (e: any) {
      if (e.name !== 'AbortError') {
        error.value = e
        onError?.(e)

        // 自动重连（指数退避）
        if (retryCount < maxRetries && lastOptions) {
          retryCount++
          const delay = Math.pow(2, retryCount - 1) * 1000 // 1s, 2s, 4s
          console.warn(`SSE 断线，${delay}ms 后重连 (${retryCount}/${maxRetries})`)
          setTimeout(() => {
            if (lastOptions) doConnect(lastOptions)
          }, delay)
          return
        }
      }
    } finally {
      isConnected.value = false
      abortController = null
    }
  }

  /** 手动重连 */
  async function reconnect(): Promise<void> {
    if (!lastOptions) return
    retryCount = 0
    await doConnect(lastOptions)
  }

  function disconnect(): void {
    if (abortController) {
      abortController.abort()
      abortController = null
    }
    isConnected.value = false
    lastOptions = null
    retryCount = 0
  }

  return { isConnected, error, connect, reconnect, disconnect }
}

function combineSignals(a: AbortSignal, b: AbortSignal): AbortSignal {
  const controller = new AbortController()
  const onAbort = () => controller.abort()
  a.addEventListener('abort', onAbort)
  b.addEventListener('abort', onAbort)
  if (a.aborted || b.aborted) controller.abort()
  return controller.signal
}
