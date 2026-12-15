import { describe, it, expect, vi, beforeEach } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

// 版本基准（revision）协议：读取时记下、保存时回传、过期时**不覆盖对方**。
// 后端已按 409 拒绝旧稿（tests/test_chapter_revision_api.py），这里保证前端真的
// 把基准带上、并且在被拒时不清掉用户没保存的内容。
vi.mock('@/api/chapters', () => ({
  chapterApi: {
    list: vi.fn(),
    get: vi.fn(),
    save: vi.fn(),
    create: vi.fn(),
    delete: vi.fn(),
    reorder: vi.fn(),
    getRagContext: vi.fn(),
  },
}))

import { chapterApi } from '@/api/chapters'
import { useChapterStore } from './chapter'

const detailPayload = (revision: string, content = '正文') => ({
  data: {
    chapter_id: 'c1',
    chapter_number: 1,
    title: '第 1 章',
    status: 'writing',
    word_count: 2,
    content,
    revision,
  },
})

function conflictError(detail = '章节已被修改：你基于的版本已经过期') {
  const err = new Error(detail) as Error & { status?: number; detail?: string }
  err.status = 409
  err.detail = detail
  return err
}

describe('chapter store · 读-改-写基准', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('保存成功后旧读取不能回退同章内容和基准', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.get).mockResolvedValueOnce(detailPayload('r1') as any)
    await store.fetchChapter('p', 1)
    let release!: (value: any) => void
    vi.mocked(chapterApi.get).mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    const pending = store.fetchChapter('p', 1)
    vi.mocked(chapterApi.save).mockResolvedValueOnce(detailPayload('r2', '新稿') as any)
    await store.saveContent('p', 1, '新稿')
    release(detailPayload('r1'))
    await pending
    expect([store.baseRevision, store.content]).toEqual(['r2', '新稿'])
  })

  it('读取章节时记下 revision', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.get).mockResolvedValue(detailPayload('r0') as any)

    await store.fetchChapter('p', 1)

    expect(store.baseRevision).toBe('r0')
    expect(store.saveConflict).toBe(false)
  })

  it('保存时带上 reading 时拿到的基准', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.get).mockResolvedValue(detailPayload('r0') as any)
    vi.mocked(chapterApi.save).mockResolvedValue(detailPayload('r1', '改过的正文') as any)
    await store.fetchChapter('p', 1)

    await store.saveContent('p', 1, '改过的正文', '第 1 章')

    expect(chapterApi.save).toHaveBeenCalledWith('p', 1, {
      content: '改过的正文',
      title: '第 1 章',
      // 稳定 ID 必须一起发：章号会被重排改变，只有后端能校验"这个章号现在还是那一章吗"
      chapter_id: 'c1',
      expected_revision: 'r0',
    })
    // 保存成功后基准换成新的，下一次保存不必重新读取
    expect(store.baseRevision).toBe('r1')
  })

  it('没有基准时不硬塞 expected_revision（兼容旧读取路径）', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.save).mockResolvedValue(detailPayload('r1') as any)

    await store.saveContent('p', 1, '正文')

    const payload = vi.mocked(chapterApi.save).mock.calls[0][2] as any
    expect('expected_revision' in payload).toBe(false)
    // 没有当前章节时也不能瞎塞 chapter_id
    expect('chapter_id' in payload).toBe(false)
  })

  it('409 时标记冲突、保留用户内容、不更新"已保存"基线', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.get).mockResolvedValue(detailPayload('r0', 'AI 的新稿') as any)
    vi.mocked(chapterApi.save).mockRejectedValue(conflictError())
    await store.fetchChapter('p', 1)

    await expect(store.saveContent('p', 1, '我改的旧稿')).rejects.toThrow()

    expect(store.saveConflict).toBe(true)
    expect(store.error).toContain('没有被覆盖')
    // 用户没保存的内容不能被他人的新稿顶掉，也不能被记成"已保存"
    expect(store.content).toBe('AI 的新稿')
    expect(store.savedContent).toBe('AI 的新稿')
  })

  it('重新读取后冲突标记与基准都刷新', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.get).mockResolvedValue(detailPayload('r0') as any)
    vi.mocked(chapterApi.save).mockRejectedValue(conflictError())
    await store.fetchChapter('p', 1)
    await expect(store.saveContent('p', 1, '旧稿')).rejects.toThrow()
    expect(store.saveConflict).toBe(true)

    vi.mocked(chapterApi.get).mockResolvedValue(detailPayload('r1', 'AI 的新稿') as any)
    await store.fetchChapter('p', 1)

    expect(store.saveConflict).toBe(false)
    expect(store.baseRevision).toBe('r1')
    expect(store.content).toBe('AI 的新稿')
  })
})

const chapterB = {
  data: {
    chapter_id: 'c2',
    chapter_number: 2,
    title: '第 2 章',
    status: 'writing',
    word_count: 2,
    content: 'B 的正文',
    revision: 'r2',
  },
}

/**
 * 切章场景（Codex 2026-09 P2）：基准与冲突标记必须**按章节**记账。
 * 用一个全局 baseRevision 时，A 的迟到响应会把 B 的基准改成 A 的，
 * 于是 B 正常保存也被判"版本过期"。
 */
describe('chapter store · 切章时的版本状态隔离', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('A 的迟到响应不会改写当前章节 B 的基准', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.get).mockResolvedValueOnce(detailPayload('r1', 'A 的正文') as any)
    await store.fetchChapter('p', 1)

    let resolveA: (value: any) => void = () => {}
    vi.mocked(chapterApi.save).mockImplementationOnce(
      () => new Promise((resolve) => { resolveA = resolve }),
    )
    const savingA = store.saveContent('p', 1, 'A 的新正文', undefined, { chapterId: 'c1' })

    // 用户切到 B：B 有自己的基准 r2
    vi.mocked(chapterApi.get).mockResolvedValueOnce(chapterB as any)
    await store.fetchChapter('p', 2)
    expect(store.baseRevision).toBe('r2')

    // A 的保存这时才返回，带的是 A 的新基准 r1new
    resolveA(detailPayload('r1new', 'A 的新正文'))
    await savingA

    expect(store.baseRevision).toBe('r2')
    expect(store.currentChapter?.chapter_number).toBe(2)

    // B 的保存必须带 r2（而不是被 A 污染的 r1new）
    vi.mocked(chapterApi.save).mockResolvedValueOnce(chapterB as any)
    await store.saveContent('p', 2, 'B 的正文')
    const calls = vi.mocked(chapterApi.save).mock.calls
    const payload = calls[calls.length - 1][2] as any
    expect(payload.expected_revision).toBe('r2')
  })

  it('A 的保存被 409 拒绝时，不会把当前章节 B 标成冲突', async () => {
    const store = useChapterStore()
    vi.mocked(chapterApi.get).mockResolvedValueOnce(detailPayload('r1', 'A 的正文') as any)
    await store.fetchChapter('p', 1)
    vi.mocked(chapterApi.get).mockResolvedValueOnce(chapterB as any)
    await store.fetchChapter('p', 2)

    vi.mocked(chapterApi.save).mockRejectedValueOnce(conflictError())
    await expect(
      store.saveContent('p', 1, 'A 的旧正文', undefined, { chapterId: 'c1' }),
    ).rejects.toThrow()

    expect(store.saveConflict).toBe(false)          // 当前章 B 不受影响
    expect(store.conflictOf('p', 'c1')).toBe(true)  // 冲突记在 A 名下
    expect(store.content).toBe('B 的正文')
    expect(store.savedContent).toBe('B 的正文')
  })

  it('迟到的读取响应不许覆盖新章（快速切 B、C）', async () => {
    const store = useChapterStore()
    let releaseFirst: (value: any) => void = () => {}
    vi.mocked(chapterApi.get).mockImplementationOnce(
      () => new Promise((resolve) => { releaseFirst = resolve }) as any,
    )
    vi.mocked(chapterApi.get).mockResolvedValueOnce(chapterB as any)

    const first = store.fetchChapter('p', 1)   // 挂起
    const second = store.fetchChapter('p', 2)  // 先返回
    await second
    expect(store.currentChapter?.chapter_number).toBe(2)

    releaseFirst({ data: { ...detailPayload('r1', 'A 的正文').data } })
    await first

    expect(store.currentChapter?.chapter_number).toBe(2)
    expect(store.content).toBe('B 的正文')
  })
})
