<template>
  <div class="outline-page">
    <!-- 左侧：全文结构树 -->
    <aside class="ol-sidebar">
      <OutlineTree
        :volumes="volumeStore.volumes"
        :chapters="allChapters"
        @node-click="handleTreeClick"
      />
    </aside>

    <!-- 中间：大纲内容 -->
    <main class="ol-main">
      <div class="ol-toolbar">
        <h2 class="ol-page-title">大纲工作区</h2>
        <div class="ol-actions">
          <el-button
            type="primary"
            size="small"
            :loading="outlineStore.generating"
            @click="handleGenerateOutline"
          >
            {{ outlineStore.generating ? '生成中...' : 'AI 生成大纲' }}
          </el-button>
          <el-button
            size="small"
            :disabled="!outlineStore.outline"
            :loading="saving"
            @click="handleSaveOutline"
          >
            保存
          </el-button>
          <el-button
            size="small"
            type="success"
            :icon="'Edit'"
            @click="router.push('/project/' + projectId + '/write')"
          >
            去写作
          </el-button>
        </div>
      </div>

      <!-- 生成进度 -->
      <div v-if="outlineStore.generating" class="ol-progress">
        <AgentThinkingIndicator
          state="generating"
          :tool-name="'generate_overall_outline'"
          :elapsed="elapsed"
        />
      </div>

      <!-- 大纲内容 -->
      <div class="ol-content" v-if="!outlineStore.loading">
        <el-tabs v-model="viewMode" class="ol-tabs">
          <el-tab-pane label="编辑" name="edit">
            <el-input
              v-model="outlineContent"
              type="textarea"
              :rows="28"
              placeholder="在此编写大纲内容，或点击「AI 生成大纲」自动生成..."
              resize="vertical"
            />
          </el-tab-pane>
          <el-tab-pane label="预览" name="preview">
            <MarkdownRenderer :content="outlineContent" />
          </el-tab-pane>
        </el-tabs>
      </div>

      <LoadingOverlay v-else :visible="true" text="加载大纲中..." />
    </main>

    <!-- 浮动AI -->
    <FloatingAIChat />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, nextTick, watch, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useOutlineStore } from '@/stores/outline'
import { useVolumeStore } from '@/stores/volume'
import { useChapterStore } from '@/stores/chapter'
import { useSSE } from '@/composables/useSSE'
import { outlineToMarkdown } from '@/utils/outlineFormatter'
import { useUndoRedo } from '@/composables/useUndoRedo'
import OutlineTree from '@/components/outline/OutlineTree.vue'
import MarkdownRenderer from '@/components/writing/MarkdownRenderer.vue'
import AgentThinkingIndicator from '@/components/chat/AgentThinkingIndicator.vue'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import FloatingAIChat from '@/components/chat/FloatingAIChat.vue'

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string
const outlineStore = useOutlineStore()
const volumeStore = useVolumeStore()
const chapterStore = useChapterStore()
const { connect } = useSSE()

const viewMode = ref<'edit' | 'preview'>('preview')
const outlineContent = ref('')
const saving = ref(false)
const elapsed = ref(0)
let elapsedTimer: ReturnType<typeof setInterval> | null = null
let autoSaveTimer: ReturnType<typeof setTimeout> | null = null

// 撤销/重做 + 自动保存
let ignoreChange = false
const undoRedo = useUndoRedo(
  () => outlineContent.value,
  (val) => { ignoreChange = true; outlineContent.value = val; nextTick(() => { ignoreChange = false }) },
)
watch(outlineContent, (newVal) => {
  if (ignoreChange) return
  undoRedo.pushState()
  if (autoSaveTimer) clearTimeout(autoSaveTimer)
  autoSaveTimer = setTimeout(async () => {
    try { await outlineStore.saveOutline(projectId, newVal, saveChapters()) } catch {}
  }, 2000)
})

const allChapters = computed(() => chapterStore.chapters || [])

/**
 * PUT /outline 要求 {outline, chapters}，chapters 是必填的 List[ChapterData]，
 * 缺失会 422。这里把已加载的章节映射成后端需要的形状。
 */
function saveChapters() {
  return (chapterStore.chapters || []).map((c: any) => ({
    chapter_number: c.chapter_number,
    title: c.title || `第${c.chapter_number}章`,
    word_count: c.word_count || 0,
  }))
}

onMounted(async () => {
  try {
    await Promise.all([
      outlineStore.fetchOutline(projectId),
      volumeStore.fetchVolumes(projectId),
      chapterStore.fetchChapters(projectId),
    ])
    if (outlineStore.outline) {
      outlineContent.value = outlineToMarkdown(outlineStore.outline)
    }
  } catch {}
})

watch(() => outlineStore.outline, (val) => {
  if (val) {
    outlineContent.value = outlineToMarkdown(val)
  }
})

function handleTreeClick(node: any) {
  if (node.type === 'chapter' && node.chapterNumber) {
    // 跳转到章纲页
    window.open(`/project/${projectId}/chapter-outline/${node.chapterNumber}`, '_self')
  }
}

async function handleSaveOutline() {
  saving.value = true
  try {
    await outlineStore.saveOutline(projectId, outlineContent.value, saveChapters())
    ElMessage.success('大纲保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

async function handleGenerateOutline() {
  try {
    await ElMessageBox.confirm('生成大纲将覆盖当前内容，确定继续？', '确认生成', {
      confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }

  outlineStore.setGenerating(true)
  elapsed.value = 0
  elapsedTimer = setInterval(() => { elapsed.value += 100 }, 100)

  await connect({
    url: `/api/v1/projects/${projectId}/outline/generate`,
    method: 'POST',
    body: { user_input: '' },
    onMessage: (eventType: string, data: any) => {
      switch (eventType) {
        case 'progress':
          outlineStore.updateProgress((data as any).progress || 0, (data as any).message || '生成中...')
          break
        case 'complete':
          outlineStore.setGenerating(false)
          if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = null }
          if ((data as any).outline && ((data as any).outline.title || ((data as any).outline.theme))) {
            const o = (data as any).outline
            outlineContent.value = outlineToMarkdown(o)
            outlineStore.outline = o
            ElMessage.success('大纲生成成功！')
          } else {
            ElMessage.warning('大纲生成完成但内容为空，请重试')
          }
          break
        case 'error':
          outlineStore.setGenerating(false)
          if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = null }
          ElMessage.error('生成失败：' + ((data as any).message || '未知错误'))
          break
      }
    },
    onError: () => {
      outlineStore.setGenerating(false)
      if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = null }
    },
  })
}
</script>

<style scoped>
.outline-page {
  display: flex;
  height: 100%;
}

/* 左侧栏 */
.ol-sidebar {
  width: 240px;
  flex-shrink: 0;
  border-right: 1px solid var(--sc-border);
  background: var(--sc-bg-elevated);
  overflow-y: auto;
}

/* 中间 */
.ol-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: var(--sc-space-md) var(--sc-space-lg);
  overflow-y: auto;
}

.ol-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-md);
  flex-shrink: 0;
}

.ol-page-title {
  font-size: var(--sc-font-size-h2);
  color: var(--sc-text-primary);
  margin: 0;
}

.ol-actions {
  display: flex;
  gap: var(--sc-space-xs);
}

.ol-progress {
  margin-bottom: var(--sc-space-md);
  flex-shrink: 0;
}

.ol-content {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.ol-tabs {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.ol-tabs :deep(.el-tabs__content) {
  flex: 1;
  overflow: hidden;
}

.ol-tabs :deep(.el-tab-pane) {
  height: 100%;
  overflow-y: auto;
}
</style>
