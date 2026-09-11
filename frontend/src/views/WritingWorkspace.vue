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
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useDebounceFn } from '@vueuse/core'
import { useChapterStore } from '@/stores/chapter'
import { useProjectStore } from '@/stores/project'
import { useReviewStore } from '@/stores/review'
import { useEntityStore } from '@/stores/entity'
import { useGeneration } from '@/composables/useGeneration'
import { writingAssistApi } from '@/api/writingAssist'
import { useUndoRedo } from '@/composables/useUndoRedo'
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

// debounce 自动保存
const debouncedAutoSave = useDebounceFn(async (val: string) => {
  if (!currentChapterNum.value || !val || genState.value?.status === 'generating') return
  try {
    await chapterStore.saveContent(projectId.value, currentChapterNum.value, val, chapterTitle.value)
    autoSaveLastContent.value = val
    autoSaveLastTime.value = new Date().toISOString()
  } catch {}
}, 3000)

watch(editorContent, (newVal) => {
  if (undoDebounce) clearTimeout(undoDebounce)
  undoDebounce = setTimeout(() => {
    if (newVal !== lastPushedContent) {
      undoRedo.pushState()
      lastPushedContent = newVal
    }
  }, 1000)
  debouncedAutoSave(newVal)
})

const wordCount = computed(() => {
  const text = editorContent.value || ''
  return (text.match(/[一-鿿]/g) || []).length + (text.match(/[a-zA-Z]+/g) || []).length
})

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

async function loadChapter(num: number) {
  try {
    await chapterStore.fetchChapter(projectId.value, num)
    editorContent.value = chapterStore.content || ''
    chapterTitle.value = chapterStore.currentChapter?.title || ''
    autoSaveLastContent.value = chapterStore.content || ''
    reviewStore.fetchReview(projectId.value, num).catch(() => {})
  } catch (e: any) {
    // 章节不存在 → 自动创建占位
    if (e?.message?.includes('不存在')) {
      try {
        await chapterStore.createChapter(projectId.value, { chapter_number: num, title: `第 ${num} 章` })
        editorContent.value = ''
        chapterTitle.value = `第 ${num} 章`
        autoSaveLastContent.value = ''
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
  currentChapterNum.value = num
  router.push(`/project/${projectId.value}/write/${num}`)
  loadChapter(num)
}

async function handleManualSave() {
  if (!currentChapterNum.value) return
  manualSaving.value = true
  try {
    await chapterStore.saveContent(projectId.value, currentChapterNum.value, editorContent.value, chapterTitle.value)
    autoSaveLastContent.value = editorContent.value
    autoSaveLastTime.value = new Date().toISOString()
    ElMessage.success('保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败: ' + e.message)
  } finally {
    manualSaving.value = false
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
        user_instruction: userInstruction.value,
      },
      onEvent: (eventType, data) => {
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
        if (currentChapterNum.value === genChapterNum && fullText) {
          editorContent.value = fullText
          autoSaveLastContent.value = fullText
        }
        if (fullText) {
          await chapterStore.saveContent(projectId.value, genChapterNum, fullText, undefined)
        }
        await chapterStore.fetchChapters(projectId.value)
      },
    },
  )
}

onMounted(init)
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
