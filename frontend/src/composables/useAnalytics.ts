/**
 * 用户行为埋点 — 轻量级
 *
 * VITE_ENABLE_ANALYTICS=true 时 POST 到 /api/v1/analytics/track
 * 否则 console.debug
 *
 * 用法：
 *   import { useAnalytics } from '@/composables/useAnalytics'
 *   const { track } = useAnalytics()
 *   track('chapter_generated', { chapter: 5, word_count: 3500 })
 */

const enabled = import.meta.env.VITE_ENABLE_ANALYTICS === 'true'

export function useAnalytics() {
  function track(event: string, props?: Record<string, any>): void {
    if (enabled) {
      fetch('/api/v1/analytics/track', {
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
