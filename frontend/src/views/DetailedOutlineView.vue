<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">细纲</h1>
      <el-button @click="$router.push(`/project/${projectId}/outline`)">
        返回大纲
      </el-button>
    </div>

    <div class="detail-layout">
      <!-- 左：细纲内容 -->
      <div class="panel panel-main">
        <el-card shadow="hover">
          <template #header>
            <div class="panel-header">
              <span>细纲内容</span>
              <div class="panel-actions">
                <el-button
                  type="primary"
                  :disabled="!outlineStore.detailedOutline"
                  :loading="saving"
                  size="small"
                  @click="handleSave"
                >
                  保存
                </el-button>
                <el-button
                  type="success"
                  :disabled="!hasOutline || generating"
                  :loading="generating"
                  size="small"
                  @click="handleGenerate"
                >
                  {{ generating ? '生成中...' : '生成细纲' }}
                </el-button>
              </div>
            </div>
          </template>

          <LoadingOverlay :visible="outlineStore.loading" text="加载细纲中..." />

          <div v-if="generating" class="progress-section">
            <el-progress :percentage="progress" :stroke-width="8" />
            <p class="progress-message">{{ message }}</p>
          </div>

          <div v-if="!outlineStore.loading && !outlineStore.detailedOutline && !generating" class="panel-empty">
            <EmptyState description="暂无细纲数据，请先生成细纲" />
          </div>

          <div v-if="!hasOutline && !generating" class="panel-empty">
            <EmptyState description="请先在大纲页面生成大纲" />
          </div>

          <el-input
            v-if="outlineStore.detailedOutline"
            v-model="detailContent"
            type="textarea"
            :rows="28"
            placeholder="在此编辑细纲内容..."
            resize="vertical"
          />
        </el-card>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useOutlineStore } from '@/stores/outline'
import { useSSE } from '@/composables/useSSE'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string
const outlineStore = useOutlineStore()
const { connect } = useSSE()

const detailContent = ref('')
const saving = ref(false)
const generating = ref(false)
const progress = ref(0)
const message = ref('')

const hasOutline = computed(() => !!outlineStore.outline)

onMounted(async () => {
  await Promise.all([
    outlineStore.fetchOutline(projectId),
    outlineStore.fetchDetailedOutline(projectId),
  ])
  if (outlineStore.detailedOutline) {
    detailContent.value = (outlineStore.detailedOutline as any).content || ''
  }
})

watch(() => outlineStore.detailedOutline, (val) => {
  if (val) {
    detailContent.value = (val as any).content || ''
  }
})

async function handleSave() {
  if (!detailContent.value.trim()) {
    ElMessage.warning('细纲内容不能为空')
    return
  }
  saving.value = true
  try {
    await outlineStore.saveDetailedOutline(projectId, detailContent.value)
    ElMessage.success('细纲保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

async function handleGenerate() {
  try {
    await ElMessageBox.confirm(
      '生成细纲将覆盖当前细纲内容，确定继续？',
      '确认生成',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }

  const currentOutline = outlineStore.outline as any
  const outlineId = currentOutline?.outline_id
  if (!outlineId) {
    ElMessage.error('请先在大纲页面生成大纲')
    return
  }

  generating.value = true
  progress.value = 0
  message.value = '正在初始化...'

  await connect({
    url: `/api/v1/projects/${projectId}/detailed-outline/generate`,
    method: 'POST',
    body: { outline_id: outlineId },
    onMessage: (eventType: string, data: any) => {
      switch (eventType) {
        case 'start':
          message.value = (data as any).message || '正在初始化...'
          progress.value = 5
          break
        case 'progress':
          progress.value = (data as any).progress || 0
          message.value = (data as any).message || '生成中...'
          break
        case 'complete':
          progress.value = 100
          message.value = '细纲生成完成！'
          generating.value = false
          if ((data as any).detailed_outline && Array.isArray((data as any).detailed_outline) && (data as any).detailed_outline.length > 0) {
            outlineStore.detailedOutline = (data as any).detailed_outline
            ElMessage.success('细纲生成成功！')
          } else {
            ElMessage.warning('细纲生成完成但内容为空，请重试')
          }
          break
        case 'error':
          generating.value = false
          ElMessage.error('细纲生成失败：' + ((data as any).message || '未知错误'))
          break
      }
    },
    onError: (err: Error) => {
      generating.value = false
      ElMessage.error('SSE 连接错误：' + err.message)
    },
    onComplete: () => {
      generating.value = false
    },
  })
}
</script>

<style scoped>
.detail-layout {
  display: grid;
  grid-template-columns: 1fr;
  gap: var(--sc-space-lg);
}

.panel-main {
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
</style>
