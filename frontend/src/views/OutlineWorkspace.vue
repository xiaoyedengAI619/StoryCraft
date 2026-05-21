<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">大纲</h1>
      <el-button type="primary" @click="$router.push(`/project/${projectId}/detailed-outline`)">
        前往细纲
      </el-button>
    </div>

    <div class="outline-layout">
      <!-- 左：大纲编辑 -->
      <div class="panel panel-main">
        <el-card shadow="hover">
          <template #header>
            <div class="panel-header">
              <span>大纲内容</span>
              <div class="panel-actions">
                <el-button
                  type="primary"
                  :disabled="!outlineStore.outline"
                  :loading="saving"
                  size="small"
                  @click="handleSaveOutline"
                >
                  保存
                </el-button>
                <el-button
                  type="success"
                  :disabled="outlineStore.generating"
                  :loading="outlineStore.generating"
                  size="small"
                  @click="handleGenerateOutline"
                >
                  {{ outlineStore.generating ? '生成中...' : '生成大纲' }}
                </el-button>
              </div>
            </div>
          </template>

          <LoadingOverlay :visible="outlineStore.loading" text="加载大纲中..." />

          <div v-if="outlineStore.generating" class="progress-section">
            <el-progress
              :percentage="outlineStore.generationProgress"
              :stroke-width="8"
            />
            <p class="progress-message">{{ outlineStore.generationMessage }}</p>
          </div>

          <div v-if="!outlineStore.loading && !outlineStore.outline && !outlineStore.generating" class="panel-empty">
            <EmptyState description="暂无大纲数据，点击「生成大纲」开始" />
          </div>

          <el-input
            v-if="outlineStore.outline"
            v-model="outlineContent"
            type="textarea"
            :rows="24"
            placeholder="在此编辑大纲内容..."
            resize="vertical"
          />
        </el-card>
      </div>

      <!-- 右：章节预算 -->
      <div class="panel panel-side">
        <el-card shadow="hover">
          <template #header>
            <div class="panel-header">
              <span>章节预算</span>
              <el-button type="text" size="small" @click="handleRefreshBudget">刷新</el-button>
            </div>
          </template>

          <LoadingOverlay :visible="budgetLoading" text="加载节奏预算..." />

          <div v-if="!budgetLoading && hasBudget" class="budget-section">
            <div class="budget-summary">
              <el-tag type="info" size="large">
                总计字数：{{ rhythmBudget?.total_words || 0 }}
              </el-tag>
            </div>

            <el-table
              :data="rhythmBudget?.chapters || []"
              size="small"
              max-height="500"
              stripe
            >
              <el-table-column prop="chapter_number" label="章节" width="70" />
              <el-table-column prop="target_words" label="字数" width="80" />
              <el-table-column prop="rhythm_label" label="节奏" width="100">
                <template #default="{ row }">
                  <el-tag :type="rhythmTagType(row.rhythm_label)" size="small">
                    {{ rhythmLabelMap[row.rhythm_label] || row.rhythm_label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="key_scenes" label="关键场景">
                <template #default="{ row }">
                  <p
                    v-for="(scene, idx) in row.key_scenes"
                    :key="idx"
                    class="scene-item"
                  >
                    {{ scene }}
                  </p>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div v-if="!budgetLoading && !hasBudget" class="panel-empty">
            <EmptyState description="暂无节奏预算数据" />
          </div>
        </el-card>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useOutlineStore } from '@/stores/outline'
import { useSSE } from '@/composables/useSSE'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'

const route = useRoute()
const projectId = route.params.id as string
const outlineStore = useOutlineStore()
const { connect } = useSSE()

const outlineContent = ref('')
const saving = ref(false)
const budgetLoading = ref(false)

const rhythmBudget = computed(() => outlineStore.rhythmBudget)
const hasBudget = computed(() => {
  return rhythmBudget.value && (rhythmBudget.value as any).chapters?.length > 0
})

const rhythmLabelMap: Record<string, string> = {
  setup: '铺垫',
  build: '发展',
  climax: '高潮',
  resolution: '收尾',
}

function rhythmTagType(label: string): string {
  const types: Record<string, string> = {
    setup: 'info',
    build: '',
    climax: 'danger',
    resolution: 'success',
  }
  return types[label] || 'info'
}

onMounted(async () => {
  await Promise.all([
    outlineStore.fetchOutline(projectId),
    outlineStore.fetchRhythmBudget(projectId),
  ])
  if (outlineStore.outline) {
    outlineContent.value = (outlineStore.outline as any).content || ''
  }
})

watch(() => outlineStore.outline, (val) => {
  if (val) {
    outlineContent.value = (val as any).content || ''
  }
})

async function handleSaveOutline() {
  if (!outlineContent.value.trim()) {
    ElMessage.warning('大纲内容不能为空')
    return
  }
  saving.value = true
  try {
    await outlineStore.saveOutline(projectId, outlineContent.value)
    ElMessage.success('大纲保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

async function handleGenerateOutline() {
  try {
    await ElMessageBox.confirm(
      '生成大纲将覆盖当前大纲内容，确定继续？',
      '确认生成',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }

  outlineStore.setGenerating(true)

  await connect({
    url: `/api/v1/projects/${projectId}/outline/generate`,
    method: 'POST',
    body: { user_input: '' },
    onMessage: (eventType: string, data: any) => {
      switch (eventType) {
        case 'start':
          outlineStore.updateProgress(5, (data as any).message || '正在初始化...')
          break
        case 'progress':
          outlineStore.updateProgress(
            (data as any).progress || 0,
            (data as any).message || '生成中...'
          )
          break
        case 'complete':
          outlineStore.updateProgress(100, '生成完成！')
          outlineStore.setGenerating(false)
          if ((data as any).outline) {
            const generated = (data as any).outline
            if (!generated.content && generated.sections) {
              generated.content = JSON.stringify(generated.sections, null, 2)
            }
            outlineStore.outline = generated
            outlineContent.value = generated.content || ''
          }
          ElMessage.success('大纲生成成功！')
          outlineStore.fetchRhythmBudget(projectId)
          break
        case 'error':
          outlineStore.setGenerating(false)
          ElMessage.error('生成失败：' + ((data as any).message || '未知错误'))
          break
      }
    },
    onError: (err: Error) => {
      outlineStore.setGenerating(false)
      ElMessage.error('SSE 连接错误：' + err.message)
    },
    onComplete: () => {
      outlineStore.setGenerating(false)
    },
  })
}

async function handleRefreshBudget() {
  budgetLoading.value = true
  try {
    await outlineStore.fetchRhythmBudget(projectId)
  } catch (e: any) {
    ElMessage.error('加载预算失败：' + (e.message || '未知错误'))
  } finally {
    budgetLoading.value = false
  }
}
</script>

<style scoped>
.outline-layout {
  display: grid;
  grid-template-columns: 3fr 2fr;
  gap: var(--sc-space-lg);
}

.panel-main {
  min-width: 0;
}

.panel-side {
  min-width: 0;
}

.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.panel-actions {
  display: flex;
  gap: var(--sc-space-xs);
}

.panel-empty {
  padding: var(--sc-space-lg) 0;
}

.progress-section {
  margin-bottom: var(--sc-space-md);
}

.progress-message {
  text-align: center;
  color: var(--sc-text-secondary);
  font-size: 0.85rem;
  margin-top: var(--sc-space-sm);
}

.budget-section {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-md);
}

.budget-summary {
  text-align: center;
}

.scene-item {
  margin: 2px 0;
  font-size: 0.8rem;
  color: var(--sc-text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
