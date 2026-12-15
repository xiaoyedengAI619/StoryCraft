<template>
  <div class="co-page">
    <!-- 左侧：章节列表 -->
    <aside class="co-sidebar">
      <ChapterList
        :chapters="chapterStore.chapters"
        :active-num="currentChapterNum"
        @select="handleChapterSelect"
      />
    </aside>

    <!-- 中间：章纲内容 -->
    <main class="co-main">
      <!-- 头部导航 -->
      <div class="co-toolbar">
        <div class="co-chapter-nav">
          <el-button size="small" :icon="ArrowLeft" :disabled="currentChapterNum <= 1" @click="prevChapter">
            上一章
          </el-button>
          <h2 class="co-chapter-title">
            第 {{ currentChapterNum }} 章 · 章纲
          </h2>
          <el-button size="small" :icon="ArrowRight" @click="nextChapter">
            下一章
          </el-button>
        </div>
        <div class="co-actions">
          <el-tag v-if="currentStatus" :type="statusTagType" size="small">
            {{ statusLabel }}
          </el-tag>
          <el-button
            size="small"
            @click="router.push('/project/' + projectId + '/outline')"
          >
            返回大纲
          </el-button>
          <el-button
            type="primary"
            size="small"
            :loading="isGenerating"
            :disabled="!canEdit"
            @click="handleGenerate"
          >
            {{ isGenerating ? '生成中...' : '生成章纲' }}
          </el-button>
          <el-button
            size="small"
            :loading="saving"
            :disabled="!canEdit"
            @click="handleSave"
          >
            保存
          </el-button>
          <el-button
            size="small"
            type="success"
            :icon="'Edit'"
            @click="router.push('/project/' + projectId + '/write/' + currentChapterNum)"
          >
            去写正文
          </el-button>
        </div>
      </div>

      <!-- 生成进度 -->
      <AgentThinkingIndicator
        v-if="isGenerating"
        state="generating"
        tool-name="章纲生成"
        :elapsed="genState.elapsed"
      />

      <!-- 章纲编辑器 -->
      <div class="co-editor">
        <el-tabs v-model="viewMode">
          <el-tab-pane label="编辑" name="edit">
            <el-input
              v-model="outlineContent"
              :disabled="!canEdit"
              type="textarea"
              :rows="24"
              :placeholder="'请输入或生成第' + currentChapterNum + '章的章纲...'"
              resize="vertical"
            />
          </el-tab-pane>
          <el-tab-pane label="预览" name="preview">
            <MarkdownRenderer :content="outlineContent" />
          </el-tab-pane>
        </el-tabs>
      </div>
    </main>

    <!-- 浮动AI -->
    <FloatingAIChat />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, nextTick, watch, computed } from 'vue'
import { useRoute, useRouter, onBeforeRouteUpdate, onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import { useChapterStore } from '@/stores/chapter'
import { chapterApi } from '@/api/chapters'
import { outlineToMarkdown } from '@/utils/outlineFormatter'
import { useGeneration } from '@/composables/useGeneration'
import type { TagType } from '@/types'
import { useAnalytics } from '@/composables/useAnalytics'
import { useUndoRedo } from '@/composables/useUndoRedo'
import { useChapterAutosave } from '@/composables/useChapterAutosave'
import type { AutosaveJob, AutosaveTarget } from '@/composables/useChapterAutosave'
import ChapterList from '@/components/writing/ChapterList.vue'
import MarkdownRenderer from '@/components/writing/MarkdownRenderer.vue'
import AgentThinkingIndicator from '@/components/chat/AgentThinkingIndicator.vue'
import FloatingAIChat from '@/components/chat/FloatingAIChat.vue'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => route.params.id as string)
const chapterNumFromRoute = computed(() => parseInt(route.params.chapterNum as string) || 1)
const chapterStore = useChapterStore()
const { getState, startGeneration } = useGeneration()
const { track } = useAnalytics()

const currentChapterNum = ref(1)
const viewMode = ref<'edit' | 'preview'>('preview')
const outlineContent = ref('')
const saving = ref(false)

// 全局生成状态
const genState = computed(() => getState(projectId.value, currentChapterNum.value, 'outline'))
const isGenerating = computed(() => genState.value?.status === 'generating')

// 撤销/重做
let ignoreChange = false
const undoRedo = useUndoRedo(
  () => outlineContent.value,
  (val) => { ignoreChange = true; outlineContent.value = val; nextTick(() => { ignoreChange = false }) },
)
interface OutlineSession {
  target: AutosaveTarget
  savedContent: string
  revision: string
}
// 目标、基准和已保存内容一起切换；旧任务始终持有它所属的会话。
const editSession = ref<OutlineSession | null>(null)
const loadingOutline = ref(true)
const lastSavedContent = computed(() => editSession.value?.savedContent ?? '')
const canEdit = computed(() => !loadingOutline.value && !!editSession.value
  && editSession.value.target.projectId === projectId.value
  && editSession.value.target.chapterNumber === currentChapterNum.value)

// 章纲的自动保存与正文用同一套队列（composables/useChapterAutosave）：
// 排队时钉死目标、串行写入、失败保留草稿，切章时由路由守卫拦下来问用户。
const autosave = useChapterAutosave<OutlineSession>({
  delay: 2000,
  // 连续保存只能沿本会话的成功回执推进基准，不能读取另一个页面的当前指纹。
  save: (job) => {
    if (!job.meta?.revision) throw new Error('尚未确认章纲保存基准，请重新加载后再保存')
    return chapterApi.save(job.target.projectId, job.target.chapterNumber, {
      chapter_outline: job.content,
      chapter_id: job.target.chapterId,
      expected_outline_revision: job.meta.revision,
    })
  },
  onSaved: (job, result) => {
    const session = job.meta!
    session.savedContent = job.content
    const data = (result as any)?.data ?? result
    session.revision = data?.outline_revision || ''
    if (!session.revision) void refreshOutlineRevision(session)
  },
  onConflict: () => {
    // 409 有两种成因：章纲在编辑期间被 AI/别的会话改过，或章号已经指向另一章
    ElMessage.error({
      message: '这一章的章纲已经变了（刚被 AI 改过，或章节顺序变了），本次保存没有写入。请重新加载对比后再保存。',
      duration: 0,
      showClose: true,
    })
  },
  onError: (job, error) => {
    ElMessage.error('章纲保存失败（改动还在编辑器里）：' + (error?.message || '未知错误'))
  },
})

/**
 * 当前章纲的保存任务：**目标与正文都在入队这一刻钉死**。
 * 两者必须来自同一个章节快照——章号和 chapterId 分头取值会在切章期间错配。
 */
function outlineSaveJob(): AutosaveJob<OutlineSession> | null {
  if (!canEdit.value || !editSession.value) return null
  return {
    target: { ...editSession.value.target },
    content: outlineContent.value,
    meta: editSession.value,
  }
}

function scheduleOutlineSave() {
  const job = outlineSaveJob()
  if (!job || isGenerating.value) return
  if (job.content === lastSavedContent.value && !autosave.isSaving(job.target)) {
    autosave.cancel(job.target)
    return
  }
  autosave.schedule(job)
}

/** 立刻写入待保存的章纲（切章/离开前由守卫调用） */
function flushOutlineSave() {
  return autosave.flush()
}

/** 只刷新章纲指纹（AI 生成/外部改动之后），不动编辑器内容 */
async function refreshOutlineRevision(session: OutlineSession) {
  const { projectId: forProject, chapterNumber: forChapter, chapterId } = session.target
  const saved = session.savedContent
  const revision = session.revision
  try {
    const res = await chapterApi.get(forProject, forChapter)
    const data = (res as any).data || res
    // 旧服务端无版本回执时，只接受与已保存内容、身份同时匹配的读取结果。
    // 外部更新的指纹不能被用来给旧内容授权，迟到读取也不能倒退已推进的基准。
    if (data?.chapter_id === chapterId && session.savedContent === saved && session.revision === revision
      && tryParseAndFormat(data?.chapter_outline) === saved && data?.outline_revision) {
      session.revision = data.outline_revision
    }
  } catch {
    // 读不到就先不更新：下一次保存会按旧指纹被判冲突，用户会得到明确提示而不是静默覆盖
  }
}

/**
 * 切章/离开前：写不成功就不放行，由用户选择保留草稿还是放弃。
 * 返回 true = 允许离开。
 */
async function confirmLeaveWithUnsaved(): Promise<boolean> {
  const result = await flushOutlineSave()
  const dirty = !result.ok || autosave.hasUnsaved() || outlineContent.value !== lastSavedContent.value
  if (!dirty) return true
  const detail = !result.ok ? `保存失败：${result.error?.message || '未知错误'}。` : ''
  try {
    await ElMessageBox.confirm(
      `章纲还有改动没有保存。${detail}现在离开会丢掉这些改动。`,
      '有未保存的章纲改动',
      {
        confirmButtonText: '留在本页（保留草稿）',
        cancelButtonText: '放弃改动并离开',
        type: 'warning',
        distinguishCancelAndClose: true,
      },
    )
    return false
  } catch (action) {
    // 只有明确点"放弃改动并离开"才放行；关闭弹窗（X / Esc）等于"再想想"，
    // 必须留在本页、草稿继续保留
    if (action === 'cancel') {
      autosave.cancel()
      autosave.discardFailed()
      return true
    }
    return false
  }
}

// 监听内容变化 → 记录历史 + 自动保存
watch(outlineContent, (newVal) => {
  if (ignoreChange) return
  undoRedo.pushState()
  scheduleOutlineSave()
})

const currentChapter = computed(() => {
  return chapterStore.chapters.find(c => c.chapter_number === currentChapterNum.value)
})

const currentStatus = computed(() => currentChapter.value?.status)
const statusLabel = computed(() => {
  const labels: Record<string, string> = { draft: '草稿', writing: '写作中', completed: '已完成', reviewed: '已审查' }
  return labels[currentStatus.value || ''] || ''
})
const statusTagType = computed<TagType>(() => {
  const types: Record<string, TagType> = { draft: 'info', writing: 'warning', completed: 'success', reviewed: 'primary' }
  return types[currentStatus.value || ''] || 'info'
})

onMounted(async () => {
  try {
    await chapterStore.fetchChapters(projectId.value)
  } catch {}
  currentChapterNum.value = chapterNumFromRoute.value
  loadChapterOutline()
})

// key 里同时带项目和章号：同章号切项目也要重新加载，否则会继续显示旧项目的章纲、
// 并把它写回旧项目。旧写法只看章号，且 projectId 是初始化时的常量。
watch(
  () => `${projectId.value}:${chapterNumFromRoute.value}`,
  () => {
    currentChapterNum.value = chapterNumFromRoute.value
    loadChapterOutline()
  },
)

// 切章/离开前：写不成功就拦下来问用户（与写作页同一套策略）
// 不能因为"项目也变了"就放行——那样会跳过保存检查，让未保存的章纲无声消失。
onBeforeRouteUpdate(async () => await confirmLeaveWithUnsaved())
onBeforeRouteLeave(async () => await confirmLeaveWithUnsaved())

function tryParseAndFormat(raw: any): string {
  if (!raw) return ''
  if (typeof raw === 'string') {
    try {
      const parsed = JSON.parse(raw)
      return outlineToMarkdown(parsed)
    } catch {
      return raw
    }
  }
  return outlineToMarkdown(raw)
}

/** 加载请求序号：迟到的响应不许覆盖当前显示（快速切章/切项目时 A 的响应会更晚回来） */
let loadSeq = 0

async function loadChapterOutline() {
  const seq = ++loadSeq
  loadingOutline.value = true
  // 读取时就把这一章的归属记下来（响应回来时再比对，迟到的不许落地）
  const forProject = projectId.value
  const forChapter = currentChapterNum.value
  try {
    let res
    try {
      res = await chapterApi.get(forProject, forChapter)
    } catch (error: any) {
      if (seq !== loadSeq) return
      if (error?.status !== 404) throw error
      await chapterStore.createChapter(forProject, { chapter_number: forChapter, title: `第 ${forChapter} 章` })
      if (seq !== loadSeq) return
      res = await chapterApi.get(forProject, forChapter)
    }
    if (seq !== loadSeq) return
    const data = (res as any).data || res
    if (!data?.chapter_id || !data?.outline_revision) throw new Error('章节响应缺少身份或版本，请重新加载')
    const raw = data?.chapter_outline || data?.outline_content
    outlineContent.value = tryParseAndFormat(raw)
    editSession.value = {
      target: { projectId: forProject, chapterId: data.chapter_id, chapterNumber: forChapter },
      savedContent: outlineContent.value,
      revision: data.outline_revision,
    }
    undoRedo.reset()
  } catch (error: any) {
    if (seq !== loadSeq) return
    editSession.value = null
    ElMessage.error('章纲加载失败：' + (error?.message || '未知错误'))
  } finally {
    if (seq === loadSeq) loadingOutline.value = false
  }
}

function handleChapterSelect(num: number) {
  router.push(`/project/${projectId.value}/chapter-outline/${num}`)
}

function prevChapter() {
  if (currentChapterNum.value > 1) {
    router.push(`/project/${projectId.value}/chapter-outline/${currentChapterNum.value - 1}`)
  }
}

function nextChapter() {
  router.push(`/project/${projectId.value}/chapter-outline/${currentChapterNum.value + 1}`)
}

async function handleSave() {
  const job = outlineSaveJob()
  if (!job) return
  if (isGenerating.value) {
    ElMessage.warning('章纲正在生成，等它结束后再保存')
    return
  }
  saving.value = true
  try {
    // 手动保存**也走队列**：与正在进行的自动保存串行，不会互相覆盖；
    // 失败时草稿留在队列里（提示由 onConflict/onError 给出），由用户决定重试或放弃。
    // 旧写法直接发请求，等于绕过队列——正在跑的旧请求返回后会把这次的新内容盖回旧稿。
    autosave.schedule(job)
    const result = await autosave.flush()
    if (result.ok) ElMessage.success('章纲保存成功')
  } finally {
    saving.value = false
  }
}

async function handleGenerate() {
  const session = editSession.value
  if (!canEdit.value || !session) return
  const genChapterNum = currentChapterNum.value
  // 生成开始时把**这一章是谁**整份记下来：只比章号挡不住"同章号切项目"
  // （A 项目第 1 章生成中，用户切到 B 项目第 1 章，结果回调会把 A 的章纲
  // 设成 B 的编辑器内容与"已保存"基线，之后一编辑就存进 B —— Codex 2026-09 P1）。
  const genTarget = { ...session.target }
  track('outline_generate', { chapter: genChapterNum })

  await startGeneration(
    genTarget.projectId,
    genChapterNum,
    `第 ${genChapterNum} 章章纲`,
    {
      url: `/api/v1/projects/${genTarget.projectId}/chapters/${genChapterNum}/outline/generate`,
      body: { user_input: '', chapter_id: genTarget.chapterId, expected_outline_revision: session.revision },
      // 章纲生成与正文生成必须分开记状态：都用"项目+章号"为键时，
      // 一个在生成会让另一个误判"正在生成"，章纲自动保存还会被错误抑制
      kind: 'outline',
      onEvent: (eventType, data) => {
        if (eventType === 'post_processing') {
          return true
        }
        return false
      },
      onDone: (result) => {
        const raw = result?.outline || result?.content || ''
        if (!raw) return
        // 项目、章号、稳定章节 ID 三个都要对上：少了任何一个，
        // "切到另一个项目的同一章号"就会把别的项目的结果写成这里的章纲
        if (
          projectId.value !== genTarget.projectId
          || currentChapterNum.value !== genTarget.chapterNumber
          || editSession.value !== session
        ) return
        if (outlineContent.value !== lastSavedContent.value) {
          // 生成期间用户也改过章纲：**保留用户的字**，不覆盖编辑器、也不刷新指纹。
          // 刷新指纹会让排队中的草稿带着"刚学到的新基准"提交，等于绕过保护把生成稿盖掉；
          // 保持旧基准则保存时会被判过期（提示重新加载对比），生成稿不会被覆盖。
          ElMessage.warning(
            '章纲已生成并保存，但你在生成期间也改过章纲：这里保留的是你的改动。' +
            '保存时若提示版本冲突，请先重新加载对比，避免覆盖生成稿。',
          )
          return
        }
        outlineContent.value = tryParseAndFormat(raw)
        // 生成结果**已经由服务端写入**章纲：把它当作"已保存"，不要排队再 PUT 一遍
        // （前端回写会先读到别人的新基准、再拿同一份旧稿去覆盖它，还多出一个版本）。
        session.savedContent = outlineContent.value
        // 优先采用本次保存回执的指纹；兼容旧响应时，只接纳与已保存内容匹配的回读。
        session.revision = result?.outline_revision || ''
        if (!session.revision) void refreshOutlineRevision(session)
      },
    },
  )
}

onBeforeUnmount(() => {
  ++loadSeq
  autosave.cancel()
})
</script>

<style scoped>
.co-page {
  display: flex;
  height: 100%;
}

/* 左侧栏 */
.co-sidebar {
  width: 220px;
  flex-shrink: 0;
}

/* 中间主区域 */
.co-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: var(--sc-space-md) var(--sc-space-lg);
  overflow-y: auto;
}

.co-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-md);
  flex-shrink: 0;
}

.co-chapter-nav {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
}

.co-chapter-title {
  font-size: var(--sc-font-size-h2);
  color: var(--sc-text-primary);
  margin: 0;
  min-width: 160px;
  text-align: center;
}

.co-actions {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
}

.co-editor {
  flex: 1;
  min-height: 0;
}
</style>
