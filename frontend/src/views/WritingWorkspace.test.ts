// @vitest-environment jsdom
/**
 * 视图级验收（Codex 2026-09）：**切章不能丢稿、不能串章**。
 *
 * 这一层专门覆盖"单元测试测不到"的接线：
 * - 保存失败时切章 → 路由被拦下，草稿留在编辑器里（不是提示完就消失）；
 * - 用户明确选择"放弃"才允许切走；
 * - 保存请求还没回来时切章 → 导航要等它，不能抢在它前面；
 * - 加载新章期间继续输入 → 保存目标仍是**原来那一章**（不能拼出"新章号 + 旧章 ID"）。
 *
 * 路由守卫必须真跑（onBeforeRouteUpdate/onBeforeRouteLeave），所以这里用真 router + 挂载组件，
 * 只把 API 与 Element Plus 的弹窗/提示换成可控替身。
 */
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createRouter, createMemoryHistory, type Router } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: vi.fn() },
}))

vi.mock('@/api/chapters', () => ({
  chapterApi: {
    list: vi.fn(), get: vi.fn(), save: vi.fn(), create: vi.fn(),
    delete: vi.fn(), reorder: vi.fn(), getRagContext: vi.fn(),
  },
}))
vi.mock('@/api/projects', () => ({
  projectApi: {
    list: vi.fn(), create: vi.fn(), get: vi.fn(), update: vi.fn(),
    updateStatus: vi.fn(), delete: vi.fn(),
  },
}))
vi.mock('@/api/review', () => ({
  reviewApi: { getReview: vi.fn(), reviewChapter: vi.fn() },
}))
vi.mock('@/api/entities', () => ({
  entityApi: {
    list: vi.fn(), get: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn(),
    updateStatus: vi.fn(), lockStatus: vi.fn(), unlockStatus: vi.fn(),
    getGraph: vi.fn(), getStatusSummary: vi.fn(), getStatusHistory: vi.fn(),
    listRelationships: vi.fn(),
  },
}))
vi.mock('@/api/writingAssist', () => ({
  writingAssistApi: { continueWriting: vi.fn() },
}))
vi.mock('@/composables/useAnalytics', () => ({
  useAnalytics: () => ({ track: vi.fn() }),
}))
const startGeneration = vi.hoisted(() => vi.fn())
vi.mock('@/composables/useGeneration', () => ({
  useGeneration: () => ({ getState: () => undefined, startGeneration }),
}))

import { ElMessageBox } from 'element-plus'
import { chapterApi } from '@/api/chapters'
import { projectApi } from '@/api/projects'
import { reviewApi } from '@/api/review'
import { entityApi } from '@/api/entities'
import WritingWorkspace from './WritingWorkspace.vue'

const CHAPTER_A = {
  chapter_id: 'c1', chapter_number: 1, title: '第 1 章', status: 'writing',
  word_count: 4, content: 'A 的正文', revision: 'r-a',
}
const CHAPTER_B = {
  chapter_id: 'c2', chapter_number: 2, title: '第 2 章', status: 'writing',
  word_count: 4, content: 'B 的正文', revision: 'r-b',
}

/** 编辑器替身：v-model 双向可用，测试里直接 setValue 就能驱动 watch */
const EditorStub = {
  name: 'MarkdownEditor',
  props: ['modelValue'],
  emits: ['update:modelValue'],
  template: `<textarea class="editor-stub" :value="modelValue"
    @input="$emit('update:modelValue', $event.target.value)"></textarea>`,
}

function makeRouter(): Router {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/project/:id/write/:chapterNum', name: 'write', component: WritingWorkspace },
      { path: '/project/:id/hub', name: 'hub', component: { template: '<div>hub</div>' } },
    ],
  })
}

async function mountWorkspace(router: Router) {
  await router.push({ name: 'write', params: { id: 'p', chapterNum: '1' } })
  await router.isReady()
  // 必须挂在 <router-view /> 里：直接挂路由组件时 vue-router 拿不到 active route record，
  // onBeforeRouteUpdate / onBeforeRouteLeave 会被静默跳过（守卫根本不生效，测试就成了假绿）。
  const wrapper = mount({ template: '<router-view />' }, {
    global: {
      plugins: [router],
      stubs: {
        MarkdownEditor: EditorStub,
        ChapterList: true,
        SseStreamRenderer: true,
        AgentThinkingIndicator: true,
        ToolCallTrace: true,
        FloatingAIChat: true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

async function type(wrapper: VueWrapper<any>, text: string) {
  await wrapper.find('.editor-stub').setValue(text)
  await nextTick()
}

function editorText(wrapper: VueWrapper<any>): string {
  return (wrapper.find('.editor-stub').element as HTMLTextAreaElement).value
}

const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms)

describe('写作页 · 切章不丢稿不串章', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    setActivePinia(createPinia())
    // reset（不是 clear）：上一个用例可能留下未消费的 *Once 实现或挂起的 Promise，
    // 会污染下一个用例的 API 替身。reset 之后再设本用例的默认实现。
    vi.resetAllMocks()
    vi.mocked(chapterApi.list).mockResolvedValue({ data: [CHAPTER_A, CHAPTER_B] } as any)
    vi.mocked(chapterApi.get).mockImplementation((async (_p: string, n: number) => ({
      data: n === 1 ? CHAPTER_A : CHAPTER_B,
    })) as any)
    vi.mocked(chapterApi.save).mockImplementation((async (_p: string, n: number) => ({
      data: n === 1 ? { ...CHAPTER_A, revision: 'r-a2' } : { ...CHAPTER_B, revision: 'r-b2' },
    })) as any)
    vi.mocked(projectApi.get).mockResolvedValue({ data: { project_id: 'p', title: '测试' } } as any)
    vi.mocked(reviewApi.getReview).mockResolvedValue({ data: null } as any)
    vi.mocked(entityApi.list).mockResolvedValue({ data: [] } as any)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('生成后重新读稿期间输入的内容不能被新响应覆盖', async () => {
    const wrapper = await mountWorkspace(makeRouter())
    const vm = wrapper.findComponent(WritingWorkspace).vm as any
    await vm.$.setupState.handleGenerate()
    const opts = startGeneration.mock.calls[0][3]
    expect(opts.body.chapter_id).toBe('c1')
    let release!: (value: any) => void
    vi.mocked(chapterApi.get).mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    const pending = opts.onDone({ chapter_id: 'c1' }, '生成稿')
    await flushPromises()
    await type(wrapper, '作者新输入')
    release({data:{...CHAPTER_A, revision:'r-next', content:'生成稿'}})
    await pending
    await nextTick()
    expect(editorText(wrapper)).toBe('作者新输入')
  })

  it('保存进行中改回原文：串行保存恢复后的正文', async () => {
    const wrapper = await mountWorkspace(makeRouter())
    let release!: (value: any) => void
    vi.mocked(chapterApi.save).mockImplementationOnce(() => new Promise(resolve => { release = resolve }) as any)
    await type(wrapper, '正在保存的新正文')
    await wait(3000)
    await type(wrapper, CHAPTER_A.content)
    release({ data: { ...CHAPTER_A, revision: 'r-next' } })
    await flushPromises()
    await wait(3000)
    expect(vi.mocked(chapterApi.save)).toHaveBeenCalledTimes(2)
    expect(vi.mocked(chapterApi.save).mock.calls[1][2]).toMatchObject({
      content: CHAPTER_A.content, expected_revision: 'r-next', chapter_id: 'c1',
    })
  })

  it('保存失败时切章：拦下导航、草稿仍在编辑器里', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    await type(wrapper, 'A 的新正文（只想留在 A 上）')
    vi.mocked(chapterApi.save).mockRejectedValueOnce(
      Object.assign(new Error('版本过期'), { status: 409 }),
    )
    await wait(3000) // 自动保存触发 → 失败，草稿被队列保留

    // 用户点"留在本页（保留草稿）"
    vi.mocked(ElMessageBox.confirm).mockResolvedValueOnce('confirm' as any)
    await router.push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()

    expect(router.currentRoute.value.params.chapterNum).toBe('1')
    expect(editorText(wrapper)).toBe('A 的新正文（只想留在 A 上）')
    expect(vi.mocked(ElMessageBox.confirm)).toHaveBeenCalledTimes(1)
  })

  it('用户明确放弃时才允许切走（草稿丢弃是显式选择）', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    await type(wrapper, 'A 的草稿')
    vi.mocked(chapterApi.save).mockRejectedValueOnce(new Error('网络断了'))
    await wait(3000)

    // 用户点"放弃改动并离开"（取消按钮）
    vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel' as any)
    await router.push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()

    expect(router.currentRoute.value.params.chapterNum).toBe('2')
    expect(editorText(wrapper)).toBe('B 的正文')
  })

  it('保存请求还没回来时切章：导航要等它，不能抢在前面', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    let releaseSave: () => void = () => {}
    vi.mocked(chapterApi.save).mockImplementationOnce(
      () => new Promise((resolve) => {
        releaseSave = () => resolve({ data: { ...CHAPTER_A, revision: 'r-a3' } } as any)
      }) as any,
    )
    await type(wrapper, 'A 的第二段')
    await wait(3000) // 定时器已发起保存，请求挂起

    let navigated = false
    const navigation = router
      .push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
      .then(() => { navigated = true })
    await flushPromises()
    expect(navigated).toBe(false) // 还在等这一次写入的结果

    releaseSave()
    await navigation
    await flushPromises()

    expect(navigated).toBe(true)
    expect(router.currentRoute.value.params.chapterNum).toBe('2')
  })

  it('加载新章期间继续输入：保存目标仍是原来那一章（不拼"新章号 + 旧章 ID"）', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    // 让第 2 章的读取挂起：此时 currentChapter 还是 A，而章号即将变成 2
    let releaseGet: () => void = () => {}
    vi.mocked(chapterApi.get).mockImplementationOnce(
      () => new Promise((resolve) => {
        releaseGet = () => resolve({ data: CHAPTER_B } as any)
      }) as any,
    )
    const navigation = router.push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()

    // 加载还没完成，用户继续在新编辑器里打字（编辑器内容此刻仍是 A 的）
    await type(wrapper, 'A 的第三段（加载期间打的）')
    await wait(3000)

    const saveCalls = vi.mocked(chapterApi.save).mock.calls
    expect(saveCalls).toHaveLength(1)
    const [savedProject, savedNumber, savedBody] = saveCalls[0] as any[]
    expect(savedProject).toBe('p')
    expect(savedNumber).toBe(1)                 // 还是第 1 章
    expect(savedBody.chapter_id).toBe('c1')     // ID 与章号来自同一个章节快照
    expect(savedBody.content).toBe('A 的第三段（加载期间打的）')

    releaseGet()
    await navigation
    await flushPromises()
    expect(router.currentRoute.value.params.chapterNum).toBe('2')
  })

  it('保存成功时会把新基准带上，切章不再多问', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    await type(wrapper, 'A 的正文改了')
    await wait(3000)
    await flushPromises()

    const [projectId, chapterNumber, body] = vi.mocked(chapterApi.save).mock.calls[0] as any[]
    expect(projectId).toBe('p')
    expect(chapterNumber).toBe(1)
    expect(body.chapter_id).toBe('c1')
    expect(body.expected_revision).toBe('r-a')

    await router.push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()
    expect(vi.mocked(ElMessageBox.confirm)).not.toHaveBeenCalled()
    expect(router.currentRoute.value.params.chapterNum).toBe('2')
  })

  // ── 第三批（Codex 2026-09 完整链路审查）──

  it('关闭冲突弹窗（X / Esc）不等于放弃：留在本页、草稿还在', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    await type(wrapper, 'A 的草稿，还没保存成功')
    vi.mocked(chapterApi.save).mockRejectedValueOnce(new Error('网络断了'))
    await wait(3000)

    // ElMessageBox 在 X / Esc 时以 'close' reject —— 不是用户点"放弃"
    vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('close' as any)
    await router.push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()

    expect(router.currentRoute.value.params.chapterNum).toBe('1')
    expect(editorText(wrapper)).toBe('A 的草稿，还没保存成功')
  })

  it('改回原文时取消排队中的旧内容（不能界面 X 磁盘 Y）', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    await type(wrapper, 'A 的正文被改了')
    await wait(1000)                 // 还没到防抖时间
    await type(wrapper, 'A 的正文')  // 又改回已保存的原文
    await wait(5000)
    await flushPromises()

    expect(vi.mocked(chapterApi.save)).not.toHaveBeenCalled()
    expect(editorText(wrapper)).toBe('A 的正文')
  })

  it('快速切章时迟到的加载响应不覆盖当前章', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    // 第 2 章的读取挂起，第 3 章立刻返回
    let releaseSecond: () => void = () => {}
    vi.mocked(chapterApi.get).mockImplementation(((projectId: string, n: number) => {
      if (n === 1) return Promise.resolve({ data: CHAPTER_A })
      if (n === 2) {
        return new Promise((resolve) => {
          releaseSecond = () => resolve({ data: CHAPTER_B })
        })
      }
      return Promise.resolve({
        data: { chapter_id: 'c3', chapter_number: 3, title: '第 3 章', status: 'writing',
                word_count: 4, content: 'C 的正文', revision: 'r-c' },
      })
    }) as any)

    void router.push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()
    await router.push({ name: 'write', params: { id: 'p', chapterNum: '3' } })
    await flushPromises()
    expect(editorText(wrapper)).toBe('C 的正文')

    // 第 2 章这时才返回：不能把编辑器顶回 B
    releaseSecond()
    await flushPromises()
    expect(editorText(wrapper)).toBe('C 的正文')
    expect(router.currentRoute.value.params.chapterNum).toBe('3')
  })

  it('切章时清空撤销栈，避免把上一章的内容撤进这一章', async () => {
    const router = makeRouter()
    const wrapper = await mountWorkspace(router)

    await type(wrapper, 'A 的第一段')
    await type(wrapper, 'A 的第二段')
    await wait(1500)                 // 让撤销栈记录
    await router.push({ name: 'write', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()
    expect(editorText(wrapper)).toBe('B 的正文')

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', ctrlKey: true }))
    await nextTick()

    expect(editorText(wrapper)).toBe('B 的正文')
  })
})
