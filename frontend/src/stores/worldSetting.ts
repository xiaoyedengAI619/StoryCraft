import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { WorldSetting, HardRule } from '@/types'
import { settingsApi } from '@/api/settings'

export const useWorldSettingStore = defineStore('worldSetting', () => {
  const worldSetting = ref<WorldSetting | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchWorldSetting(projectId: string) {
    loading.value = true
    try {
      const res = await settingsApi.getWorldSetting(projectId)
      worldSetting.value = (res as any).data || res
      return worldSetting.value
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function updateWorldSetting(projectId: string, data: Partial<WorldSetting>) {
    try {
      const res = await settingsApi.updateWorldSetting(projectId, data)
      worldSetting.value = (res as any).data || res
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function updateHardRules(projectId: string, rules: HardRule[]) {
    try {
      await settingsApi.updateHardRules(projectId, rules)
      if (worldSetting.value) {
        worldSetting.value.hard_rules = rules
      }
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  return {
    worldSetting, loading, error,
    fetchWorldSetting, updateWorldSetting, updateHardRules,
  }
})
