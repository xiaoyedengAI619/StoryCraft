import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import type { Chapter, WritingBrief, PostProcessingResult } from '@/types'
import { chapterApi } from '@/api/chapters'

/** 保存目标：把"这次保存属于哪一章"在**调用时**钉死（而不是执行时读当前章节）。 */
export interface SaveTarget {
  chapterId: string
  baseRevision?: string
}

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

  // ── 读-改-写基准，**按章节**保存 ──
  // 为什么不能只用一个全局 baseRevision：切章时 A 的迟到保存响应会把 B 的基准改成 A 的，
  // 于是 B 的正常保存被误判为"版本过期"（Codex 2026-09 复现）。键里带稳定 chapter_id，
  // 章号重排也不影响归属。
  const currentProjectId = ref('')
  const baseRevisions = ref<Record<string, string>>({})
  const conflicts = ref<Record<string, boolean>>({})

  function chapterKey(projectId: string, chapterId: string) {
    return `${projectId}:${chapterId}`
  }

  function revisionOf(projectId: string, chapterId: string): string {
    if (!projectId || !chapterId) return ''
    return baseRevisions.value[chapterKey(projectId, chapterId)] || ''
  }

  function conflictOf(projectId: string, chapterId: string): boolean {
    if (!projectId || !chapterId) return false
    return Boolean(conflicts.value[chapterKey(projectId, chapterId)])
  }

  function markConflict(projectId: string, chapterId: string, flag: boolean) {
    if (!projectId || !chapterId) return
    conflicts.value = { ...conflicts.value, [chapterKey(projectId, chapterId)]: flag }
  }

  function rememberRevision(projectId: string, chapterId: string, revision?: string) {
    if (!projectId || !chapterId || !revision) return
    baseRevisions.value = { ...baseRevisions.value, [chapterKey(projectId, chapterId)]: revision }
  }

  const currentChapterId = computed(() => (currentChapter.value as any)?.chapter_id || '')
  const baseRevision = computed(() => revisionOf(currentProjectId.value, currentChapterId.value))
  const saveConflict = computed(() => conflictOf(currentProjectId.value, currentChapterId.value))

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

  let fetchSeq = 0
  let writeSeq = 0
  const lastWrite = new Map<string, number>()

  async function fetchChapter(projectId: string, chapterNumber: number, accept?: (chapter: Chapter) => boolean) {
    loading.value = true
    const seq = ++fetchSeq
    const beforeRead = writeSeq
    try {
      // 后端现在支持按 chapter_number 直接查询
      const res = await chapterApi.get(projectId, chapterNumber)
      // 迟到的响应不许覆盖新章：快速切 B、C 时如果 B 后返回，会把 C 从编辑器里顶掉
      if (seq !== fetchSeq) return null
      const data = (res as any).data || res
      if (accept && !accept(data)) return null
      if ((lastWrite.get(chapterKey(projectId, data?.chapter_id)) ?? 0) > beforeRead) return null
      currentProjectId.value = projectId
      currentChapter.value = data
      content.value = data?.content || ''
      savedContent.value = content.value
      rememberRevision(projectId, data?.chapter_id || '', data?.revision)
      markConflict(projectId, data?.chapter_id || '', false)
      return currentChapter.value
    } catch (e: any) {
      if (seq === fetchSeq) error.value = e.message
      throw e
    } finally {
      if (seq === fetchSeq) loading.value = false
    }
  }

  async function saveContent(
    projectId: string,
    chapterNumber: number,
    newContent: string,
    title?: string,
    target?: SaveTarget,
  ) {
    if (!chapterNumber || !projectId) return
    // 目标必须来自调用方（排队时就钉死）或当前章节；绝不"执行时再看当前是哪章"
    const chapterId = target?.chapterId || currentChapterId.value
    const expected = target?.baseRevision ?? (chapterId ? revisionOf(projectId, chapterId) : '')
    try {
      const res = await chapterApi.save(projectId, chapterNumber, {
        content: newContent,
        title,
        // 稳定 ID 交给后端校验"这个章号现在还是那一章吗"：章号会被重排改动，
        // 只在前端记账挡不住"排队 3 秒后章号已经指向另一章"。
        ...(chapterId ? { chapter_id: chapterId } : {}),
        ...(expected ? { expected_revision: expected } : {}),
      })
      const updated = (res as any).data || res
      const savedId = (updated as any)?.chapter_id || chapterId
      // 只更新**这次保存所属章节**的基准：A 的迟到响应不能改写 B 的基准
      lastWrite.set(chapterKey(projectId, savedId), ++writeSeq)
      rememberRevision(projectId, savedId, (updated as any)?.revision)
      markConflict(projectId, savedId, false)
      const isCurrent = chapterId
        ? savedId === currentChapterId.value
        : currentChapter.value?.chapter_number === chapterNumber
      if (isCurrent && currentProjectId.value === projectId) {
        // PUT 只回部分字段：**合并**而不是整体替换，否则 status/chapter_outline 等被抹掉，
        // 界面会显示"未知"状态、章纲也像是丢了
        currentChapter.value = { ...(currentChapter.value as any), ...(updated as any) }
        savedContent.value = newContent
        // 同步 store 里那份"当前正文"：审查等下游读的是它，
        // 不同步就会出现"编辑器是 Y、审查还是 X"（评审旧稿）
        content.value = newContent
      }
      return updated
    } catch (e: any) {
      if (e?.status === 409) {
        // 基准过期：服务端**没有写入**。标记冲突的是"这次保存所属的章节"，
        // 哪怕用户已经切到别的章，回来时也能看到提示。
        markConflict(projectId, chapterId, true)
        error.value =
          '这一章刚刚被 AI 或另一个会话改过，你的这次保存没有写进去（对方的内容没有被覆盖）。' +
          '请先重新加载这一章，对比确认后再保存。'
      } else {
        error.value = e.message
      }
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
    baseRevision, saveConflict, currentChapterId,
    fetchChapters, fetchChapter, saveContent, createChapter, fetchRagContext,
    revisionOf, conflictOf,
    setGenerating, setBrief, appendContent, setPostResult,
  }
})
