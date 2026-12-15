// @vitest-environment jsdom
/**
 * 章纲视图的关键接线（Codex 2026-09 P1）。
 *
 * 章纲有**独立**的版本指纹 `outline_revision`（正文指纹管不到章纲），
 * 这里验收三件事：
 * 1. 排队时把指纹钉死：任务里带的是**入队那一刻**的指纹，不是执行时的当前值。
 *    执行时再读 → AI 刚生成的新章纲会把指纹刷新，排队中的旧草稿于是带着新指纹提交，
 *    保护被绕过、生成稿被静默覆盖。
 * 2. 生成结果**不回写**：服务端已经写过一遍，前端再 PUT 一次是多一个版本 + 覆盖窗口。
 * 3. 生成期间用户也在改：保留用户的字、不刷新指纹。
 *
 * 路由守卫必须真跑，所以用真 router + 挂在 <router-view /> 里（直接挂组件时守卫会被静默跳过）。
 */
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createRouter, createMemoryHistory, type Router } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const hoisted = vi.hoisted(() => ({ generation: null as any }))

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

vi.mock('@/composables/useAnalytics', () => ({
  useAnalytics: () => ({ track: vi.fn() }),
}))

// 生成由测试手动"完成"：startGeneration 的替身只把回调记下来
vi.mock('@/composables/useGeneration', () => ({
  useGeneration: () => ({
    getState: () => undefined,
    startGeneration: vi.fn(async (_p: string, _n: number, _l: string, opts: any) => {
      hoisted.generation = opts
    }),
  }),
}))

import { chapterApi } from '@/api/chapters'
import { ElMessageBox } from 'element-plus'
import ChapterOutlineView from './ChapterOutlineView.vue'

const CHAPTER_1 = {
  chapter_id: 'c1', chapter_number: 1, title: '第 1 章', status: 'writing',
  chapter_outline: '原来的章纲', outline_revision: 'r1', revision: 'rev1',
}
const CHAPTER_1_B = {   // 另一个项目的第 1 章：章号相同、章节 ID 不同
  chapter_id: 'c9', chapter_number: 1, title: '第 1 章', status: 'writing',
  chapter_outline: 'B 项目的章纲', outline_revision: 'rB', revision: 'revB',
}
const CHAPTER_2 = {
  chapter_id: 'c2', chapter_number: 2, title: '第 2 章', status: 'writing',
  chapter_outline: '第 2 章原来的章纲', outline_revision: 'r2', revision: 'rev2',
}

// 章纲编辑器是 `<el-input type="textarea">`：换成真 textarea，测试里 setValue 就能驱动 watch
const ElInputStub = {
  props: ['modelValue'],
  emits: ['update:modelValue'],
  template: `<textarea class="outline-editor" :value="modelValue"
    @input="$emit('update:modelValue', $event.target.value)"></textarea>`,
}
const ElButtonStub = {
  emits: ['click'],
  template: `<button @click="$emit('click')"><slot /></button>`,
}
const SlotStub = { template: '<div><slot /></div>' }

/** 只提供视图用到的 Element Plus 组件（未注册的标签会变成自定义元素，里面的输入框就找不到了） */
const elementStubs = {
  ElButton: ElButtonStub,
  ElInput: ElInputStub,
  ElTag: SlotStub,
  ElTabs: SlotStub,
  ElTabPane: SlotStub,
}

function makeRouter(): Router {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/project/:id/chapter-outline/:chapterNum', name: 'outline', component: ChapterOutlineView },
      { path: '/project/:id/hub', name: 'hub', component: { template: '<div>hub</div>' } },
    ],
  })
}

async function mountOutline(router: Router) {
  await router.push({ name: 'outline', params: { id: 'p', chapterNum: '1' } })
  await router.isReady()
  const wrapper = mount({ template: '<router-view />' }, {
    global: {
      plugins: [router],
      components: elementStubs,
      stubs: {
        ChapterList: true,
        MarkdownRenderer: true,
        AgentThinkingIndicator: true,
        FloatingAIChat: true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

async function typeOutline(wrapper: VueWrapper<any>, text: string) {
  await wrapper.find('textarea').setValue(text)
  await nextTick()
}

function buttonOf(wrapper: VueWrapper<any>, text: string) {
  return wrapper.findAll('button').find(b => b.text().includes(text))!
}

function editorValue(wrapper: VueWrapper<any>): string {
  return (wrapper.find('textarea').element as HTMLTextAreaElement).value
}

const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms)

function lastSaveBody() {
  const calls = vi.mocked(chapterApi.save).mock.calls
  return calls.length ? (calls[calls.length - 1][2] as any) : null
}

describe('章纲视图 · 指纹与生成结果', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    setActivePinia(createPinia())
    vi.resetAllMocks()
    hoisted.generation = null
    vi.mocked(chapterApi.list).mockResolvedValue({ data: [CHAPTER_1] } as any)
    vi.mocked(chapterApi.get).mockResolvedValue({ data: { ...CHAPTER_1 } } as any)
    vi.mocked(chapterApi.save).mockResolvedValue(
      { data: { ...CHAPTER_1, outline_revision: 'r2' } } as any,
    )
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('改回已保存章纲后撤销待发送任务', async () => {
    const wrapper = await mountOutline(makeRouter())
    await typeOutline(wrapper, '临时修改')
    await typeOutline(wrapper, CHAPTER_1.chapter_outline)
    await wait(3000)
    expect(chapterApi.save).not.toHaveBeenCalled()
  })

  it('占位章创建后重新读取身份与基准再保存', async () => {
    vi.mocked(chapterApi.list).mockResolvedValue({ data: [] } as any)
    vi.mocked(chapterApi.get).mockRejectedValueOnce(Object.assign(new Error('章节不存在'), { status: 404 }))
    vi.mocked(chapterApi.create).mockResolvedValue({ data: { ...CHAPTER_1 } } as any)
    const wrapper = await mountOutline(makeRouter())
    await typeOutline(wrapper, '新章纲')
    await wait(3000)
    expect(chapterApi.create).toHaveBeenCalledOnce()
    expect(lastSaveBody()?.chapter_id).toBe('c1')
    expect(lastSaveBody()?.expected_outline_revision).toBe('r1')
  })

  it('读取失败不当作章节不存在，编辑器在读到有效目标前禁用', async () => {
    vi.mocked(chapterApi.list).mockResolvedValue({ data: [] } as any)
    vi.mocked(chapterApi.get).mockRejectedValueOnce(Object.assign(new Error('服务不可用'), { status: 503 }))
    const wrapper = await mountOutline(makeRouter())
    expect(chapterApi.create).not.toHaveBeenCalled()
    expect(wrapper.find('textarea').attributes('disabled')).toBeDefined()
  })

  it('生成回执中的基准与生成稿一起采用，不重新读取外部版本当自己的基准', async () => {
    const wrapper = await mountOutline(makeRouter())
    await buttonOf(wrapper, '生成章纲').trigger('click')
    await flushPromises()
    vi.mocked(chapterApi.get).mockResolvedValue({ data: {
      ...CHAPTER_1, chapter_outline: '外部后写的章纲', outline_revision: 'rExternal',
    } } as any)
    await hoisted.generation.onDone({ outline: '生成稿', outline_revision: 'rGen', chapter_id: 'c1' })
    await flushPromises()
    await typeOutline(wrapper, '生成稿 + 编辑')
    await wait(3000)
    expect(lastSaveBody()?.expected_outline_revision).toBe('rGen')
    expect(chapterApi.get).toHaveBeenCalledTimes(1)
  })

  it('切章等待加载时禁止把旧内容排成新目标的保存任务', async () => {
    const router = makeRouter()
    const wrapper = await mountOutline(router)
    let resolve: (value: any) => void = () => {}
    vi.mocked(chapterApi.get).mockImplementationOnce(() => new Promise(r => { resolve = r }) as any)
    await router.push({ name: 'outline', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()
    expect(wrapper.find('textarea').attributes('disabled')).toBeDefined()
    resolve({ data: { ...CHAPTER_2 } })
    await flushPromises()
    await typeOutline(wrapper, '第二章改动')
    await wait(3000)
    expect(vi.mocked(chapterApi.save).mock.lastCall?.slice(0, 2)).toEqual(['p', 2])
    expect(lastSaveBody()?.chapter_id).toBe(CHAPTER_2.chapter_id)
  })

  it('生成期间用户也在改：保留用户的字，且**不**把基线刷成生成稿的指纹', async () => {
    const router = makeRouter()
    const wrapper = await mountOutline(router)

    // 用户改了章纲 → 排队
    await typeOutline(wrapper, '用户改的章纲')

    // AI 生成完成：服务端已写入新章纲（指纹变成 r2）
    vi.mocked(chapterApi.get).mockResolvedValue({
      data: { ...CHAPTER_1, chapter_outline: 'AI 写的章纲', outline_revision: 'r2' },
    } as any)
    await buttonOf(wrapper, '生成章纲').trigger('click')
    await flushPromises()
    expect(hoisted.generation).toBeTruthy()
    hoisted.generation.onDone({ outline: 'AI 写的章纲' })
    await flushPromises()

    // 编辑器里还是用户的字（不能被生成稿无声顶掉）
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('用户改的章纲')

    // 排队中的草稿到点执行：必须带 r1（用户这笔改动的基准）。
    // 若这里变成 r2（生成稿的指纹），服务端会**接受**这次写入 →
    // 用户基于旧章纲的草稿就把 AI 刚生成的章纲盖掉了。
    await wait(3000)

    const body = lastSaveBody()
    expect(body).toBeTruthy()
    expect(body.chapter_outline).toBe('用户改的章纲')
    expect(body.expected_outline_revision).toBe('r1')
    expect(body.chapter_id).toBe('c1')
  })

  it('生成结果不回写：没有用户改动时，生成完成后不再 PUT 一遍', async () => {
    const router = makeRouter()
    const wrapper = await mountOutline(router)

    await buttonOf(wrapper, '生成章纲').trigger('click')
    await flushPromises()
    hoisted.generation.onDone({ outline: 'AI 写的章纲' })
    await flushPromises()
    await wait(3000)

    expect(vi.mocked(chapterApi.save)).not.toHaveBeenCalled()
    // 编辑器里是生成稿
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toContain('AI 写的章纲')
  })

  it('生成完成后再编辑：指纹用服务端刚写下的那一版（不会拿旧指纹白挨 409）', async () => {
    const router = makeRouter()
    const wrapper = await mountOutline(router)

    await buttonOf(wrapper, '生成章纲').trigger('click')
    await flushPromises()
    vi.mocked(chapterApi.get).mockResolvedValue({
      data: { ...CHAPTER_1, chapter_outline: 'AI 写的章纲', outline_revision: 'r9' },
    } as any)
    hoisted.generation.onDone({ outline: 'AI 写的章纲' })
    await flushPromises()

    await typeOutline(wrapper, 'AI 写的章纲 + 用户的补充')
    await wait(3000)

    expect(lastSaveBody()?.expected_outline_revision).toBe('r9')
  })

  it('保存响应里的新指纹会同步成基线：下一笔保存不再白挨 409', async () => {
    const router = makeRouter()
    const wrapper = await mountOutline(router)

    await typeOutline(wrapper, '第一笔修改')
    await wait(3000)          // 第一笔保存 → 响应里带 r2
    expect(lastSaveBody()?.expected_outline_revision).toBe('r1')

    await typeOutline(wrapper, '第二笔修改')
    await wait(3000)

    expect(lastSaveBody()?.expected_outline_revision).toBe('r2')
    expect(vi.mocked(chapterApi.get)).toHaveBeenCalledTimes(1)   // 只读了初始那一次
  })

  it('手动保存也走队列：不会绕开正在执行的写入', async () => {
    const router = makeRouter()
    const wrapper = await mountOutline(router)

    let releaseSave: () => void = () => {}
    vi.mocked(chapterApi.save).mockImplementationOnce(
      () => new Promise((resolve) => {
        releaseSave = () => resolve({ data: { ...CHAPTER_1, outline_revision: 'r2' } } as any)
      }) as any,
    )
    await typeOutline(wrapper, '自动保存的这一笔')
    await wait(2000)          // 定时器已发起，请求挂起

    await buttonOf(wrapper, '保存').trigger('click')
    await nextTick()
    // 手动保存被排在正在执行的那一笔后面 → 此刻还没有第二次请求
    expect(vi.mocked(chapterApi.save)).toHaveBeenCalledTimes(1)

    releaseSave()
    await flushPromises()
    await nextTick()

    const bodies = vi.mocked(chapterApi.save).mock.calls.map(c => c[2] as any)
    expect(bodies).toHaveLength(2)
    expect(bodies[0].chapter_outline).toBe('自动保存的这一笔')
    expect(bodies[1].chapter_outline).toBe('自动保存的这一笔')
  })

  it('生成期间切到另一个项目的同一章号：A 的结果不能落进 B', async () => {
    // 事故形态（Codex 2026-09 P1）：回调只比较章号，于是 A 项目第 1 章的生成结果
    // 会被设成 B 项目第 1 章的编辑器内容与"已保存"基线，用户一编辑就把 A 的章纲存进 B。
    const router = makeRouter()
    const wrapper = await mountOutline(router)

    await buttonOf(wrapper, '生成章纲').trigger('click')
    await flushPromises()
    expect(hoisted.generation).toBeTruthy()

    // 用户切到另一个项目的同一章号（读回来的是 B 自己的章纲）
    vi.mocked(chapterApi.get).mockResolvedValue({ data: { ...CHAPTER_1_B } } as any)
    await router.push({ name: 'outline', params: { id: 'q', chapterNum: '1' } })
    await flushPromises()
    expect(editorValue(wrapper)).toContain('B 项目的章纲')

    // A 的生成回调迟到
    hoisted.generation.onDone({ outline: 'A 项目生成的章纲' })
    await flushPromises()
    expect(editorValue(wrapper)).toContain('B 项目的章纲')

    // 关键：也不能把 A 的结果当成 B 的"已保存"，否则用户一编辑就带着 B 的指纹存进 B
    await typeOutline(wrapper, 'B 项目的章纲 + 用户补充')
    await wait(3000)

    const body = lastSaveBody()
    expect(body?.chapter_outline).toBe('B 项目的章纲 + 用户补充')
    expect(body?.expected_outline_revision).toBe('rB')
    expect(body?.chapter_id).toBe('c9')
  })

  it('迟到的加载响应不许覆盖当前显示（切章期间的乱序保护）', async () => {
    const router = makeRouter()
    // 第 1 章的读取挂起（模拟慢响应）
    let releaseFirst: (value: any) => void = () => {}
    vi.mocked(chapterApi.get).mockImplementationOnce(
      () => new Promise((resolve) => { releaseFirst = resolve }) as any,
    )
    const wrapper = await mountOutline(router)

    // 用户切到第 2 章：它先返回并显示
    vi.mocked(chapterApi.get).mockResolvedValue({ data: { ...CHAPTER_2 } } as any)
    await router.push({ name: 'outline', params: { id: 'p', chapterNum: '2' } })
    await flushPromises()
    expect(editorValue(wrapper)).toContain('第 2 章原来的章纲')

    // 第 1 章那份迟到的响应现在才回来 → 必须被丢弃
    releaseFirst({ data: { ...CHAPTER_1 } })
    await flushPromises()

    expect(editorValue(wrapper)).toContain('第 2 章原来的章纲')
  })

  it('保存进行中改回原文也必须落盘，不能只取消待发任务', async () => {
    const wrapper = await mountOutline(makeRouter())
    let release!: (value: any) => void
    vi.mocked(chapterApi.save).mockImplementationOnce(() => new Promise(resolve => { release = resolve }) as any)
    await typeOutline(wrapper, '请求中的新章纲')
    await wait(3000)
    await typeOutline(wrapper, CHAPTER_1.chapter_outline)
    release({ data: { chapter_id: 'c1', outline_revision: 'r-next' } })
    await flushPromises()
    await wait(3000)
    expect(vi.mocked(chapterApi.save)).toHaveBeenCalledTimes(2)
    expect(lastSaveBody()).toMatchObject({ chapter_outline: CHAPTER_1.chapter_outline, expected_outline_revision: 'r-next' })
  })

  it('409 时草稿留在队列里（守卫据此拦下切章）', async () => {
    const router = makeRouter()
    const wrapper = await mountOutline(router)

    await typeOutline(wrapper, '会被拒绝的章纲')
    vi.mocked(chapterApi.save).mockRejectedValueOnce(
      Object.assign(new Error('版本过期'), { status: 409 }),
    )
    await wait(3000)

    vi.mocked(ElMessageBox.confirm).mockResolvedValueOnce('confirm' as any)
    const before = router.currentRoute.value.fullPath
    await router.push({ name: 'hub', params: { id: 'p' } })
    await flushPromises()

    expect(router.currentRoute.value.fullPath).toBe(before)   // 没被放行
  })
})
