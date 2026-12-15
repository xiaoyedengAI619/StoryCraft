/**
 * 章节自动保存的待保存队列（延迟写入 + 目标绑定 + 失败保留）。
 *
 * 为什么单独抽出来
 * ----------------
 * 原来的防抖保存在 **3 秒后执行时**才去读"当前项目/章节号/标题"：
 * 编辑 A 后立刻切到 B，只要 B 还没加载完，定时器就会把 A 的正文提交给 B。
 * 版本指纹是内容哈希、不绑定章节身份，两章基准内容相同时校验也挡不住。
 *
 * 三条规矩：
 * 1. **排队时把目标钉死**：复制 target、固定 content；meta 可引用所属编辑会话，
 *    用于沿该会话自己的成功回执推进版本，不读其他页面的当前状态；
 * 2. **同一个队列串行**：`flush()` 会先等正在执行的那一次写入结束（`inFlight`），
 *    再处理待发送的任务——否则"切章时上一次请求还没回来"就变成两个写入赛跑；
 * 3. **失败不丢稿**：写入失败时任务被留在 `failed` 里（不是"提示一下然后消失"），
 *    调用方拿到 `FlushResult.ok === false` 后必须先处理，再决定要不要切走。
 */

export interface AutosaveTarget {
  /** 项目 ID */
  projectId: string
  /** **稳定**章节 ID（重排章号不影响归属） */
  chapterId: string
  /** 章节号（接口路径用；必须与 chapterId 来自**同一个**章节快照） */
  chapterNumber: number
}

export interface AutosaveJob<M = unknown> {
  target: AutosaveTarget
  content: string
  meta?: M
}

/** 保存、取消和失败恢复都使用同一个目标判定；章号只是可变的位置。 */
export function sameAutosaveTarget(a: AutosaveTarget, b: AutosaveTarget): boolean {
  return a.projectId === b.projectId && a.chapterId === b.chapterId
}

/** 一次 flush 的结果：失败时带着任务与错误，调用方据此决定"拦住导航"还是"让用户选" */
export type FlushResult<M = unknown> =
  | { ok: true }
  | { ok: false; job: AutosaveJob<M>; error: any; conflict: boolean }

export interface AutosaveHooks<M = unknown> {
  /** 真正执行写入（抛错由本模块转交 onConflict / onError 并保留任务） */
  save: (job: AutosaveJob<M>) => Promise<unknown>
  /** HTTP 409：目标章节被 AI/别的会话改过，或章号已经指向另一章 */
  onConflict?: (job: AutosaveJob<M>, error: any) => void
  /** 其它失败（网络、5xx 等） */
  onError?: (job: AutosaveJob<M>, error: any) => void
  /** 写入成功（用于更新"已保存"基线；`result` 是 `save` 的返回值，响应里通常带新基准） */
  onSaved?: (job: AutosaveJob<M>, result: unknown) => void
}

export interface UseChapterAutosaveOptions<M = unknown> extends AutosaveHooks<M> {
  /** 延迟毫秒数，默认 3000 */
  delay?: number
}

export interface ChapterAutosave<M = unknown> {
  /** 排队一次保存（覆盖队列里的上一笔：同一章的连续输入只发最后一次） */
  schedule: (job: AutosaveJob<M>) => void
  /** 立刻写入待发送任务，并等待正在执行的写入（切章/离开页面前调用） */
  flush: () => Promise<FlushResult<M>>
  /** 丢弃待发送任务（手动保存已经写过同样内容时） */
  cancel: (target?: AutosaveTarget) => void
  /** 上一次失败的任务（草稿）：留着给用户重试或明确放弃 */
  failed: () => { job: AutosaveJob<M>; error: any; conflict: boolean } | null
  /** 放弃失败草稿（用户明确选择"放弃改动并切走"） */
  discardFailed: () => void
  /** 重试失败草稿（重新排队；409 场景重试前应先重新加载） */
  retryFailed: () => boolean
  /** 是否还有未落盘的正文（待发送或失败草稿） */
  hasUnsaved: () => boolean
  /** 目标是否已有无法取消的请求在执行 */
  isSaving: (target: AutosaveTarget) => boolean
}

export function useChapterAutosave<M = unknown>(
  options: UseChapterAutosaveOptions<M>,
): ChapterAutosave<M> {
  const delay = options.delay ?? 3000
  //: 按目标排队的待发送任务（同章合并成最后一次；不同章各自保留）
  const queue: AutosaveJob<M>[] = []
  let timer: ReturnType<typeof setTimeout> | null = null
  let inFlight: Promise<FlushResult<M>> | null = null
  let activeTarget: AutosaveTarget | null = null
  let failure: { job: AutosaveJob<M>; error: any; conflict: boolean } | null = null

  function clearTimer() {
    if (timer) {
      clearTimeout(timer)
      timer = null
    }
  }

  function cancel(target?: AutosaveTarget) {
    for (let i = queue.length - 1; i >= 0; i--) {
      if (!target || sameAutosaveTarget(queue[i].target, target)) queue.splice(i, 1)
    }
    if (queue.length === 0) clearTimer()
  }

  async function run(job: AutosaveJob<M>): Promise<FlushResult<M>> {
    try {
      // 把返回值交给 onSaved：保存响应里的新基准要**同步**写回调用方的基线，
      // 否则"另发一个读取请求去拿基准"的这段窗口里入队的任务还带着旧基准，白挨一次 409
      const result = await options.save(job)
      // 成功不清任何失败记录：`flush()` 在有未处理失败时会直接返回、根本不会走到这里
      // （见 flush 的循环头）。失败只由 `retryFailed()` / `discardFailed()` 清除——
      // 谁也别想"顺手"把一个还在等用户决定的失败抹掉。
      options.onSaved?.(job, result)
      return { ok: true }
    } catch (error: any) {
      const conflict = error?.status === 409
      failure = { job, error, conflict }
      if (conflict) options.onConflict?.(job, error)
      else options.onError?.(job, error)
      return { ok: false, job, error, conflict }
    }
  }

  function schedule(job: AutosaveJob<M>) {
    // 用户又改了**同一章**：这是对同一目标的又一次保存尝试，那一笔"失败待处理"的记录
    // 被这次新编辑取代（草稿内容还在编辑器里，新任务带的就是最新内容）。
    // 没有这一条，一次网络抖动就会让自动保存从此静默失效——队列被一个再没人碰的
    // 失败记录卡住。**只对同一目标**这么做：别的章的失败仍然拦着排空（见 flush）。
    if (failure && sameAutosaveTarget(failure.job.target, job.target)) failure = null
    // **按目标排队**，不是单个槽位：只要队列里已有同章的待发送任务就合并成最后一次；
    // 不同章的任务**各自保留**。
    // 为什么不能用"单个槽位 + 跨章时先 flush"：`flush()` 是异步的，它第一步要 await
    // 正在执行的那一笔，等到它醒来时槽位早已被新任务覆盖——上一章的改动就这么没了
    // （Codex 2026-09 复现：A0 执行中 → A1 待发 → B1 入队，实际只保存了 A0、B1）。
    const snapshot = { ...job, target: { ...job.target } }
    const idx = queue.findIndex(q => sameAutosaveTarget(q.target, snapshot.target))
    if (idx >= 0) queue[idx] = snapshot
    else queue.push(snapshot)
    // 目标与正文在入队这一刻就固定下来，执行时不再读"当前章节"
    clearTimer()
    timer = setTimeout(() => {
      timer = null
      void flush()
    }, delay)
  }

  async function flush(): Promise<FlushResult<M>> {
    clearTimer()
    // 反复"等在执行的那一次 → 取队列里的下一笔"，直到**真的**没有在执行的写入、
    // 也没有待发送任务为止。
    // 为什么要循环而不能"看一眼 inFlight 就决定"：另一次 flush（定时器触发的那一次）
    // 可能先一步把队列里的任务取走并在执行，我这次如果只看一眼就返回成功，调用方
    // （路由守卫）会以为已经落盘而放行切章——那一笔随后失败时用户已经离开，草稿只剩在
    // 内存里没人处理。返回 `ok` 的含义必须是"该写的都写完了"。
    //
    // **唯一的不变量**：只要有一笔失败还没被用户处理，就把它如实报出去、不再往后写。
    // 没有这条，两个并发的 flush 会这样收场（Codex 2026-09 P1 的运行复现）：
    // A 在飞、B 排队、两个 flush 同时等 A；A 失败后其中一轮接着写 B，
    // B 成功 → 失败记录被顶掉 → failed() 为 null、hasUnsaved() 为 false，
    // 守卫于是放行切章，A 的草稿再没人管。队列里的任务留在原处，
    // `retryFailed()` / `discardFailed()`（用户明确处理）之后自动恢复排空。
    let last: FlushResult<M> = { ok: true }
    for (;;) {
      if (failure) {
        return { ok: false, job: failure.job, error: failure.error, conflict: failure.conflict }
      }
      // ① 先等正在执行的那一次：同章写入串行，切章/导航不能抢在它前面
      if (inFlight) {
        last = await inFlight
        continue      // 成功了看还有没有下一笔；失败了由循环开头如实报出
      }
      if (queue.length === 0) return last

      // ② 按入队顺序**逐笔**写完（同章已合并；不同章各自保留，绝不丢）
      const job = queue.shift() as AutosaveJob<M>
      activeTarget = job.target
      const promise = run(job)
      inFlight = promise
      try {
        last = await promise
      } finally {
        if (inFlight === promise) {
          inFlight = null
          activeTarget = null
        }
      }
    }
  }

  function failed() {
    return failure
  }

  function discardFailed() {
    failure = null
  }

  function retryFailed() {
    if (!failure) return false
    // 请求在飞时可能已有更新的草稿排队，重试优先用新稿，绝不在它之后再写回旧稿。
    const idx = queue.findIndex(q => sameAutosaveTarget(q.target, failure!.job.target))
    const job = idx >= 0 ? queue.splice(idx, 1)[0] : failure.job
    queue.unshift(job)
    failure = null
    clearTimer()
    timer = setTimeout(() => {
      timer = null
      void flush()
    }, delay)
    return true
  }

  function hasUnsaved() {
    return queue.length > 0 || failure !== null || inFlight !== null
  }

  const isSaving = (target: AutosaveTarget) => !!activeTarget && sameAutosaveTarget(activeTarget, target)
  return { schedule, flush, cancel, failed, discardFailed, retryFailed, hasUnsaved, isSaving }
}
