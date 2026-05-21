import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { DiagnosticIssue, DiagnosticSummary } from '@/types'
import { diagnosticsApi } from '@/api/review'

export const useDiagnosticsStore = defineStore('diagnostics', () => {
  const issues = ref<DiagnosticIssue[]>([])
  const summary = ref<DiagnosticSummary | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchDiagnostics(projectId: string) {
    loading.value = true
    try {
      const res = await diagnosticsApi.getDiagnostics(projectId)
      const data = (res as any).data || res
      issues.value = data.issues || []
      summary.value = data.summary || null
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function runDiagnostics(projectId: string) {
    loading.value = true
    try {
      const res = await diagnosticsApi.runDiagnostics(projectId)
      const data = (res as any).data || res
      issues.value = data.issues || []
      summary.value = data.summary || null
      return data
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  return {
    issues, summary, loading, error,
    fetchDiagnostics, runDiagnostics,
  }
})
