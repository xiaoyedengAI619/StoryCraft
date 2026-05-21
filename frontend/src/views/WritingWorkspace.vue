<template>
  <div class="writing-workspace">
    <!-- 左侧边栏：章节列表 -->
    <ChapterSidebar
      :chapters="chapterStore.chapters"
      :currentChapterNum="currentChapterNum"
      @select="handleChapterSelect"
      @reorder="handleReorder"
      @addChapter="showAddChapterDialog = true"
    />

    <!-- 中央编辑区 -->
    <div class="editor-area">
      <!-- 工具栏 -->
      <div class="toolbar">
        <div class="toolbar-left">
          <el-button
            :type="hasUnsavedChanges ? 'primary' : 'default'"
            size="small"
            :loading="autoSave.saving"
            @click="handleManualSave"
            :icon="'Upload'"
          >
            <template v-if="autoSave.saving">保存中...</template>
            <template v-else-if="hasUnsavedChanges">保存 *</template>
            <template v-else>已保存</template>
          </el-button>
          <span v-if="autoSave.lastSaved" class="save-time">
            {{ formatSaveTime(autoSave.lastSaved as any) }}
          </span>
        </div>

        <div class="toolbar-center">
          <span class="chapter-label">
            {{ currentChapterNum > 0 ? `第 ${currentChapterNum} 章` : '未选择章节' }}
          </span>
          <span v-if="wordCount > 0" class="word-count">
            {{ wordCount.toLocaleString() }} 字
          </span>
        </div>

        <div class="toolbar-right">
          <el-button
            type="primary"
            size="small"
            :loading="chapterStore.generating"
            :disabled="!currentChapterNum || chapterStore.generating"
            @click="openPreGenDialog"
            :icon="'MagicStick'"
          >
            {{ chapterStore.generating ? '生成中...' : 'AI 生成' }}
          </el-button>
          <el-button
            size="small"
            :icon="briefPanelVisible ? 'ArrowRight' : 'ArrowLeft'"
            @click="toggleBriefPanel"
            :title="briefPanelVisible ? '收起简报面板' : '展开简报面板'"
          >
          </el-button>
        </div>
      </div>

      <!-- 编辑器 -->
      <div class="editor-container">
        <MarkdownEditor
          v-model="editorContent"
        />
      </div>

      <!-- 生成流式展示 -->
      <div v-if="chapterStore.generating && streamingText" class="streaming-overlay">
        <SseStreamRenderer
          :text="streamingText"
          :isStreaming="chapterStore.generating"
        />
      </div>

      <!-- 底部标签页：审查/问题/实体 -->
      <div class="bottom-panel">
        <el-tabs v-model="bottomTab" class="bottom-tabs">
          <el-tab-pane label="内容" name="content">
            <div class="bottom-panel-body" v-if="chapterStore.currentChapter">
              <div class="info-row">
                <span class="info-label">标题</span>
                <el-input
                  v-model="chapterTitle"
                  size="small"
                  placeholder="章节标题"
                  @blur="handleTitleChange"
                />
              </div>
              <div class="info-row">
                <span class="info-label">字数</span>
                <span>{{ wordCount.toLocaleString() }} 字</span>
              </div>
              <div class="info-row">
                <span class="info-label">状态</span>
                <el-tag size="small">{{ statusLabel }}</el-tag>
              </div>
              <div class="info-row" v-if="chapterStore.currentChapter.user_instruction">
                <span class="info-label">用户指令</span>
                <span class="info-value">{{ chapterStore.currentChapter.user_instruction }}</span>
              </div>
            </div>
            <div v-else class="bottom-empty">未选择章节</div>
          </el-tab-pane>

          <el-tab-pane label="审查" name="review">
            <div class="bottom-panel-body" v-if="reviewStore.reviewResult">
              <div class="review-overall">
                <span class="review-score-label">综合评分</span>
                <el-progress
                  :percentage="reviewScore"
                  :color="reviewScoreColor"
                  :stroke-width="8"
                />
              </div>
              <div
                v-for="dim in reviewStore.reviewResult.dimensions"
                :key="dim.name"
                class="review-dimension"
              >
                <span class="dim-label">{{ dim.label }}</span>
                <span class="dim-score">{{ dim.score }}/{{ dim.max_score }}</span>
              </div>
              <el-button
                size="small"
                text
                type="primary"
                :loading="reviewStore.reviewing"
                @click="handleReview"
              >
                重新审查
              </el-button>
            </div>
            <div class="bottom-empty" v-else-if="!reviewStore.loading">
              <el-button size="small" text @click="handleReview" :loading="reviewStore.reviewing">
                开始审查
              </el-button>
            </div>
            <div v-else class="bottom-empty" v-loading="true"></div>
          </el-tab-pane>

          <el-tab-pane label="问题" name="issues">
            <div class="bottom-panel-body" v-if="reviewStore.reviewResult?.issues?.length">
              <div
                v-for="issue in reviewStore.reviewResult.issues"
                :key="issue.issue_id"
                class="issue-item"
              >
                <el-tag
                  :type="issue.type === 'error' ? 'danger' : issue.type === 'warning' ? 'warning' : 'info'"
                  size="small"
                  class="issue-tag"
                >
                  {{ issue.type === 'error' ? '错误' : issue.type === 'warning' ? '警告' : '建议' }}
                </el-tag>
                <span class="issue-desc">{{ issue.description }}</span>
              </div>
            </div>
            <div class="bottom-empty" v-else-if="reviewStore.reviewResult">
              无问题
            </div>
            <div class="bottom-empty" v-else>请先执行审查</div>
          </el-tab-pane>

          <el-tab-pane label="实体" name="entities">
            <div class="bottom-panel-body" v-if="entityStore.entities.length > 0">
              <div class="entity-list-compact">
                <div
                  v-for="entity in entityStore.entities.slice(0, 20)"
                  :key="entity.entity_id"
                  class="entity-chip"
                >
                  <el-tag :type="entityTypeColor(entity.type)" size="small">
                    {{ entity.name }}
                  </el-tag>
                </div>
              </div>
              <div v-if="entityStore.entities.length > 20" class="entity-more">
                还有 {{ entityStore.entities.length - 20 }} 个实体...
              </div>
            </div>
            <div class="bottom-empty" v-else-if="!entityStore.loading">
              暂无实体
            </div>
            <div v-else class="bottom-empty" v-loading="true"></div>
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>

    <!-- 右侧简报面板 -->
    <BriefPanel
      :brief="chapterStore.brief"
      :visible="briefPanelVisible"
      @hide="briefPanelVisible = false"
    />

    <!-- 生成前置面板 -->
    <el-dialog
      v-model="showPreGenDialog"
      title="AI 生成设置"
      width="520px"
      :close-on-click-modal="false"
    >
      <div class="pre-gen-form">
        <div class="pre-gen-info">
          <el-icon :size="16"><InfoFilled /></el-icon>
          <span>将为第 {{ currentChapterNum }} 章生成内容</span>
        </div>
        <el-form label-position="top">
          <el-form-item label="用户指令（可选）">
            <el-input
              v-model="userInstruction"
              type="textarea"
              :rows="4"
              :placeholder="'给 AI 的额外指令，例如：这一章要有战斗场面，突出主角的成长...'"
              maxlength="500"
              show-word-limit
            />
          </el-form-item>
        </el-form>
      </div>
      <template #footer>
        <el-button @click="showPreGenDialog = false">取消</el-button>
        <el-button type="primary" @click="handleGenerate" :loading="chapterStore.generating">
          开始生成
        </el-button>
      </template>
    </el-dialog>

    <!-- 添加章节对话框 -->
    <el-dialog
      v-model="showAddChapterDialog"
      title="添加章节"
      width="400px"
    >
      <el-form label-position="top">
        <el-form-item label="章节标题">
          <el-input v-model="newChapterTitle" placeholder="可选" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showAddChapterDialog = false">取消</el-button>
        <el-button type="primary" @click="handleAddChapter" :loading="chapterStore.loading">
          添加
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { Chapter, WritingBrief } from '@/types'
import { useChapterStore } from '@/stores/chapter'
import { useProjectStore } from '@/stores/project'
import { useReviewStore } from '@/stores/review'
import { useEntityStore } from '@/stores/entity'
import { useSSE } from '@/composables/useSSE'
import { useAutoSave } from '@/composables/useAutoSave'
import ChapterSidebar from '@/components/writing/ChapterSidebar.vue'
import MarkdownEditor from '@/components/writing/MarkdownEditor.vue'
import BriefPanel from '@/components/writing/BriefPanel.vue'
import SseStreamRenderer from '@/components/writing/SseStreamRenderer.vue'

const route = useRoute()
const router = useRouter()

const chapterStore = useChapterStore()
const projectStore = useProjectStore()
const reviewStore = useReviewStore()
const entityStore = useEntityStore()
const { connect, disconnect } = useSSE()

// 路由参数
const projectId = computed(() => route.params.id as string)
const routeChapterNum = computed(() => {
  const num = route.params.chapterNum
  return num ? parseInt(num as string, 10) : 0
})

// 当前章节号
const currentChapterNum = ref<number>(0)
const editorContent = ref('')
const chapterTitle = ref('')

// UI 状态
const briefPanelVisible = ref(true)
const showPreGenDialog = ref(false)
const showAddChapterDialog = ref(false)
const userInstruction = ref('')
const streamingText = ref('')
const bottomTab = ref('content')
const newChapterTitle = ref('')

// 自动保存
const autoSave = useAutoSave(
  () => editorContent.value,
  async (content: string) => {
    if (!currentChapterNum.value) return
    await chapterStore.saveContent(projectId.value, currentChapterNum.value, content, chapterTitle.value)
  },
  3000,
)

const hasUnsavedChanges = computed(() => {
  return editorContent.value !== chapterStore.savedContent
})

// 字数统计
const wordCount = computed(() => {
  const text = editorContent.value || ''
  // 中文字符 + 英文单词
  const chineseChars = (text.match(/[\u4e00-\u9fff]/g) || []).length
  const englishWords = (text.match(/[a-zA-Z]+/g) || []).length
  return chineseChars + englishWords
})

// 审查评分
const reviewScore = computed(() => {
  if (!reviewStore.reviewResult?.overall_score) return 0
  return Math.round(reviewStore.reviewResult.overall_score * 100)
})

const reviewScoreColor = computed(() => {
  const s = reviewScore.value
  if (s >= 80) return 'var(--sc-success)'
  if (s >= 60) return 'var(--sc-warning)'
  return 'var(--sc-danger)'
})

const statusLabel = computed(() => {
  const status = chapterStore.currentChapter?.status
  const map: Record<string, string> = {
    draft: '草稿',
    writing: '写作中',
    completed: '已完成',
    reviewed: '已审查',
  }
  return map[status || ''] || status || '未知'
})

function entityTypeColor(type: string) {
  const map: Record<string, '' | 'primary' | 'success' | 'warning' | 'danger' | 'info'> = {
    character: 'primary',
    location: 'success',
    item: 'warning',
    faction: 'danger',
  }
  return map[type] || 'info'
}

function formatSaveTime(dateLike: string | null): string {
  if (!dateLike) return ''
  try {
    const d = new Date(dateLike)
    if (isNaN(d.getTime())) return dateLike
    return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  } catch {
    return dateLike
  }
}

// 初始化
async function init() {
  const pid = projectId.value
  if (!pid) return

  try {
    await projectStore.fetchProject(pid)
    await chapterStore.fetchChapters(pid)
    await entityStore.fetchEntities(pid)

    const chapters = chapterStore.chapters
    if (routeChapterNum.value > 0) {
      currentChapterNum.value = routeChapterNum.value
    } else if (chapters.length > 0) {
      currentChapterNum.value = chapters[0].chapter_number
    }

    if (currentChapterNum.value > 0) {
      await loadChapter(currentChapterNum.value)
    }
  } catch (e: any) {
    ElMessage.error('初始化失败: ' + e.message)
  }
}

async function loadChapter(chapterNum: number) {
  try {
    await chapterStore.fetchChapter(projectId.value, chapterNum)
    editorContent.value = chapterStore.content
    chapterTitle.value = chapterStore.currentChapter?.title || ''
    autoSave.reset()

    // 加载审查
    reviewStore.fetchReview(projectId.value, chapterNum)
  } catch (e: any) {
    ElMessage.error('加载章节失败: ' + e.message)
  }
}

// 章节切换
function handleChapterSelect(chapterNum: number) {
  if (chapterNum === currentChapterNum.value) return
  currentChapterNum.value = chapterNum
  router.push(`/project/${projectId.value}/write/${chapterNum}`)
  loadChapter(chapterNum)
}

// 排序
async function handleReorder(newOrder: number[]) {
  if (!projectId.value) return
  try {
    const api = await import('@/api/chapters')
    await api.chapterApi.reorder(projectId.value, { chapter_order: newOrder })
    ElMessage.success('排序已保存')
  } catch (e: any) {
    ElMessage.error('排序失败: ' + e.message)
  }
}

// 手动保存
async function handleManualSave() {
  if (!currentChapterNum.value) return
  try {
    await chapterStore.saveContent(projectId.value, currentChapterNum.value, editorContent.value, chapterTitle.value)
    autoSave.lastSaved.value = editorContent.value
    ElMessage.success('保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败: ' + e.message)
  }
}

// 标题修改
async function handleTitleChange() {
  if (!currentChapterNum.value) return
  try {
    await chapterStore.saveContent(projectId.value, currentChapterNum.value, editorContent.value, chapterTitle.value)
  } catch {
    // 静默失败，自动保存会重试
  }
}

// 添加章节
async function handleAddChapter() {
  const nextNum = chapterStore.chapters.length > 0
    ? Math.max(...chapterStore.chapters.map(c => c.chapter_number)) + 1
    : 1

  try {
    await chapterStore.createChapter(projectId.value, {
      chapter_number: nextNum,
      title: newChapterTitle.value || `第 ${nextNum} 章`,
    })
    showAddChapterDialog.value = false
    newChapterTitle.value = ''
    ElMessage.success('章节已添加')
    handleChapterSelect(nextNum)
  } catch (e: any) {
    ElMessage.error('添加失败: ' + e.message)
  }
}

// 审查
async function handleReview() {
  if (!currentChapterNum.value) return
  try {
    await reviewStore.reviewChapter(projectId.value, currentChapterNum.value, {
      content: chapterStore.content,
      context: '',
    })
    ElMessage.success('审查完成')
  } catch (e: any) {
    ElMessage.error('审查失败: ' + e.message)
  }
}

// 简报面板开关
function toggleBriefPanel() {
  briefPanelVisible.value = !briefPanelVisible.value
}

// 前置生成面板
function openPreGenDialog() {
  userInstruction.value = ''
  showPreGenDialog.value = true
}

// 生成流程
async function handleGenerate() {
  showPreGenDialog.value = false
  chapterStore.setGenerating(true)
  streamingText.value = ''

  const project = projectStore.currentProject

  try {
    await connect({
      url: `/api/v1/projects/${projectId.value}/chapters/generate/stream`,
      method: 'POST',
      body: {
        chapter_number: currentChapterNum.value,
        genre: project?.genre || '',
        user_instruction: userInstruction.value,
        current_context: editorContent.value || undefined,
      },
      onMessage: (eventType, data) => {
        switch (eventType) {
          case 'brief':
            chapterStore.setBrief(data as WritingBrief)
            break
          case 'content':
            if (typeof data === 'string') {
              streamingText.value += data
              editorContent.value += data
            }
            break
          case 'post_processing':
            streamingText.value += '\n\n[后处理中...]\n'
            break
          case 'result':
            chapterStore.setPostResult(data)
            streamingText.value += '\n[后处理完成]\n'
            break
          case 'done':
            chapterStore.setGenerating(false)
            if (data?.word_count) {
              ElMessage.success(`生成完成，共 ${data.word_count} 字`)
            }
            break
          case 'error':
            chapterStore.setGenerating(false)
            ElMessage.error(data?.error || '生成失败')
            break
        }
      },
      onError: (err) => {
        chapterStore.setGenerating(false)
        ElMessage.error('生成连接失败: ' + err.message)
      },
      onComplete: () => {
        chapterStore.setGenerating(false)
        autoSave.trigger()
      },
    })
  } catch (e: any) {
    chapterStore.setGenerating(false)
    ElMessage.error('生成失败: ' + e.message)
  }
}

// 监听 editorContent 变化触发自动保存
watch(editorContent, () => {
  if (chapterStore.generating) return
  autoSave.trigger()
})

// 键盘快捷键 Ctrl+S
function handleKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key === 's') {
    e.preventDefault()
    handleManualSave()
  }
}

onMounted(() => {
  init()
  document.addEventListener('keydown', handleKeydown)
})

onUnmounted(() => {
  disconnect()
  document.removeEventListener('keydown', handleKeydown)
  autoSave.cancel()
})
</script>

<style scoped>
.writing-workspace {
  display: flex;
  height: 100%;
  overflow: hidden;
}

/* 中央编辑区 */
.editor-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
}

/* 工具栏 */
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--sc-space-md);
  height: 44px;
  flex-shrink: 0;
  background: var(--sc-bg-elevated);
  border-bottom: 1px solid var(--sc-border-light);
  gap: var(--sc-space-md);
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  min-width: 160px;
}

.save-time {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
  white-space: nowrap;
}

.toolbar-center {
  display: flex;
  align-items: center;
  gap: var(--sc-space-md);
}

.chapter-label {
  font-size: var(--sc-font-size-caption);
  font-weight: 600;
  color: var(--sc-text-primary);
}

.word-count {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  min-width: 160px;
  justify-content: flex-end;
}

/* 编辑器容器 */
.editor-container {
  flex: 1;
  overflow: hidden;
  position: relative;
}

.streaming-overlay {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  z-index: 10;
  pointer-events: none;
}

/* 底部面板 */
.bottom-panel {
  height: 200px;
  flex-shrink: 0;
  border-top: 1px solid var(--sc-border);
  background: var(--sc-bg-elevated);
}

.bottom-tabs {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.bottom-tabs :deep(.el-tabs__header) {
  margin: 0;
  padding: 0 var(--sc-space-md);
  border-bottom: 1px solid var(--sc-border-light);
}

.bottom-tabs :deep(.el-tabs__nav-wrap::after) {
  display: none;
}

.bottom-tabs :deep(.el-tabs__item) {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
  height: 32px;
  line-height: 32px;
}

.bottom-tabs :deep(.el-tabs__content) {
  flex: 1;
  overflow-y: auto;
  padding: 0;
}

.bottom-panel-body {
  padding: var(--sc-space-md);
  overflow-y: auto;
  max-height: 156px;
}

.bottom-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
  padding: var(--sc-space-md);
}

/* 内容信息 */
.info-row {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  margin-bottom: var(--sc-space-xs);
  font-size: var(--sc-font-size-caption);
}

.info-label {
  color: var(--sc-text-disabled);
  min-width: 60px;
  flex-shrink: 0;
}

.info-value {
  color: var(--sc-text-secondary);
  word-break: break-word;
}

/* 审查 */
.review-overall {
  margin-bottom: var(--sc-space-md);
}

.review-score-label {
  display: block;
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-disabled);
  margin-bottom: var(--sc-space-xs);
}

.review-dimension {
  display: flex;
  justify-content: space-between;
  padding: 2px 0;
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
}

.dim-label {
  color: var(--sc-text-secondary);
}

.dim-score {
  color: var(--sc-text-primary);
  font-weight: 500;
}

/* 问题列表 */
.issue-item {
  display: flex;
  align-items: flex-start;
  gap: var(--sc-space-sm);
  margin-bottom: var(--sc-space-xs);
  font-size: var(--sc-font-size-caption);
}

.issue-tag {
  flex-shrink: 0;
}

.issue-desc {
  color: var(--sc-text-secondary);
  flex: 1;
}

/* 实体列表 */
.entity-list-compact {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sc-space-xs);
}

.entity-more {
  margin-top: var(--sc-space-sm);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

/* 前置生成面板 */
.pre-gen-form {
  padding: var(--sc-space-sm) 0;
}

.pre-gen-info {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  padding: var(--sc-space-sm) var(--sc-space-md);
  background: var(--sc-primary-bg);
  border-radius: var(--sc-radius-sm);
  margin-bottom: var(--sc-space-md);
  color: var(--sc-primary-light);
  font-size: var(--sc-font-size-caption);
}
</style>
