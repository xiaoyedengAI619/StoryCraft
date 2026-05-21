import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { ProjectStateVars, ForeshadowingRecord, StrandStats, TrendDataPoint } from '@/types'
import { stateApi } from '@/api/states'

export const useStateStore = defineStore('state', () => {
  const projectState = ref<ProjectStateVars | null>(null)
  const foreshadowing = ref<ForeshadowingRecord[]>([])
  const strandStats = ref<StrandStats[]>([])
  const trends = ref<TrendDataPoint[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchProjectState(projectId: string) {
    try {
      const res = await stateApi.getProjectState(projectId)
      projectState.value = (res as any).data || res
      return projectState.value
    } catch (e: any) {
      error.value = e.message
    }
  }

  async function fetchForeshadowing(projectId: string, filters?: { status?: string }) {
    loading.value = true
    try {
      const res = await stateApi.listForeshadowing(projectId, filters)
      foreshadowing.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function fetchStrandStats(projectId: string) {
    try {
      const res = await stateApi.getStrandStats(projectId)
      strandStats.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
    }
  }

  async function fetchTrends(projectId: string) {
    try {
      const res = await stateApi.getTrends(projectId)
      trends.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
    }
  }

  return {
    projectState, foreshadowing, strandStats, trends, loading, error,
    fetchProjectState, fetchForeshadowing, fetchStrandStats, fetchTrends,
  }
})
