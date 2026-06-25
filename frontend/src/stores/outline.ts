import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Outline, DetailedOutline, RhythmBudget } from '@/types'
import { outlineApi } from '@/api/outlines'

export const useOutlineStore = defineStore('outline', () => {
  const outline = ref<Outline | null>(null)
  const detailedOutline = ref<DetailedOutline | null>(null)
  const rhythmBudget = ref<RhythmBudget | null>(null)
  const generating = ref(false)
  const generationProgress = ref(0)
  const generationMessage = ref('')
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchOutline(projectId: string) {
    loading.value = true
    try {
      const res = await outlineApi.getDetailedOutline(projectId)
      outline.value = (res as any).data || res
      return outline.value
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function saveOutline(projectId: string, content: string) {
    try {
      const res = await outlineApi.updateDetailedOutline(projectId, { content })
      detailedOutline.value = (res as any).data || res
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchDetailedOutline(projectId: string) {
    loading.value = true
    try {
      const res = await outlineApi.getDetailedOutline(projectId)
      detailedOutline.value = (res as any).data || res
      return detailedOutline.value
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function saveDetailedOutline(projectId: string, content: string) {
    try {
      const res = await outlineApi.updateDetailedOutline(projectId, { content })
      detailedOutline.value = (res as any).data || res
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchRhythmBudget(projectId: string) {
    try {
      const res = await outlineApi.getRhythmBudget(projectId)
      rhythmBudget.value = (res as any).data || res
      return rhythmBudget.value
    } catch (e: any) {
      error.value = e.message
    }
  }

  function setGenerating(gen: boolean) {
    generating.value = gen
    generationProgress.value = 0
    generationMessage.value = ''
  }

  function updateProgress(progress: number, message: string) {
    generationProgress.value = progress
    generationMessage.value = message
  }

  return {
    outline, detailedOutline, rhythmBudget,
    generating, generationProgress, generationMessage,
    loading, error,
    fetchOutline, saveOutline, fetchDetailedOutline, saveDetailedOutline,
    fetchRhythmBudget, setGenerating, updateProgress,
  }
})
