<template>
  <div class="writing-page">
    <!-- 左侧：章节列表 -->
    <aside class="ww-sidebar">
      <ChapterList
        :chapters="chapterStore.chapters"
        :active-num="currentChapterNum"
        @select="handleChapterSelect"
      />
      <div class="ww-sidebar-footer">
        <el-button size="small" text @click="showAddChapterDialog = true" :icon="'Plus'">
          添加章节
        </el-button>
        <!-- 回收站：删除只删记录，正文与版本都还在（删错了能从这里恢复） -->
        <el-button size="small" text @click="openRecycleBin" :icon="'Delete'">
          回收站
        </el-button>
      </div>
    </aside>

    <!-- 中央编辑区 -->
    <main class="ww-main">
      <!-- 工具栏 -->
      <div class="ww-toolbar">
        <div class="toolbar-left">
          <el-button
            :type="hasUnsavedChanges ? 'primary' : 'default'"
            size="small"
            :loading="manualSaving"
            @click="handleManualSave"
            :icon="'Upload'"
          >
            <template v-if="manualSaving">保存中...</template>
            <template v-else-if="hasUnsavedChanges">保存 *</template>
            <template v-else>已保存</template>
          </el-button>
          <span v-if="autoSaveLastTime" class="save-time">{{ formatSaveTime(autoSaveLastTime) }}</span>
        </div>

        <div class="toolbar-center">
          <span class="chapter-label">
            {{ currentChapterNum > 0 ? `第 ${currentChapterNum} 章` : '未选择章节' }}
          </span>
          <span v-if="wordCount > 0" class="word-count">{{ wordCount.toLocaleString() }} 字</span>
          <span v-if="chapterStore.currentChapter?.title" class="chapter-name">
            — {{ chapterStore.currentChapter.title }}
          </span>
        </div>

        <div class="toolbar-right">
          <el-button
            size="small"
            @click="router.push('/project/' + projectId + '/outline')"
          >
            大纲
          </el-button>
          <el-button
            size="small"
            :disabled="!currentChapterNum"
            @click="router.push('/project/' + projectId + '/chapter-outline/' + currentChapterNum)"
          >
            章纲
          </el-button>
          <el-checkbox v-model="continueUseContext" size="small" class="continue-option">
            带设定
          </el-checkbox>
          <el-button
            size="small"
            :loading="isContinuing"
            :disabled="!editorContent.trim() || isContinuing || isGenerating"
            @click="handleContinue"
          >
            {{ isContinuing ? '续写中...' : 'AI 续写' }}
          </el-button>
          <el-button
            type="primary"
            size="small"
            :loading="isGenerating"
            :disabled="!currentChapterNum || isGenerating"
            @click="openPreGenDialog"
            :icon="'MagicStick'"
          >
            {{ isGenerating ? '生成中...' : 'AI 生成' }}
          </el-button>
        </div>
      </div>

      <!-- 生成进度 -->
      <AgentThinkingIndicator
        v-if="isGenerating"
        state="generating"
        tool-name="章节正文"
        :elapsed="genState.elapsed"
        class="ww-thinking"
      />

      <!-- 编辑器 -->
      <div class="ww-editor">
        <MarkdownEditor v-model="editorContent" />
      </div>

      <!-- 流式生成展示 -->
      <div v-if="isGenerating && streamText" class="ww-stream">
        <SseStreamRenderer :text="streamText" :is-streaming="isGenerating" />
      </div>

      <!-- 底部标签 -->
      <div class="ww-bottom">
        <el-tabs v-model="bottomTab" class="bottom-tabs">
          <el-tab-pane label="章节信息" name="info">
            <div class="info-grid" v-if="chapterStore.currentChapter">
              <div class="info-item">
                <span class="info-label">字数</span>
                <span>{{ wordCount.toLocaleString() }} 字</span>
              </div>
              <div class="info-item">
                <span class="info-label">状态</span>
                <el-tag size="small">{{ statusLabel }}</el-tag>
              </div>
              <div class="info-item" v-if="chapterStore.currentChapter.user_instruction">
                <span class="info-label">指令</span>
                <span class="info-value">{{ chapterStore.currentChapter.user_instruction }}</span>
              </div>
            </div>
          </el-tab-pane>

          <el-tab-pane label="审查" name="review">
            <div v-if="reviewStore.reviewResult" class="review-info">
              <div class="review-score">
                <span>综合评分</span>
                <el-progress :percentage="reviewScore" :color="reviewScoreColor" :stroke-width="6" />
              </div>
              <div v-for="dim in reviewStore.reviewResult.dimensions" :key="dim.name" class="review-dim">
                <span class="dim-label">{{ dim.label }}</span>
                <el-progress :percentage="Math.round((dim.score / dim.max_score) * 100)" :stroke-width="4" :show-text="false" />
                <span class="dim-score">{{ dim.score }}/{{ dim.max_score }}</span>
              </div>
            </div>
            <div v-else class="review-empty">
              <span>暂无审查结果</span>
              <el-button size="small" text @click="handleReview" :loading="reviewStore.loading">执行审查</el-button>
            </div>
          </el-tab-pane>

          <el-tab-pane label="Agent 日志" name="agent">
            <ToolCallTrace :calls="agentCalls" />
          </el-tab-pane>
        </el-tabs>
      </div>
    </main>

    <!-- 浮动AI -->
    <FloatingAIChat />

    <!-- 生成对话框 -->
    <el-dialog v-model="showPreGenDialog" title="AI 生成设置" width="500px" :close-on-click-modal="false">
      <div class="pre-gen-info">
        将为第 {{ currentChapterNum }} 章生成内容
      </div>
      <el-form label-position="top" class="pre-gen-form">
        <el-form-item label="用户指令（可选）">
          <el-input
            v-model="userInstruction"
            type="textarea"
            :rows="4"
            placeholder="例如：这一章要有战斗场面，突出主角的成长..."
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showPreGenDialog = false">取消</el-button>
        <el-button type="primary" @click="handleGenerate" :loading="isGenerating">开始生成</el-button>
      </template>
    </el-dialog>

    <!-- 添加章节对话框 -->
    <el-dialog v-model="showAddChapterDialog" title="添加章节" width="400px">
      <el-form label-position="top">
        <el-form-item label="章节标题">
          <el-input v-model="newChapterTitle" placeholder="可选，留空自动生成" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAddChapterDialog = false">取消</el-button>
        <el-button type="primary" @click="handleAddChapter" :loading="chapterStore.loading">添加</el-button>
      </template>
    </el-dialog>

    <!-- 回收站：删除只删记录，正文与版本都还在 —— 删错了可以从这里正式恢复 -->
    <el-dialog v-model="showRecycleBin" title="回收站" width="560px">
      <div v-if="recycleLoading">读取中…</div>
      <div v-else-if="deletedChapters.length === 0">没有可恢复的章节。</div>
      <el-table v-else :data="deletedChapters" size="small">
        <el-table-column prop="title" label="标题" min-width="140" />
        <el-table-column prop="word_count" label="字数" width="80" />
        <el-table-column prop="versions" label="版本数" width="80" />
        <el-table-column prop="deleted_at" label="删除时间" min-width="150" />
        <el-table-column label="操作" width="90">
          <template #default="scope">
            <el-button size="small" type="primary" text @click="handleRestore(scope.row)">恢复</el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="showRecycleBin = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRoute, useRouter, onBeforeRouteUpdate, onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useChapterStore } from '@/stores/chapter'
import { chapterApi } from '@/api/chapters'
import { useProjectStore } from '@/stores/project'
import { useReviewStore } from '@/stores/review'
import { useEntityStore } from '@/stores/entity'
import { useGeneration } from '@/composables/useGeneration'
import { writingAssistApi } from '@/api/writingAssist'
import { useUndoRedo } from '@/composables/useUndoRedo'
import { useChapterAutosave } from '@/composables/useChapterAutosave'
import { countWords } from '@/utils/wordCount'
import { useAnalytics } from '@/composables/useAnalytics'
import ChapterList from '@/components/writing/ChapterList.vue'
import MarkdownEditor from '@/components/writing/MarkdownEditor.vue'
import SseStreamRenderer from '@/components/writing/SseStreamRenderer.vue'
import AgentThinkingIndicator from '@/components/chat/AgentThinkingIndicator.vue'
import ToolCallTrace from '@/components/chat/ToolCallTrace.vue'
import FloatingAIChat from '@/components/chat/FloatingAIChat.vue'
import type { ToolCall } from '@/components/chat/ToolCallTrace.vue'

const route = useRoute()
const router = useRouter()
const chapterStore = useChapterStore()
const projectStore = useProjectStore()
const reviewStore = useReviewStore()
const entityStore = useEntityStore()
const { getState, startGeneration } = useGeneration()
const { track } = useAnalytics()

const projectId = computed(() => route.params.id as string)
const routeChapterNum = computed(() => {
  const num = route.params.chapterNum
  return num ? parseInt(num as string, 10) : 0
})

const currentChapterNum = ref(0)
const editorContent = ref('')
const chapterTitle = ref('')
const manualSaving = ref(false)
const bottomTab = ref('info')
const briefPanelVisible = ref(false)
const showPreGenDialog = ref(false)
const showAddChapterDialog = ref(false)
const userInstruction = ref('')
const newChapterTitle = ref('')
const agentCalls = ref<ToolCall[]>([])

// 全局生成状态（切换章节不丢失）
const genState = computed(() => getState(projectId.value, currentChapterNum.value))
const streamText = computed(() => genState.value?.streamingText || '')
const isGenerating = computed(() => genState.value?.status === 'generating')
const isContinuing = ref(false)
// 套用不了的续写结果按**章节 ID** 留成候选：既不写错章，也不白白丢掉 AI 的结果。
// 回到那一章时再问用户要不要追加（Codex 2026-09 P1 #7）。
const continuationCandidates = ref<Record<string, string>>({})

function stashContinuation(chapterId: string, text: string) {
  if (!chapterId || !text) return
  continuationCandidates.value = { ...continuationCandidates.value, [chapterId]: text }
}

function dropContinuation(chapterId: string) {
  if (!chapterId) return
  const next = { ...continuationCandidates.value }
  delete next[chapterId]
  continuationCandidates.value = next
}

function appendContinuation(text: string) {
  editorContent.value = `${editorContent.value.replace(/\s+$/, '')}\n\n${text}`
}

/** 回到有候选续写的章节时问一次；关闭弹窗＝保留候选，下次再问 */
async function offerStashedContinuation(chapterId: string) {
  const text = continuationCandidates.value[chapterId]
  if (!text) return
  try {
    await ElMessageBox.confirm(
      '上次为这一章生成的续写结果还留着，要追加到正文末尾吗？',
      '有一份续写候选',
      {
        confirmButtonText: '追加到末尾',
        cancelButtonText: '丢弃',
        type: 'info',
        distinguishCancelAndClose: true,
      },
    )
    appendContinuation(text)
    dropContinuation(chapterId)
  } catch (action) {
    if (action === 'cancel') dropContinuation(chapterId) // 明确丢弃
    // 'close'：保留候选，下次进这一章再问
  }
}
// 带设定续写：把总纲/世界设定交给模型，避免它编出书里没有的角色与规则
const continueUseContext = ref(true)

// 撤销/重做（正文编辑器，去抖：停输入 1 秒后才推栈）
const undoRedo = useUndoRedo(
  () => editorContent.value,
  (val) => { editorContent.value = val },
)
let undoDebounce: ReturnType<typeof setTimeout> | null = null
let lastPushedContent = ''
const autoSaveLastContent = ref<string | null>(null)
const autoSaveLastTime = ref<string | null>(null)
const hasUnsavedChanges = computed(() => editorContent.value !== autoSaveLastContent.value)

// ── 自动保存：**排队时把目标钉死**（见 composables/useChapterAutosave.ts）──
// 原来的写法是 `useDebounceFn(async (val) => save(val, projectId.value, currentChapterNum.value, chapterTitle.value))`：
// 项目、章号、标题都在 3 秒**执行时**才读。编辑 A 后立刻切到 B，只要 B 还没加载完，
// 定时器就会把 A 的正文提交给 B（版本指纹是内容哈希、不绑定章节身份，两章基准相同也挡不住）。
// 每个章节的冲突/失败只提示一次（自动保存每 3 秒一次，重复弹窗会刷屏）
const notifiedConflicts = new Set<string>()
const notifiedFailures = new Set<string>()

const autosave = useChapterAutosave<{ title: string }>({
  delay: 3000,
  save: (job) => chapterStore.saveContent(
    job.target.projectId,
    job.target.chapterNumber,
    job.content,
    job.meta?.title,
    { chapterId: job.target.chapterId },
  ),
  onSaved: (job) => {
    // 迟到响应不改当前基线：A 的保存成功回调不能把 B 的"已保存"标记改掉
    const currentId = (chapterStore.currentChapter as any)?.chapter_id
    if (currentId && currentId !== job.target.chapterId) return
    autoSaveLastContent.value = job.content
    autoSaveLastTime.value = new Date().toISOString()
    notifiedFailures.delete(job.target.chapterId)
  },
  onConflict: (job) => {
    // 409：这一章在编辑期间被 AI 改过，或章号已经指向别的章，**这次保存没有写进去**。
    // 草稿由队列保留（autosave.failed()），切章时会被拦下来问用户怎么处理。
    if (notifiedConflicts.has(job.target.chapterId)) return
    notifiedConflicts.add(job.target.chapterId)
    ElMessage.warning({
      message: '这一章刚被 AI 改过，这次保存没有写入（对方的内容没有被覆盖）。改动先留在编辑器里，请重新加载后再保存。',
      duration: 0,
      showClose: true,
    })
  },
  onError: (job, error) => {
    // 其它失败也不能静默吞掉（原实现是 catch {}）：提示一次，草稿仍留在队列里
    if (notifiedFailures.has(job.target.chapterId)) return
    notifiedFailures.add(job.target.chapterId)
    ElMessage.error({
      message: `保存失败（改动还在编辑器里）：${error?.message || '未知错误'}`,
      duration: 0,
      showClose: true,
    })
  },
})

function scheduleSave(contentText: string) {
  // 目标必须来自**同一个章节快照**：加载新章期间 currentChapter 还是 A、
  // 而 currentChapterNum 已经被路由改成 B，混用就会拼出"B 的章号 + A 的 ID"。
  const chapter = chapterStore.currentChapter as any
  const chapterId = chapter?.chapter_id || ''
  const chapterNumber = chapter?.chapter_number || 0
  if (!projectId.value || !chapterId || !chapterNumber) return
  const target = { projectId: chapter.project_id || projectId.value, chapterId, chapterNumber }
  if (contentText === autoSaveLastContent.value && !autosave.isSaving(target)) {
    // 改回原文（输入 Y 后又改回 X）：排队里的 Y 已经不该写了，
    // 否则界面显示 X、磁盘存的是 Y。注意只丢"待发送"的那笔，
    // 已经发出去的请求不能取消：有在途请求时，恢复原文也必须排队保存。
    autosave.cancel(target)
    return
  }
  autosave.schedule({
    target,
    content: contentText,
    meta: { title: chapterTitle.value },
  })
}

/** 立刻执行待保存任务（切章/离开页面前必须调用，否则最后一笔编辑会被丢掉） */
function flushPendingSave() {
  return autosave.flush()
}

/**
 * 切章/离开前的最后一道闸：把待保存的正文写下去；**写不成功就不放行**，
 * 由用户选择"留在本页保留草稿"还是"放弃改动离开"。
 * 返回 true = 允许离开。
 */
async function confirmLeaveWithUnsaved(): Promise<boolean> {
  const result = await flushPendingSave()
  const dirty = !result.ok || autosave.hasUnsaved() || editorContent.value !== autoSaveLastContent.value
  if (!dirty) return true
  const detail = !result.ok
    ? (result.conflict
        ? '这一章刚被 AI 或另一个会话改过，你的改动没有保存成功（对方的内容没有被覆盖）。'
        : `保存失败：${result.error?.message || '未知错误'}。`)
    : ''
  try {
    await ElMessageBox.confirm(
      `${detail}现在离开会丢掉这些改动。`,
      '有未保存的改动',
      {
        confirmButtonText: '留在本页（保留草稿）',
        cancelButtonText: '放弃改动并离开',
        type: 'warning',
        distinguishCancelAndClose: true,
      },
    )
    return false // 用户选择留在本页
  } catch (action) {
    // distinguishCancelAndClose 下：'cancel' = 明确点了"放弃改动并离开"，
    // 'close' = 右上角 X / Esc。**关闭弹窗不等于放弃**——关闭时必须留在本页、
    // 草稿继续保留，否则用户以为"再想想"，实际已经把改动丢了。
    if (action === 'cancel') {
      autosave.cancel()
      autosave.discardFailed()
      return true
    }
    return false
  }
}

watch(editorContent, (newVal) => {
  if (undoDebounce) clearTimeout(undoDebounce)
  undoDebounce = setTimeout(() => {
    if (newVal !== lastPushedContent) {
      undoRedo.pushState()
      lastPushedContent = newVal
    }
  }, 1000)
  if (genState.value?.status === 'generating') return
  scheduleSave(newVal)
})

const wordCount = computed(() => countWords(editorContent.value || ''))

const reviewScore = computed(() => {
  if (!reviewStore.reviewResult?.overall_score) return 0
  return Math.round(reviewStore.reviewResult.overall_score * 100)
})

const reviewScoreColor = computed(() => {
  if (reviewScore.value >= 80) return 'var(--sc-success)'
  if (reviewScore.value >= 60) return 'var(--sc-warning)'
  return 'var(--sc-danger)'
})

const statusLabel = computed(() => {
  const map: Record<string, string> = { draft: '草稿', writing: '写作中', completed: '已完成', reviewed: '已审查' }
  return map[chapterStore.currentChapter?.status || ''] || '未知'
})

function formatSaveTime(dateLike: string | null): string {
  if (!dateLike) return ''
  try {
    const d = new Date(dateLike)
    return isNaN(d.getTime()) ? dateLike : d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  } catch { return dateLike }
}

/**
 * AI 续写：把当前正文当作前缀让模型接着写，结果追加到末尾。
 * 与"AI 生成"的区别：不重建上下文、不覆盖正文，只是把卡住的地方接上，随时可撤销。
 */
async function handleContinue() {
  const prefix = editorContent.value
  if (!prefix.trim()) {
    ElMessage.info('先写一段开头，AI 才知道往哪接')
    return
  }
  // 把"这次续写属于哪一章、基于哪份正文"钉下来，返回时用来校验
  const prefixSnapshot = prefix
  const requestTarget = {
    projectId: projectId.value,
    chapterId: (chapterStore.currentChapter as any)?.chapter_id || '',
  }
  isContinuing.value = true
  try {
    const res = await writingAssistApi.continueWriting({
      prefix,
      max_tokens: 500,
      project_id: projectId.value,
      use_context: continueUseContext.value,
    })
    const continuation = res?.data?.continuation?.trim()
    if (!continuation) {
      ElMessage.warning('AI 没有返回内容，请再试一次')
      return
    }
    // 返回时必须校验**目标与编辑基准**：请求期间可能已经切章、或者用户又改了正文。
    // 旧实现直接写 editorContent，于是 A 的续文会落进 B，或者把请求期间新输入的字覆盖掉。
    const currentId = (chapterStore.currentChapter as any)?.chapter_id || ''
    if (requestTarget.projectId !== projectId.value || requestTarget.chapterId !== currentId) {
      // 不写错章：留成候选，回到那一章时问用户（旧实现直接糊进当前编辑器）
      stashContinuation(requestTarget.chapterId, continuation)
      ElMessage.warning('续写结果属于发起时的那一章（期间已切换章节）：已留作候选，回到那一章会问你要不要追加')
      return
    }
    if (editorContent.value !== prefixSnapshot) {
      // 请求期间用户又改了正文：不覆盖他的字，同样留成候选
      stashContinuation(requestTarget.chapterId, continuation)
      ElMessage.warning('续写期间你又改了正文，为避免覆盖你的改动，结果已留作候选（可在本章工具栏重新触发或再进来时追加）')
      return
    }
    editorContent.value = `${prefix.replace(/\s+$/, '')}\n\n${continuation}`
    ElMessage.success(
      continueUseContext.value ? '已按设定续写，记得检查是否符合你的构思' : '已续写（未带设定，请重点核对人名与规则）'
    )
  } catch (e: any) {
    ElMessage.error('续写失败：' + (e?.message || e))
  } finally {
    isContinuing.value = false
  }
}

async function init() {
  const pid = projectId.value
  if (!pid) return
  try {
    await projectStore.fetchProject(pid)
    await chapterStore.fetchChapters(pid)
    await entityStore.fetchEntities(pid)
    const chapters = chapterStore.chapters
    currentChapterNum.value = routeChapterNum.value > 0 ? routeChapterNum.value : chapters[0]?.chapter_number || 0
    if (currentChapterNum.value > 0) await loadChapter(currentChapterNum.value)
  } catch (e: any) {
    ElMessage.error('初始化失败: ' + e.message)
  }
}

async function loadChapter(num: number, refreshId?: string) {
  const seq = ++loadSeq   // 迟到的加载响应不许覆盖新章（快速切 B、C，B 后返回）
  try {
    const loaded = await chapterStore.fetchChapter(projectId.value, num, chapter => {
      if (seq !== loadSeq) return false
      if (refreshId && (chapter.chapter_id !== refreshId || hasUnsavedChanges.value || autosave.hasUnsaved())) {
        ElMessage.warning('编辑内容或目标已变化，保留当前草稿，请重新加载对比生成稿')
        return false
      }
      return true
    })
    if (seq !== loadSeq || !loaded) return
    editorContent.value = chapterStore.content || ''
    chapterTitle.value = chapterStore.currentChapter?.title || ''
    autoSaveLastContent.value = chapterStore.content || ''
    // 撤销栈按章隔离：不清空的话，切到 B 后一路撤销能把 A 的正文撤进 B 再存成 B
    undoRedo.reset()
    lastPushedContent = ''
    reviewStore.fetchReview(projectId.value, num).catch(() => {})
    // 这一章还留着上次套用不了的续写候选 → 问一次要不要追加
    const loadedId = (chapterStore.currentChapter as any)?.chapter_id || ''
    if (loadedId) void offerStashedContinuation(loadedId)
  } catch (e: any) {
    if (seq !== loadSeq) return
    // 章节不存在 → 自动创建占位
    if (!refreshId && e?.status === 404) {
      try {
        await chapterStore.createChapter(projectId.value, { chapter_number: num, title: `第 ${num} 章` })
        // 建完必须把这一章**读回来**：否则 currentChapter 还停在上一个章，
        // 用户在这个"第 B 章"界面上输入时，自动保存会拿到上一章的章号与 ID
        // （后端身份校验也拦不住——章号与 ID 自洽，只是属于别的一章）。
        await chapterStore.fetchChapter(projectId.value, num)
        if (seq !== loadSeq) return
        editorContent.value = chapterStore.content || ''
        chapterTitle.value = chapterStore.currentChapter?.title || `第 ${num} 章`
        autoSaveLastContent.value = chapterStore.content || ''
        undoRedo.reset()
        lastPushedContent = ''
      } catch {}
      return
    }
    ElMessage.error('加载章节失败: ' + e.message)
  }
}

function handleChapterSelect(num: number) {
  if (num === currentChapterNum.value) return
  // 提示后台生成状态
  const prevState = getState(projectId.value, num)
  if (prevState.status === 'generating') {
    ElMessage.info(`第 ${num} 章正在生成中，切换后可继续查看进度`)
  }
  // 只改路由：真正切章交给下面的 watch，**必须等路由守卫放行之后**。
  // 旧实现在这里先改 currentChapterNum 再 loadChapter，守卫一旦拦下（有未保存改动），
  // 就会出现"路由还在第 1 章、编辑器已经是第 2 章"的分裂状态。
  router.push(`/project/${projectId.value}/write/${num}`)
}

// 路由是切章的**唯一入口**：守卫放行 → 参数变化 → 加载对应章节。
// key 里同时带**项目**和章号：同章号切项目（/project/A/write/1 → /project/B/write/1）
// 也必须重新加载，否则会继续显示上一个项目的这一章、并把它写回上一个项目。
const routeChapterKey = computed(() => `${projectId.value}:${routeChapterNum.value}`)
watch(routeChapterKey, () => {
  const n = routeChapterNum.value
  if (!n) return
  currentChapterNum.value = n
  void loadChapter(n)
})

let loadSeq = 0

async function handleManualSave() {
  if (!currentChapterNum.value) return
  const chapter = chapterStore.currentChapter as any
  const chapterId = chapter?.chapter_id || ''
  const chapterNumber = chapter?.chapter_number || 0
  if (!chapterId || !chapterNumber) return
  manualSaving.value = true
  // 手动保存也走同一条队列：与进行中的写入串行（不会自撞 409）、失败保留草稿，
  // 而且"已保存"基线用的是**本次发送的快照**，不是响应回来时的编辑器内容。
  autosave.schedule({
    target: { projectId: projectId.value, chapterId, chapterNumber },
    content: editorContent.value,
    meta: { title: chapterTitle.value },
  })
  const result = await autosave.flush()
  manualSaving.value = false
  if (result.ok) {
    ElMessage.success('保存成功')
  } else if (result.conflict) {
    ElMessage.error({
      message: '这一章刚被 AI 或另一个会话改过，本次保存没有写入。请重新加载这一章，对比确认后再保存。',
      duration: 0,
      showClose: true,
    })
  } else {
    ElMessage.error('保存失败: ' + (result.error?.message || '未知错误'))
  }
}

// ── 回收站：删除只删记录，正文与版本都还在，所以删错能恢复 ──
const showRecycleBin = ref(false)
const recycleLoading = ref(false)
const deletedChapters = ref<any[]>([])

async function openRecycleBin() {
  showRecycleBin.value = true
  recycleLoading.value = true
  try {
    const res: any = await chapterApi.listDeleted(projectId.value)
    deletedChapters.value = res?.data?.chapters || res?.chapters || []
  } catch (e: any) {
    ElMessage.error('读取回收站失败：' + (e?.message || '未知错误'))
    deletedChapters.value = []
  } finally {
    recycleLoading.value = false
  }
}

async function handleRestore(row: any) {
  try {
    const res: any = await chapterApi.restore(projectId.value, { chapter_id: row.chapter_id })
    const data = res?.data || res
    showRecycleBin.value = false
    ElMessage.success(`已恢复为第 ${data.chapter_number} 章（内容取自它的最新版本）`)
    await chapterStore.fetchChapters(projectId.value)
    // 路由是切章的唯一入口：章号不同就跳过去（watch 会加载），相同就手动加载
    if (routeChapterNum.value === data.chapter_number) {
      await loadChapter(data.chapter_number)
    } else {
      void router.push(`/project/${projectId.value}/write/${data.chapter_number}`)
    }
  } catch (e: any) {
    ElMessage.error('恢复失败：' + (e?.message || '未知错误'))
  }
}

async function handleAddChapter() {
  const nextNum = chapterStore.chapters.length > 0
    ? Math.max(...chapterStore.chapters.map(c => c.chapter_number)) + 1 : 1
  try {
    await chapterStore.createChapter(projectId.value, { chapter_number: nextNum, title: newChapterTitle.value || `第 ${nextNum} 章` })
    showAddChapterDialog.value = false
    newChapterTitle.value = ''
    ElMessage.success('章节已添加')
    handleChapterSelect(nextNum)
  } catch (e: any) {
    ElMessage.error('添加失败: ' + e.message)
  }
}

async function handleReview() {
  if (!currentChapterNum.value) return
  track('chapter_review', { chapter: currentChapterNum.value })
  try {
    await reviewStore.reviewChapter(projectId.value, currentChapterNum.value, { content: chapterStore.content, context: '' })
    ElMessage.success('审查完成')
  } catch (e: any) {
    ElMessage.error('审查失败: ' + e.message)
  }
}

function openPreGenDialog() {
  userInstruction.value = ''
  showPreGenDialog.value = true
}

async function handleGenerate() {
  showPreGenDialog.value = false
  const genChapterNum = currentChapterNum.value
  const genProject = projectId.value
  const genId = chapterStore.currentChapterId
  const genSession = loadSeq
  const isGenerationTarget = () => genSession === loadSeq && projectId.value === genProject
    && currentChapterNum.value === genChapterNum && chapterStore.currentChapterId === genId
  const chapter = chapterStore.currentChapter
  if (!genId || chapter?.chapter_number !== genChapterNum
      || (chapter.project_id && chapter.project_id !== genProject)) {
    ElMessage.warning('请等待目标章节加载完成')
    return
  }
  agentCalls.value = []
  track('chapter_generate', { chapter: genChapterNum })

  await startGeneration(
    projectId.value,
    genChapterNum,
    `第 ${genChapterNum} 章`,
    {
      url: `/api/v1/projects/${projectId.value}/chapters/generate/stream`,
      body: {
        project_id: projectId.value,
        chapter_number: genChapterNum,
        chapter_id: genId,
        user_instruction: userInstruction.value,
        // 已有正文时后端要求带基准（整章重新生成会覆盖它）：
        // 过期/缺失会被 409 拒绝，提示重新加载后再生成，绝不静默覆盖新稿
        ...(chapterStore.baseRevision ? { expected_revision: chapterStore.baseRevision } : {}),
      },
      onEvent: (eventType, data) => {
        if (!isGenerationTarget()) return eventType === 'result' || eventType === 'post_processing'
        if (eventType === 'post_processing') {
          agentCalls.value.push({
            tool_name: (data as any).tool || '章节后处理',
            permission: 'auto',
            status: 'running',
            result: typeof data === 'string' ? data : JSON.stringify(data),
          })
          return true
        }
        if (eventType === 'result') {
          const failed = Array.isArray((data as any)?.failed_components)
            ? (data as any).failed_components as string[]
            : []
          const failures: Array<{ component: string; message?: string; hint?: string }> =
            Array.isArray((data as any)?.failures) ? (data as any).failures : []
          // 用 failure.message 里的真实错误原文，而不是只说"部分失败"——否则用户无从判断原因
          const details = failures
            .map(f => `${f.component}: ${f.message || '未知错误'}`)
            .join('；')
          const running = agentCalls.value.find(call => call.status === 'running')
          if (running) {
            running.status = failed.length ? 'error' : 'done'
            running.result = failed.length
              ? `部分失败：${details || failed.join('、')}${failures[0]?.hint ? `（${failures[0].hint}）` : ''}`
              : '数据提取、关系分析、质量审查和 Lint 已完成'
          }
          if (failed.length) {
            ElMessage.warning({
              message: `章节已保存，但后处理部分失败：${details || failed.join('、')}`,
              duration: 8000,
            })
          }
          // result 不是终止事件，继续等待 done，确保正文完成回调正常执行
          return true
        }
        return false
      },
      onDone: async (_result, fullText) => {
        // **不再回写生成稿**：后端流式生成时已经保存了这一稿（chapter_stream_routes），
        // 前端再 PUT 一次会先读到别人的新 revision、再拿旧稿去覆盖它（Codex 2026-09 P1）。
        if (!isGenerationTarget() || (_result?.chapter_id && _result.chapter_id !== genId)) return
        await chapterStore.fetchChapters(genProject)
        if (!isGenerationTarget() || !fullText) return
        if (editorContent.value !== autoSaveLastContent.value) {
          // 生成期间用户也在改：**保留用户的字**，不动基线（保存时会走版本冲突流程）
          ElMessage.warning(
            '章节已生成并保存，但你在生成期间也改过正文：这里保留的是你的改动。' +
            '保存时若提示版本冲突，请先重新加载对比，避免覆盖生成稿。',
          )
          return
        }
        // 关键：把**基准**刷回来。不刷新的话，下一笔自动保存拿着生成前的 revision，
        // 会被判"版本过期"（明明是本页刚生成的稿子）。
        await loadChapter(genChapterNum, genId)
      },
    },
  )
}

onBeforeUnmount(() => {
  ++loadSeq
  if (undoDebounce) clearTimeout(undoDebounce)
})
onMounted(init)

// 切章（同路由换参数）与离开页面：先写待保存的正文，**写不成功就拦下来问用户**。
// 必须在路由参数变化之前拦：那时 currentChapter 还是原来那一章，目标才钉得准。
// 注意不能因为"项目也变了"就放行（旧写法是 `to.params.id !== from.params.id` 直接 return true）：
// 同章号切项目同样要过保存检查，否则旧项目的正文可能还在编辑器里、也可能继续写回旧项目。
onBeforeRouteUpdate(async () => await confirmLeaveWithUnsaved())
onBeforeRouteLeave(async () => await confirmLeaveWithUnsaved())
// 注意：不在这里 disconnect，生成由 useGeneration 全局管理，页面切换不中断
</script>

<style scoped>
.writing-page {
  display: flex;
  height: 100%;
}

/* 左侧栏 */
.ww-sidebar {
  width: 220px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
}

.ww-sidebar-footer {
  padding: var(--sc-space-xs) var(--sc-space-md);
  border-top: 1px solid var(--sc-border);
  background: var(--sc-bg-elevated);
}

/* 中间 */
.ww-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
}

.ww-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sc-space-sm) var(--sc-space-lg);
  border-bottom: 1px solid var(--sc-border);
  flex-shrink: 0;
}

.toolbar-left { display: flex; align-items: center; gap: var(--sc-space-xs); }
.toolbar-center { display: flex; align-items: center; gap: var(--sc-space-xs); }
.toolbar-right { display: flex; gap: var(--sc-space-xs); align-items: center; }

.continue-option { margin-right: 2px; }

.save-time {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.chapter-label {
  font-weight: 600;
  color: var(--sc-text-primary);
}

.word-count {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
}

.chapter-name {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.ww-thinking {
  padding: var(--sc-space-xs) var(--sc-space-lg);
  flex-shrink: 0;
}

.ww-editor {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.ww-stream {
  padding: var(--sc-space-md) var(--sc-space-lg);
  border-top: 1px solid var(--sc-border);
  background: var(--sc-bg-hover);
  max-height: 200px;
  overflow-y: auto;
  flex-shrink: 0;
}

/* 底部面板 */
.ww-bottom {
  border-top: 1px solid var(--sc-border);
  flex-shrink: 0;
  max-height: 220px;
  overflow-y: auto;
}

.bottom-tabs {
  padding: 0 var(--sc-space-md);
}

.info-grid {
  display: flex;
  gap: var(--sc-space-lg);
  padding: var(--sc-space-sm) 0;
  flex-wrap: wrap;
}

.info-item {
  display: flex;
  gap: var(--sc-space-xs);
  align-items: center;
  font-size: var(--sc-font-size-caption);
}

.info-label {
  color: var(--sc-text-disabled);
  min-width: 36px;
}

.info-value {
  color: var(--sc-text-secondary);
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 审查 */
.review-info {
  padding: var(--sc-space-sm) 0;
}

.review-score {
  display: flex;
  align-items: center;
  gap: var(--sc-space-md);
  margin-bottom: var(--sc-space-sm);
}

.review-dim {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  margin-bottom: var(--sc-space-xs);
}

.dim-label {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  min-width: 50px;
}

.dim-score {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.review-empty {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  padding: var(--sc-space-sm) 0;
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
}

.pre-gen-info {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
  margin-bottom: var(--sc-space-sm);
}

.pre-gen-form {
  margin-top: var(--sc-space-sm);
}
</style>
