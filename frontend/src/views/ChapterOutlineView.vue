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
            @click="handleGenerate"
          >
            {{ isGenerating ? '生成中...' : '生成章纲' }}
          </el-button>
          <el-button
            size="small"
            :loading="saving"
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
import { ref, onMounted, nextTick, watch, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useDebounceFn } from '@vueuse/core'
import { ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import { useChapterStore } from '@/stores/chapter'
import { chapterApi } from '@/api/chapters'
import { outlineToMarkdown } from '@/utils/outlineFormatter'
import { useGeneration } from '@/composables/useGeneration'
import type { TagType } from '@/types'
import { useAnalytics } from '@/composables/useAnalytics'
import { useUndoRedo } from '@/composables/useUndoRedo'
import ChapterList from '@/components/writing/ChapterList.vue'
import MarkdownRenderer from '@/components/writing/MarkdownRenderer.vue'
import AgentThinkingIndicator from '@/components/chat/AgentThinkingIndicator.vue'
import FloatingAIChat from '@/components/chat/FloatingAIChat.vue'

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string
const chapterNumFromRoute = computed(() => parseInt(route.params.chapterNum as string) || 1)
const chapterStore = useChapterStore()
const { getState, startGeneration } = useGeneration()
const { track } = useAnalytics()

const currentChapterNum = ref(1)
const viewMode = ref<'edit' | 'preview'>('preview')
const outlineContent = ref('')
const saving = ref(false)

// 全局生成状态
const genState = computed(() => getState(projectId, currentChapterNum.value))
const isGenerating = computed(() => genState.value?.status === 'generating')

// 撤销/重做
let ignoreChange = false
const undoRedo = useUndoRedo(
  () => outlineContent.value,
  (val) => { ignoreChange = true; outlineContent.value = val; nextTick(() => { ignoreChange = false }) },
)
const lastSavedContent = ref('')

// debounce 自动保存（生成中不触发）
const debouncedAutoSave = useDebounceFn(() => {
  if (outlineContent.value !== lastSavedContent.value && !isGenerating.value) {
    handleAutoSave()
  }
}, 2000)

// 监听内容变化 → 记录历史 + 自动保存
watch(outlineContent, (newVal) => {
  if (ignoreChange) return
  undoRedo.pushState()
  debouncedAutoSave()
})

async function handleAutoSave() {
  try {
    await chapterApi.save(projectId, currentChapterNum.value, {
      chapter_outline: outlineContent.value,
    })
    lastSavedContent.value = outlineContent.value
  } catch {}
}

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
    await chapterStore.fetchChapters(projectId)
  } catch {}
  currentChapterNum.value = chapterNumFromRoute.value
  loadChapterOutline()
})

watch(chapterNumFromRoute, (n) => {
  currentChapterNum.value = n
  loadChapterOutline()
})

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

async function loadChapterOutline() {
  try {
    const res = await chapterApi.get(projectId, currentChapterNum.value)
    const data = (res as any).data || res
    const raw = data?.chapter_outline || data?.outline_content
    outlineContent.value = tryParseAndFormat(raw)
  } catch {
    // 章节不存在 → 自动创建占位章节
    const ch = chapterStore.chapters.find(c => c.chapter_number === currentChapterNum.value)
    if (!ch) {
      try {
        await chapterStore.createChapter(projectId, { chapter_number: currentChapterNum.value, title: `第 ${currentChapterNum.value} 章` })
      } catch {}
    }
    const raw = ch ? (ch as any).outline_content || (ch as any).chapter_outline : null
    outlineContent.value = tryParseAndFormat(raw)
  }
  lastSavedContent.value = outlineContent.value
}

function handleChapterSelect(num: number) {
  router.push(`/project/${projectId}/chapter-outline/${num}`)
}

function prevChapter() {
  if (currentChapterNum.value > 1) {
    router.push(`/project/${projectId}/chapter-outline/${currentChapterNum.value - 1}`)
  }
}

function nextChapter() {
  router.push(`/project/${projectId}/chapter-outline/${currentChapterNum.value + 1}`)
}

async function handleSave() {
  saving.value = true
  try {
    await chapterApi.save(projectId, currentChapterNum.value, {
      chapter_outline: outlineContent.value,
    })
    lastSavedContent.value = outlineContent.value
    ElMessage.success('章纲保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

async function handleGenerate() {
  const genChapterNum = currentChapterNum.value
  track('outline_generate', { chapter: genChapterNum })

  await startGeneration(
    projectId,
    genChapterNum,
    `第 ${genChapterNum} 章章纲`,
    {
      url: `/api/v1/projects/${projectId}/chapters/${genChapterNum}/outline/generate`,
      body: { user_input: '' },
      onEvent: (eventType, data) => {
        if (eventType === 'post_processing') {
          return true
        }
        return false
      },
      onDone: (result) => {
        const raw = result?.outline || result?.content || ''
        if (raw && currentChapterNum.value === genChapterNum) {
          outlineContent.value = tryParseAndFormat(raw)
        }
      },
    },
  )
}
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
