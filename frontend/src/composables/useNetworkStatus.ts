/**
 * 网络状态监听 — 模块级单例
 *
 * 监听 online/offline 事件，状态变化时 toast 提示。
 * SSE 重连等场景可读取 online 状态决定是否重连。
 */
import { reactive } from 'vue'
import { ElMessage } from 'element-plus'

const state = reactive({
  online: typeof navigator !== 'undefined' ? navigator.onLine : true,
  wasOffline: false,
})

let initialized = false

function init() {
  if (initialized || typeof window === 'undefined') return
  initialized = true

  window.addEventListener('offline', () => {
    state.online = false
    state.wasOffline = true
    ElMessage.warning('网络已断开，部分功能不可用')
  })

  window.addEventListener('online', () => {
    state.online = true
    ElMessage.success('网络已恢复')
  })
}

export function useNetworkStatus() {
  init()
  return {
    online: () => state.online,
    wasOffline: () => state.wasOffline,
    resetWasOffline: () => { state.wasOffline = false },
  }
}
