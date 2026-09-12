/**
 * 用户行为埋点 — 轻量级
 *
 * 仅在 VITE_ENABLE_ANALYTICS=true 且配置 VITE_ANALYTICS_ENDPOINT 时发送。
 * 未配置端点时只输出调试日志，避免请求不存在的后端接口。
 *
 * 用法：
 *   import { useAnalytics } from '@/composables/useAnalytics'
 *   const { track } = useAnalytics()
 *   track('chapter_generated', { chapter: 5, word_count: 3500 })
 */

const enabled = import.meta.env.VITE_ENABLE_ANALYTICS === 'true'
const endpoint = import.meta.env.VITE_ANALYTICS_ENDPOINT?.trim()

export function useAnalytics() {
  function track(event: string, props?: Record<string, any>): void {
    if (enabled && endpoint) {
      fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event, props, timestamp: Date.now() }),
      }).catch(() => {
        // 埋点失败不影响业务，静默
      })
    } else {
      console.debug('[analytics]', event, props ?? '')
    }
  }

  return { track }
}
