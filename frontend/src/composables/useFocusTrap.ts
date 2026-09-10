/**
 * 焦点锁定 — 将 Tab 键循环限制在指定容器内
 *
 * 用法：
 * const { trap, release } = useFocusTrap()
 * // 打开面板时
 * trap(panelRef.value)
 * // 关闭时
 * release()
 */
import { onUnmounted } from 'vue'

let activeHandler: ((e: KeyboardEvent) => void) | null = null
let activeContainer: HTMLElement | null = null

function getFocusable(el: HTMLElement): HTMLElement[] {
  return Array.from(
    el.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])')
  ).filter(item => item.offsetParent !== null)
}

export function useFocusTrap() {
  function trap(container: HTMLElement): void {
    release()
    activeContainer = container

    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        release()
        return
      }
      if (e.key !== 'Tab') return

      const focusable = getFocusable(container)
      if (focusable.length === 0) {
        e.preventDefault()
        container.focus()
        return
      }

      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      const active = document.activeElement as HTMLElement

      if (e.shiftKey) {
        if (active === first || !container.contains(active)) {
          e.preventDefault()
          last.focus()
        }
      } else {
        if (active === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }

    activeHandler = handler
    document.addEventListener('keydown', handler)

    // 初始聚焦容器
    container.setAttribute('tabindex', '-1')
    container.focus()
  }

  function release(): void {
    if (activeHandler) {
      document.removeEventListener('keydown', activeHandler)
      activeHandler = null
    }
    if (activeContainer) {
      activeContainer.removeAttribute('tabindex')
      activeContainer = null
    }
  }

  onUnmounted(release)

  return { trap, release }
}
