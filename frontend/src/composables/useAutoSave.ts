import { ref, watch } from 'vue'

export function useAutoSave(
  content: () => string | undefined,
  saveFn: (content: string) => Promise<void>,
  delay: number = 2000
) {
  const saving = ref(false)
  const lastSaved = ref<string | null>(null)
  const hasUnsavedChanges = ref(false)

  let timer: ReturnType<typeof setTimeout> | null = null

  function trigger() {
    if (timer) clearTimeout(timer)
    timer = setTimeout(async () => {
      const currentContent = content()
      if (currentContent === undefined || currentContent === lastSaved.value) return

      saving.value = true
      try {
        await saveFn(currentContent)
        lastSaved.value = currentContent
        hasUnsavedChanges.value = false
      } catch {
        hasUnsavedChanges.value = true
      } finally {
        saving.value = false
      }
    }, delay)
  }

  function cancel() {
    if (timer) {
      clearTimeout(timer)
      timer = null
    }
  }

  function reset() {
    cancel()
    lastSaved.value = null
    hasUnsavedChanges.value = false
    saving.value = false
  }

  return {
    saving,
    lastSaved,
    hasUnsavedChanges,
    trigger,
    cancel,
    reset,
  }
}
