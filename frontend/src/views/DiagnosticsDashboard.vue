<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>诊断面板</h2>
      <el-button
        type="primary"
        :loading="diagnosticsStore.loading"
        @click="handleRunDiagnostics"
      >
        {{ diagnosticsStore.loading ? '诊断中...' : '运行诊断' }}
      </el-button>
    </div>

    <LoadingOverlay :visible="diagnosticsStore.loading && issues.length === 0" text="加载诊断数据..." />

    <div v-if="diagnosticsStore.error" class="error-state">
      <el-alert :title="diagnosticsStore.error" type="error" show-icon :closable="false" />
    </div>

    <EmptyState v-if="!diagnosticsStore.loading && issues.length === 0 && !diagnosticsStore.error" description="暂无诊断数据，请点击「运行诊断」" />

    <template v-if="issues.length || summary">
      <!-- 汇总卡片 -->
      <div class="summary-cards">
        <el-card shadow="hover" class="summary-card">
          <el-statistic title="问题总数" :value="summary?.total ?? issues.length">
            <template #prefix>
              <el-icon :size="20" style="color: #909399"><Warning /></el-icon>
            </template>
          </el-statistic>
        </el-card>
        <el-card shadow="hover" class="summary-card summary-critical">
          <el-statistic title="严重" :value="summary?.critical ?? 0">
            <template #prefix>
              <el-icon :size="20" style="color: #f56c6c"><CircleClose /></el-icon>
            </template>
          </el-statistic>
        </el-card>
        <el-card shadow="hover" class="summary-card summary-warning">
          <el-statistic title="警告" :value="summary?.warnings ?? 0">
            <template #prefix>
              <el-icon :size="20" style="color: #e6a23c"><WarningFilled /></el-icon>
            </template>
          </el-statistic>
        </el-card>
        <el-card shadow="hover" class="summary-card summary-info">
          <el-statistic title="信息" :value="summary?.info ?? 0">
            <template #prefix>
              <el-icon :size="20" style="color: #409eff"><InfoFilled /></el-icon>
            </template>
          </el-statistic>
        </el-card>
      </div>

      <!-- 分类筛选 -->
      <div class="category-filter">
        <el-radio-group v-model="categoryFilter" size="small">
          <el-radio-button label="">全部</el-radio-button>
          <el-radio-button label="plot_coherence">情节连贯性</el-radio-button>
          <el-radio-button label="character_consistency">角色一致性</el-radio-button>
          <el-radio-button label="world_consistency">世界观一致性</el-radio-button>
          <el-radio-button label="pacing_balance">节奏平衡</el-radio-button>
          <el-radio-button label="foreshadowing_gap">伏笔缺口</el-radio-button>
        </el-radio-group>
      </div>

      <!-- 问题列表 -->
      <el-table :data="filteredIssues" stripe style="width: 100%" row-key="issue_id">
        <el-table-column prop="severity" label="严重程度" width="100">
          <template #default="{ row }">
            <el-tag
              :type="row.severity === 'critical' ? 'danger' : row.severity === 'warning' ? 'warning' : 'info'"
              size="small"
            >
              {{ row.severity === 'critical' ? '严重' : row.severity === 'warning' ? '警告' : '信息' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="category" label="分类" width="140">
          <template #default="{ row }">
            {{ categoryLabel(row.category) }}
          </template>
        </el-table-column>
        <el-table-column prop="title" label="标题" width="200" show-overflow-tooltip />
        <el-table-column prop="description" label="描述" min-width="280" show-overflow-tooltip />
        <el-table-column label="影响章节" width="200">
          <template #default="{ row }">
            <template v-if="row.affected_chapters?.length">
              <el-tag
                v-for="ch in row.affected_chapters"
                :key="ch"
                size="small"
                style="margin-right: 4px; margin-bottom: 4px"
              >
                第 {{ ch }} 章
              </el-tag>
            </template>
            <span v-else style="color: var(--sc-text-secondary)">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="suggested_fix" label="建议修复" min-width="250" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.suggested_fix">{{ row.suggested_fix }}</span>
            <span v-else style="color: var(--sc-text-secondary)">-</span>
          </template>
        </el-table-column>
      </el-table>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useDiagnosticsStore } from '@/stores/diagnostics'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'

const route = useRoute()
const diagnosticsStore = useDiagnosticsStore()
const projectId = route.params.id as string
const categoryFilter = ref('')

const issues = computed(() => diagnosticsStore.issues)
const summary = computed(() => diagnosticsStore.summary)

const filteredIssues = computed(() => {
  if (!categoryFilter.value) return issues.value
  return issues.value.filter((i) => i.category === categoryFilter.value)
})

onMounted(async () => {
  try {
    await diagnosticsStore.fetchDiagnostics(projectId)
  } catch { /* handled by store */ }
})

async function handleRunDiagnostics() {
  try {
    await diagnosticsStore.runDiagnostics(projectId)
  } catch { /* handled by store */ }
}

function categoryLabel(cat: string): string {
  const map: Record<string, string> = {
    plot_coherence: '情节连贯性',
    character_consistency: '角色一致性',
    world_consistency: '世界观一致性',
    pacing_balance: '节奏平衡',
    foreshadowing_gap: '伏笔缺口',
  }
  return map[cat] || cat
}
</script>

<style scoped>
.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.page-header h2 {
  margin: 0;
  font-size: 1.5rem;
  color: var(--sc-text-primary);
}

.summary-cards {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin-bottom: 20px;
}

.summary-card :deep(.el-statistic__head) {
  color: var(--sc-text-secondary);
  font-size: 0.85rem;
}

.summary-critical :deep(.el-statistic__number) {
  color: #f56c6c;
}

.summary-warning :deep(.el-statistic__number) {
  color: #e6a23c;
}

.summary-info :deep(.el-statistic__number) {
  color: #409eff;
}

.category-filter {
  margin-bottom: 16px;
}

.error-state {
  margin-bottom: 20px;
}
</style>
