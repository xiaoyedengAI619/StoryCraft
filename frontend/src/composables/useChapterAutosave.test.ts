import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { useChapterAutosave, type AutosaveJob } from './useChapterAutosave'

/**
 * 延迟自动保存的**目标绑定 + 串行 + 失败保留**（Codex 2026-09 两轮 P1）。
 *
 * 事故形态：
 * 1. 编辑 A 后立刻切到 B，B 还没加载完时定时器触发 → 把 A 的正文提交给了 B；
 * 2. `flush()` 先清空任务再吞掉错误 → 保存失败后切章，未保存正文直接消失；
 * 3. `flush()` 不等正在执行的请求 → 切章后才收到失败，或旧章的成功回调改新章基线。
 */
describe('useChapterAutosave · 目标绑定与失败处理', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  function collector() {
    const saved: AutosaveJob<{ title: string }>[] = []
    return {
      saved,
      save: async (job: AutosaveJob<{ title: string }>) => { saved.push(job) },
    }
  }

  function jobOf(content: string, chapterId = 'A', chapterNumber = 1): AutosaveJob<{ title: string }> {
    return {
      target: { projectId: 'p', chapterId, chapterNumber },
      content,
      meta: { title: `第 ${chapterNumber} 章` },
    }
  }

  it('取消当前目标时保留其他章节的待发送草稿', async () => {
    const { saved, save } = collector()
    const q = useChapterAutosave({ save })
    const a = jobOf('A 草稿')
    const b = jobOf('B 草稿', 'B', 2)
    q.schedule(a)
    q.schedule(b)
    q.cancel(b.target)
    await q.flush()
    expect(saved.map(j => j.content)).toEqual(['A 草稿'])
  })

  it('重试失败时使用已经排队的新草稿，不能最后再写回旧稿', async () => {
    let reject: (e: Error) => void = () => {}
    const saved: string[] = []
    let firstAttempt = true
    const q = useChapterAutosave({ save: async (job) => {
      if (firstAttempt) {
        firstAttempt = false
        await new Promise<void>((_, r) => { reject = r })
      }
      saved.push(job.content)
    } })
    q.schedule(jobOf('旧稿'))
    const first = q.flush()
    q.schedule(jobOf('新稿'))
    reject(new Error('断网'))
    await first
    expect(q.retryFailed()).toBe(true)
    await q.flush()
    expect(saved).toEqual(['新稿'])
  })

  it('相同章节 ID 在不同项目中仍是两个保存目标', async () => {
    const { saved, save } = collector()
    const q = useChapterAutosave({ save })
    const a = jobOf('项目 P')
    const b = jobOf('项目 Q')
    b.target.projectId = 'q'
    q.schedule(a)
    q.schedule(b)
    await q.flush()
    expect(saved.map(j => j.content)).toEqual(['项目 P', '项目 Q'])
  })

  it('排队后修改调用方的目标对象不会改变保存目的地', async () => {
    const { saved, save } = collector()
    const q = useChapterAutosave({ save })
    const job = jobOf('A 草稿')
    q.schedule(job)
    job.target.chapterId = 'B'
    job.target.chapterNumber = 2
    await q.flush()
    expect(saved[0].target.chapterId).toBe('A')
    expect(saved[0].target.chapterNumber).toBe(1)
  })

  it('到点才写，写的是排队时快照的目标与正文', async () => {
    const { saved, save } = collector()
    const autosave = useChapterAutosave({ delay: 3000, save })
    // 用"可变的外部状态"模拟切章：排进队列后再改它，写入内容不应改变
    let currentChapterNumber = 1
    autosave.schedule(jobOf('A 的正文', 'A', currentChapterNumber))
    currentChapterNumber = 2

    expect(saved).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(3000)
    await Promise.resolve()

    expect(saved).toHaveLength(1)
    expect(saved[0].target).toEqual({ projectId: 'p', chapterId: 'A', chapterNumber: 1 })
    expect(saved[0].content).toBe('A 的正文')
  })

  it('连续输入只写最后一次', async () => {
    const { saved, save } = collector()
    const autosave = useChapterAutosave({ delay: 3000, save })

    autosave.schedule(jobOf('第一笔'))
    await vi.advanceTimersByTimeAsync(1000)
    autosave.schedule(jobOf('第二笔'))
    await vi.advanceTimersByTimeAsync(1000)
    autosave.schedule(jobOf('第三笔'))
    expect(saved).toHaveLength(0)

    await vi.advanceTimersByTimeAsync(3000)
    await Promise.resolve()

    expect(saved).toHaveLength(1)
    expect(saved[0].content).toBe('第三笔')
  })

  it('flush 立刻写入待保存任务，并返回成功', async () => {
    const { saved, save } = collector()
    const autosave = useChapterAutosave({ delay: 3000, save })
    autosave.schedule(jobOf('A 的最后一句'))

    const result = await autosave.flush()

    expect(result.ok).toBe(true)
    expect(saved).toHaveLength(1)
    expect(saved[0].target.chapterId).toBe('A')
    await vi.advanceTimersByTimeAsync(5000)
    expect(saved).toHaveLength(1)
  })

  it('没有待保存任务时 flush 是空操作', async () => {
    const { saved, save } = collector()
    const autosave = useChapterAutosave({ delay: 3000, save })
    expect((await autosave.flush()).ok).toBe(true)
    expect((await autosave.flush()).ok).toBe(true)
    expect(saved).toHaveLength(0)
  })

  it('cancel 丢弃待保存任务（手动保存已写过同样内容）', async () => {
    const { saved, save } = collector()
    const autosave = useChapterAutosave({ delay: 3000, save })
    autosave.schedule(jobOf('A 的正文'))

    autosave.cancel()
    await vi.advanceTimersByTimeAsync(5000)

    expect(saved).toHaveLength(0)
  })

  // ── 第二轮：失败保留 ──

  it('保存失败时 flush 返回失败并**保留草稿**（不能提示完就消失）', async () => {
    const onError = vi.fn()
    const autosave = useChapterAutosave({
      delay: 3000,
      save: async () => { throw new Error('网络断了') },
      onError,
    })
    autosave.schedule(jobOf('A 的正文'))

    const first = await autosave.flush()

    expect(first.ok).toBe(false)
    expect(first.ok === false && first.job.content).toBe('A 的正文')
    expect(onError).toHaveBeenCalledTimes(1)
    const kept = autosave.failed()
    expect(kept?.job.content).toBe('A 的正文')
    expect(autosave.hasUnsaved()).toBe(true)
  })

  it('失败草稿可以重试，重试成功后清空', async () => {
    const saved: AutosaveJob<{ title: string }>[] = []
    let fail = true
    const autosave = useChapterAutosave<{ title: string }>({
      delay: 3000,
      save: async (job) => {
        if (fail) throw new Error('暂时不可用')
        saved.push(job)
      },
    })
    autosave.schedule(jobOf('A 的正文'))
    await autosave.flush()
    expect(autosave.hasUnsaved()).toBe(true)

    fail = false
    expect(autosave.retryFailed()).toBe(true)
    await vi.advanceTimersByTimeAsync(3000)
    await Promise.resolve()

    expect(saved).toHaveLength(1)
    expect(autosave.failed()).toBeNull()
    expect(autosave.hasUnsaved()).toBe(false)
  })

  it('discardFailed 明确放弃草稿（用户选择"放弃改动并离开"）', async () => {
    const autosave = useChapterAutosave({
      delay: 3000,
      save: async () => { throw new Error('网络断了') },
    })
    autosave.schedule(jobOf('A 的正文'))
    await autosave.flush()

    autosave.discardFailed()

    expect(autosave.failed()).toBeNull()
    expect(autosave.hasUnsaved()).toBe(false)
  })

  // ── 第二轮：进行中的请求必须被等待 ──

  it('flush 会等待正在执行的写入（切章不能抢在它前面）', async () => {
    let release: () => void = () => {}
    const save = vi.fn(() => new Promise<void>((resolve) => { release = resolve }))
    const autosave = useChapterAutosave({ delay: 3000, save })

    autosave.schedule(jobOf('A 的正文'))
    await vi.advanceTimersByTimeAsync(3000)   // 定时器发起保存，请求挂起

    let settled = false
    const second = autosave.flush().then((r) => { settled = true; return r })
    await Promise.resolve()
    expect(settled).toBe(false)               // 还在等前一次写入

    release()
    const result = await second
    expect(settled).toBe(true)
    expect(result.ok).toBe(true)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('进行中的写入失败时，后一次 flush 能拿到这个失败（不会以成功收场）', async () => {
    let reject: (e: any) => void = () => {}
    const save = vi.fn(() => new Promise<void>((_resolve, rej) => { reject = rej }))
    const autosave = useChapterAutosave({ delay: 3000, save })

    autosave.schedule(jobOf('A 的正文'))
    await vi.advanceTimersByTimeAsync(3000)

    const second = autosave.flush()
    reject(new Error('请求超时'))

    const result = await second
    expect(result.ok).toBe(false)
    expect(result.ok === false && result.error.message).toBe('请求超时')
    expect(autosave.hasUnsaved()).toBe(true)
  })

  it('等待期间新排队的任务会在前一次结束后写入（同章串行）', async () => {
    const saved: AutosaveJob<{ title: string }>[] = []
    let release: () => void = () => {}
    const save = vi.fn(async (job: AutosaveJob<{ title: string }>) => {
      if (saved.length === 0) {
        await new Promise<void>((resolve) => { release = resolve })
      }
      saved.push(job)
    })
    const autosave = useChapterAutosave({ delay: 3000, save })

    autosave.schedule(jobOf('第一笔'))
    await vi.advanceTimersByTimeAsync(3000)   // 第一次写入挂起
    autosave.schedule(jobOf('第二笔'))

    const flushed = autosave.flush()
    release()
    const result = await flushed

    expect(result.ok).toBe(true)
    expect(saved.map(j => j.content)).toEqual(['第一笔', '第二笔'])
  })

  // ── 第三轮：跨章切换不能丢稿 ──

  it('A 在写、A 又排了一笔、然后切到 B：三笔都要落盘，不能丢 A 的待发送任务', async () => {
    // 事故形态（Codex 2026-09 P1）：待发送任务只有"一个槽位"，`flush()` 第一步要 await
    // 正在执行的写入，醒来时槽位已被 B 的任务覆盖 → A1 静默消失，而 hasUnsaved() 还说"没有未保存内容"，
    // 路由守卫于是放行切章，用户以为存上了。
    const saved: AutosaveJob<{ title: string }>[] = []
    let release: () => void = () => {}
    const save = vi.fn(async (job: AutosaveJob<{ title: string }>) => {
      if (saved.length === 0) {
        await new Promise<void>((resolve) => { release = resolve })
      }
      saved.push(job)
    })
    const autosave = useChapterAutosave<{ title: string }>({ delay: 3000, save })

    autosave.schedule(jobOf('A0', 'A', 1))
    await vi.advanceTimersByTimeAsync(3000)    // A0 写入挂起
    autosave.schedule(jobOf('A1', 'A', 1))     // A 的后续输入（待发送）
    autosave.schedule(jobOf('B1', 'B', 2))     // 切到 B（B1 与 A1 属于不同章）

    const flushed = autosave.flush()
    release()
    const result = await flushed

    expect(result.ok).toBe(true)
    expect(saved.map(j => j.content).sort()).toEqual(['A0', 'A1', 'B1'])
    expect(result.ok && autosave.hasUnsaved()).toBe(false)
  })

  it('不同章各自保留待发送任务，同章仍合并成最后一笔', async () => {
    const saved: AutosaveJob<{ title: string }>[] = []
    const save = vi.fn(async (job: AutosaveJob<{ title: string }>) => { saved.push(job) })
    const autosave = useChapterAutosave<{ title: string }>({ delay: 3000, save })

    autosave.schedule(jobOf('A 的第一笔', 'A', 1))
    autosave.schedule(jobOf('A 的第二笔', 'A', 1))   // 同章合并
    autosave.schedule(jobOf('B 的正文', 'B', 2))     // 不同章各自保留

    await vi.advanceTimersByTimeAsync(3000)
    await Promise.resolve()

    expect(saved.map(j => `${j.target.chapterId}:${j.content}`))
      .toEqual(['A:A 的第二笔', 'B:B 的正文'])
  })

  // ── 第四轮：一笔失败不能被"后面的成功"抹掉 ──

  it('A 失败时，并发的那次 flush 不能接着写 B 并把 A 的失败记录抹掉', async () => {
    // 事故形态（Codex 2026-09 P1）：两个 flush 同时等在 A 上；A 失败后其中一轮继续排空 B，
    // B 成功 → `failure` 被清空 → failed() 为 null、hasUnsaved() 为 false，
    // 守卫于是放行切章，A 的草稿再没人管（提示过一次就"看起来没问题了"）。
    const saved: string[] = []
    let failA: (e: any) => void = () => {}
    const save = vi.fn((job: AutosaveJob<{ title: string }>) => {
      if (job.content === 'A') {
        return new Promise<void>((_resolve, reject) => { failA = reject })
      }
      saved.push(job.content)
      return Promise.resolve()
    })
    const autosave = useChapterAutosave<{ title: string }>({ delay: 3000, save })

    autosave.schedule(jobOf('A', 'A', 1))
    await vi.advanceTimersByTimeAsync(3000)   // 定时器发起 A，请求挂起
    autosave.schedule(jobOf('B', 'B', 2))     // B 排队

    const first = autosave.flush()
    const second = autosave.flush()           // 第二次 flush 同时等在 A 上
    failA(new Error('A 保存失败'))
    const [r1, r2] = await Promise.all([first, second])

    expect(r1.ok).toBe(false)
    expect(r2.ok).toBe(false)                 // 第二次也必须如实报告失败，不能报"成功"
    expect(autosave.failed()?.job.content).toBe('A')
    expect(autosave.hasUnsaved()).toBe(true)
    expect(saved).not.toContain('B')          // 有未处理的失败时不再往后写
  })

  it('失败之后：后续 flush 直接如实报失败，不再往后写队列里的 B', async () => {
    // 守卫在切章前会再 flush 一次。若这次"顺手把 B 存了"并返回成功，
    // 守卫就会放行切章，而 A 的草稿还没被用户处理（Codex 2026-09 P1 同族）。
    const saved: string[] = []
    const autosave = useChapterAutosave<{ title: string }>({
      delay: 3000,
      save: async (job) => {
        if (job.content === 'A') throw new Error('A 保存失败')
        saved.push(job.content)
      },
    })

    autosave.schedule(jobOf('A', 'A', 1))
    autosave.schedule(jobOf('B', 'B', 2))
    const first = await autosave.flush()
    expect(first.ok).toBe(false)

    const second = await autosave.flush()
    expect(second.ok).toBe(false)
    expect(second.ok === false && second.job.content).toBe('A')
    expect(saved).not.toContain('B')
    expect(autosave.hasUnsaved()).toBe(true)

    // 用户明确放弃之后才恢复排空
    autosave.discardFailed()
    const third = await autosave.flush()
    expect(third.ok).toBe(true)
    expect(saved).toEqual(['B'])
    expect(autosave.hasUnsaved()).toBe(false)
  })

  it('同一章再改一次 = 又一次保存尝试：失败记录被新编辑取代、排空恢复', async () => {
    // 阻挡不能变成"自动保存从此静默失效"：用户又改了这一章，就是要再存一次。
    const saved: string[] = []
    let failFirst = true
    const autosave = useChapterAutosave<{ title: string }>({
      delay: 3000,
      save: async (job) => {
        if (failFirst) { failFirst = false; throw new Error('网络抖了一下') }
        saved.push(job.content)
      },
    })

    autosave.schedule(jobOf('A 的第一版', 'A', 1))
    autosave.schedule(jobOf('B 的正文', 'B', 2))
    await autosave.flush()
    expect(autosave.failed()?.job.content).toBe('A 的第一版')

    autosave.schedule(jobOf('A 的第二版', 'A', 1))   // 同一章：取代失败记录
    expect(autosave.failed()).toBeNull()
    await vi.advanceTimersByTimeAsync(3000)
    await Promise.resolve()

    expect(saved.sort()).toEqual(['A 的第二版', 'B 的正文'])
    expect(autosave.hasUnsaved()).toBe(false)
  })

  it('别的章再改也不会顶掉这一章的失败记录', async () => {
    const autosave = useChapterAutosave<{ title: string }>({
      delay: 3000,
      save: async (job) => {
        if (job.content === 'A') throw new Error('A 保存失败')
      },
    })

    autosave.schedule(jobOf('A', 'A', 1))
    await autosave.flush()
    expect(autosave.failed()?.job.content).toBe('A')

    autosave.schedule(jobOf('B', 'B', 2))   // 另一个章：不许被顺手清掉
    expect(autosave.failed()?.job.content).toBe('A')
    expect(autosave.hasUnsaved()).toBe(true)
  })

  it('用户重试成功后，排空恢复（失败草稿清了才继续）', async () => {
    const saved: string[] = []
    let failOnce = true
    const autosave = useChapterAutosave<{ title: string }>({
      delay: 3000,
      save: async (job) => {
        if (failOnce) { failOnce = false; throw new Error('网络断了') }
        saved.push(job.content)
      },
    })

    autosave.schedule(jobOf('A', 'A', 1))
    autosave.schedule(jobOf('B', 'B', 2))
    await autosave.flush()
    expect(autosave.failed()?.job.content).toBe('A')

    expect(autosave.retryFailed()).toBe(true)
    await vi.advanceTimersByTimeAsync(3000)
    await Promise.resolve()

    expect(autosave.failed()).toBeNull()
    expect(saved.sort()).toEqual(['A', 'B'])
    expect(autosave.hasUnsaved()).toBe(false)
  })

  it('切章期间 hasUnsaved 必须为真（守卫据此拦下导航）', async () => {
    // flush 返回 ok 的含义必须是"该写的都写完了"：另一次 flush 取走队列里的任务时
    // 只等 `inFlight` 手里的那一个旧 promise 就返回成功，守卫会放行切章，
    // 而随后失败的那一笔已经没人处理了。
    const resolvers: Array<() => void> = []
    const save = vi.fn(() => new Promise<void>((r) => { resolvers.push(r) }))
    const autosave = useChapterAutosave<{ title: string }>({ delay: 3000, save })

    autosave.schedule(jobOf('A0', 'A', 1))
    await vi.advanceTimersByTimeAsync(3000)   // A0 在写（挂起）
    autosave.schedule(jobOf('A1', 'A', 1))    // 又有一笔待发送

    expect(autosave.hasUnsaved()).toBe(true)

    const flushed = autosave.flush()
    // 依次放行每一次挂起的写入（A0 结束后才会发起 A1）
    while (resolvers.length > 0) {
      resolvers.shift()!()
      await vi.advanceTimersByTimeAsync(0)
    }
    const result = await flushed

    expect(result.ok).toBe(true)
    expect(save).toHaveBeenCalledTimes(2)     // A0 与 A1 都真的发出去了
    expect(autosave.hasUnsaved()).toBe(false)
  })
})
