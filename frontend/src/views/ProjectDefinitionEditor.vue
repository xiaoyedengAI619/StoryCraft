<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">项目定义</h1>
      <div class="sc-header-actions">
        <el-button
          :type="showPreview ? 'default' : ''"
          @click="showPreview = !showPreview"
        >
          {{ showPreview ? '关闭预览' : 'JSON 预览' }}
        </el-button>
        <el-button type="primary" :loading="saving" @click="handleSave">
          保存
        </el-button>
      </div>
    </div>

    <!-- 加载中 -->
    <div v-if="loading" class="sc-loading-wrap">
      <el-icon class="is-loading" :size="32"><Loading /></el-icon>
      <p>加载中...</p>
    </div>

    <!-- 错误 -->
    <div v-else-if="loadError" class="sc-error-wrap">
      <p>{{ loadError }}</p>
      <el-button type="primary" @click="loadDefinition">重试</el-button>
    </div>

    <!-- 编辑器 / 预览 -->
    <div v-else class="sc-editor-area">
      <div :class="showPreview ? 'sc-split-view' : 'sc-full-view'">
        <!-- 编辑器面板 -->
        <div class="sc-editor-panel">
          <el-card class="sc-editor-card" shadow="never">
            <template #header>
              <span class="sc-panel-label">定义编辑</span>
            </template>
            <el-input
              v-model="definitionText"
              type="textarea"
              :rows="20"
              placeholder="在此编辑项目定义（JSON 格式）...&#10;&#10;例如：&#10;{&#10;  &quot;title&quot;: &quot;你的小说标题&quot;,&#10;  &quot;theme&quot;: &quot;主题&quot;,&#10;  &quot;style&quot;: &quot;写作风格&quot;&#10;}"
              class="sc-definition-textarea"
            />
          </el-card>
        </div>

        <!-- JSON 预览面板 -->
        <div v-if="showPreview" class="sc-preview-panel">
          <el-card class="sc-preview-card" shadow="never">
            <template #header>
              <div class="sc-preview-header">
                <span class="sc-panel-label">JSON 预览</span>
                <el-tag v-if="previewError" type="danger" size="small">格式错误</el-tag>
                <el-tag v-else type="success" size="small">格式正确</el-tag>
              </div>
            </template>
            <div class="sc-preview-content">
              <pre v-if="!previewError" class="sc-json-preview">{{ formattedJson }}</pre>
              <div v-else class="sc-preview-error">
                <el-icon color="var(--sc-danger)"><WarningFilled /></el-icon>
                <p>{{ previewError }}</p>
              </div>
            </div>
          </el-card>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Loading, WarningFilled } from '@element-plus/icons-vue'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const projectStore = useProjectStore()

const projectId = route.params.id as string

const loading = ref(true)
const loadError = ref<string | null>(null)
const saving = ref(false)
const showPreview = ref(true)
const definitionText = ref('')
const previewError = ref<string | null>(null)

const formattedJson = computed(() => {
  try {
    const parsed = JSON.parse(definitionText.value)
    previewError.value = null
    return JSON.stringify(parsed, null, 2)
  } catch (e: any) {
    previewError.value = e.message || 'JSON 格式错误'
    return definitionText.value
  }
})

onMounted(() => {
  loadDefinition()
})

async function loadDefinition() {
  loading.value = true
  loadError.value = null
  try {
    await projectStore.fetchProject(projectId)
    const p = projectStore.currentProject
    if (p) {
      const defData = {
        title: p.title,
        genre: p.genre,
        description: p.description || '',
        target_word_count: p.target_word_count,
        status: p.status,
        tags: p.tags || [],
      }
      definitionText.value = JSON.stringify(defData, null, 2)
    }
  } catch (e: any) {
    loadError.value = e.message || '加载项目定义失败'
  } finally {
    loading.value = false
  }
}

async function handleSave() {
  // 验证 JSON
  try {
    JSON.parse(definitionText.value)
  } catch {
    ElMessage.warning('定义内容不是有效的 JSON 格式，但仍将保存')
  }

  saving.value = true
  try {
    let updateData: Record<string, any>
    try {
      updateData = JSON.parse(definitionText.value)
    } catch {
      updateData = { definition: definitionText.value }
    }
    await projectStore.updateProject(projectId, updateData)
    ElMessage.success('项目定义已保存')
    previewError.value = null
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.sc-page {
  padding: var(--sc-space-lg);
}

.sc-page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-lg);
}

.sc-page-title {
  font-size: var(--sc-font-size-h1);
  color: var(--sc-text-primary);
  margin: 0;
}

.sc-header-actions {
  display: flex;
  gap: var(--sc-space-sm);
}

.sc-loading-wrap,
.sc-error-wrap {
  text-align: center;
  padding: var(--sc-space-2xl) 0;
  color: var(--sc-text-secondary);
}

.sc-error-wrap p {
  margin-bottom: var(--sc-space-md);
}

.sc-editor-area {
  display: flex;
  gap: var(--sc-space-md);
  height: calc(100vh - 180px);
  min-height: 500px;
}

.sc-split-view {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--sc-space-md);
  width: 100%;
  height: 100%;
}

.sc-full-view {
  width: 100%;
  height: 100%;
}

.sc-editor-panel,
.sc-preview-panel {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.sc-editor-card,
.sc-preview-card {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  flex: 1;
  display: flex;
  flex-direction: column;
}

.sc-editor-card :deep(.el-card__body),
.sc-preview-card :deep(.el-card__body) {
  flex: 1;
  display: flex;
  flex-direction: column;
  padding: var(--sc-space-md);
}

.sc-panel-label {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  font-weight: 600;
}

.sc-preview-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.sc-definition-textarea {
  flex: 1;
}

.sc-definition-textarea :deep(textarea) {
  flex: 1;
  min-height: 100%;
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-caption);
  line-height: 1.6;
  background: var(--sc-bg-base);
  color: var(--sc-text-primary);
  border: 1px solid var(--sc-border);
  resize: none;
}

.sc-preview-content {
  flex: 1;
  overflow: auto;
}

.sc-json-preview {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-caption);
  line-height: 1.6;
  color: var(--sc-text-primary);
  background: var(--sc-bg-base);
  padding: var(--sc-space-md);
  border-radius: var(--sc-radius-sm);
  border: 1px solid var(--sc-border);
  white-space: pre-wrap;
  word-break: break-all;
}

.sc-preview-error {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--sc-space-xl);
  gap: var(--sc-space-sm);
  color: var(--sc-danger);
}

@media (max-width: 768px) {
  .sc-split-view {
    grid-template-columns: 1fr;
    grid-template-rows: 1fr 1fr;
  }

  .sc-editor-area {
    flex-direction: column;
    height: auto;
  }
}
</style>
