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

  /**
   * 加载项目总纲（GET /outline）。
   * 注意：这里以前调用的是 getDetailedOutline —— 那是另一个资源，
   * 导致 OutlineWorkspace 显示/保存的都是细纲，并与 DetailedOutlineView 互相覆盖。
   */
  async function fetchOutline(projectId: string) {
    loading.value = true
    try {
      const res = await outlineApi.getOutline(projectId)
      outline.value = (res as any).data ?? null
      return outline.value
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  /**
   * 保存项目总纲（PUT /outline）。
   * 后端要求 {outline, chapters}，chapters 必填；返回体不含 outline，
   * 因此保留本地 outline 状态（用新内容合并），不要用响应覆盖。
   */
  async function saveOutline(
    projectId: string,
    content: string,
    chapters: Array<{ chapter_number: number; title: string; word_count?: number }> = [],
  ) {
    try {
      const current: any = outline.value || {}
      await outlineApi.updateOutline(projectId, {
        outline: {
          title: current.title ?? '',
          theme: current.theme ?? '',
          core_conflict: current.core_conflict ?? '',
          sections: current.sections ?? [],
          content,
        },
        chapters,
      })
      if (outline.value) {
        outline.value = { ...outline.value, content }
      }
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
