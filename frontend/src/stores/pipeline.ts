import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { PipelineGraph, Pipeline } from '@/types'
import { pipelineApi } from '@/api/review'

export const usePipelineStore = defineStore('pipeline', () => {
  const graphData = ref<PipelineGraph | null>(null)
  const pipelines = ref<Pipeline[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchPipelineGraph(projectId: string) {
    loading.value = true
    try {
      const res = await pipelineApi.getGraph(projectId)
      graphData.value = (res as any).data || res
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function fetchPipelines(projectId: string) {
    loading.value = true
    try {
      const res = await pipelineApi.listPipelines(projectId)
      pipelines.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  return {
    graphData, pipelines, loading, error,
    fetchPipelineGraph, fetchPipelines,
  }
})
