import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { ReviewResult } from '@/types'
import { reviewApi } from '@/api/review'

export const useReviewStore = defineStore('review', () => {
  const reviewResult = ref<ReviewResult | null>(null)
  const reviewing = ref(false)
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchReview(projectId: string, chapterNumber: number) {
    loading.value = true
    try {
      const res = await reviewApi.getReview(projectId, chapterNumber)
      reviewResult.value = (res as any).data || res
      return reviewResult.value
    } catch (e: any) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function reviewChapter(projectId: string, chapterNumber: number, body?: { content: string; context?: string }) {
    reviewing.value = true
    error.value = null
    try {
      const res = await reviewApi.reviewChapter(
        projectId,
        chapterNumber,
        body || { content: '', context: '' }
      )
      reviewResult.value = (res as any).data || res
      return reviewResult.value
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      reviewing.value = false
    }
  }

  return {
    reviewResult, reviewing, loading, error,
    fetchReview, reviewChapter,
  }
})
