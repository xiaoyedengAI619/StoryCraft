/**
 * Feature flags — 从 VITE_FLAG_* 环境变量读取
 *
 * 用法：
 *   import { useFeatureFlags } from '@/composables/useFeatureFlags'
 *   const { isEnabled } = useFeatureFlags()
 *   if (isEnabled('pipeline_debug')) { ... }
 */
import { readonly } from 'vue'

const flags = {
  pipeline_debug: import.meta.env.VITE_FLAG_PIPELINE_DEBUG === 'true',
  entity_graph: import.meta.env.VITE_FLAG_ENTITY_GRAPH === 'true',
  diagnostics: import.meta.env.VITE_FLAG_DIAGNOSTICS === 'true',
}

export type FlagName = keyof typeof flags

export function useFeatureFlags() {
  function isEnabled(name: FlagName): boolean {
    return flags[name] ?? false
  }

  return {
    flags: readonly(flags),
    isEnabled,
  }
}
