import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Chapter, WritingBrief, PostProcessingResult } from '@/types'
import { chapterApi } from '@/api/chapters'

export const useChapterStore = defineStore('chapter', () => {
  const chapters = ref<Chapter[]>([])
  const currentChapter = ref<Chapter | null>(null)
  const content = ref('')
  const savedContent = ref('')
  const generating = ref(false)
  const brief = ref<WritingBrief | null>(null)
  const postResult = ref<PostProcessingResult | null>(null)
  const ragContext = ref<any>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchChapters(projectId: string) {
    loading.value = true
    try {
      const res = await chapterApi.list(projectId)
      chapters.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function fetchChapter(projectId: string, chapterNumber: number) {
    loading.value = true
    try {
      // 后端现在支持按 chapter_number 直接查询
      const res = await chapterApi.get(projectId, chapterNumber)
      currentChapter.value = (res as any).data || res
      content.value = currentChapter.value?.content || ''
      savedContent.value = content.value
      return currentChapter.value
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function saveContent(projectId: string, chapterNumber: number, newContent: string, title?: string) {
    if (!chapterNumber || !projectId) return
    try {
      const res = await chapterApi.save(projectId, chapterNumber, {
        content: newContent,
        title,
      })
      const updated = (res as any).data || res
      if (currentChapter.value?.chapter_number === chapterNumber) {
        currentChapter.value = updated
        savedContent.value = newContent
      }
      return updated
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function createChapter(projectId: string, data: any) {
    try {
      const res = await chapterApi.create(projectId, data)
      const chapter = (res as any).data || res
      chapters.value.push(chapter)
      return chapter
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchRagContext(projectId: string, chapterNumber: number) {
    try {
      const res = await chapterApi.getRagContext(projectId, chapterNumber)
      ragContext.value = (res as any).data || res
      return ragContext.value
    } catch (e: any) {
      error.value = e.message
    }
  }

  function setGenerating(gen: boolean) {
    generating.value = gen
    if (!gen) {
      brief.value = null
      postResult.value = null
    }
  }

  function setBrief(b: WritingBrief) {
    brief.value = b
  }

  function appendContent(text: string) {
    content.value += text
  }

  function setPostResult(result: PostProcessingResult) {
    postResult.value = result
  }

  return {
    chapters, currentChapter, content, savedContent, generating,
    brief, postResult, ragContext, loading, error,
    fetchChapters, fetchChapter, saveContent, createChapter, fetchRagContext,
    setGenerating, setBrief, appendContent, setPostResult,
  }
})
