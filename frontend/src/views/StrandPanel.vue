<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>支线管理</h2>
    </div>

    <LoadingOverlay :visible="stateStore.loading && strandList.length === 0" text="加载支线数据..." />

    <div v-if="stateStore.error" class="error-state">
      <el-alert :title="stateStore.error" type="error" show-icon :closable="false" />
    </div>

    <EmptyState v-if="!stateStore.loading && strandList.length === 0 && !stateStore.error" description="暂无支线数据" />

    <template v-if="strandList.length > 0">
      <!-- 支线卡片 -->
      <div class="strand-cards">
        <el-card
          v-for="strand in strandList"
          :key="strand.strand_id"
          shadow="hover"
          class="strand-card"
        >
          <div class="strand-header">
            <span class="strand-name">{{ strand.name }}</span>
            <el-tag
              :type="strand.status === 'active' ? 'success' : strand.status === 'paused' ? 'warning' : 'info'"
              size="small"
            >
              {{ strand.status === 'active' ? '活跃' : strand.status === 'paused' ? '暂停' : '已完成' }}
            </el-tag>
          </div>
          <div class="strand-progress">
            <span class="progress-label">
              章节进度：{{ strand.completed_chapters }} / {{ strand.total_chapters }}
            </span>
            <el-progress
              :percentage="strand.total_chapters ? Math.round((strand.completed_chapters / strand.total_chapters) * 100) : 0"
              :stroke-width="10"
              :color="strandProgressColor(strand)"
            />
          </div>
        </el-card>
      </div>

      <!-- 预警信息 -->
      <div class="alert-section" v-if="allAlerts.length > 0">
        <h3>支线预警</h3>
        <div
          v-for="(alert, idx) in allAlerts"
          :key="idx"
          class="alert-item"
          :class="`alert-${alert.severity}`"
        >
          <el-icon :size="18">
            <WarningFilled v-if="alert.severity === 'high'" style="color: #f56c6c" />
            <Warning v-else-if="alert.severity === 'medium'" style="color: #e6a23c" />
            <InfoFilled v-else style="color: #409eff" />
          </el-icon>
          <span class="alert-msg">{{ alert.message }}</span>
          <span class="alert-tag">{{ alertSeverityLabel(alert.severity) }}</span>
        </div>
      </div>

      <!-- 支线平衡图占位 -->
      <el-card shadow="hover" style="margin-top: 20px">
        <template #header>
          <span>支线平衡图</span>
        </template>
        <div class="chart-placeholder">
          <span>支线平衡图 (ECharts)</span>
        </div>
      </el-card>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useStateStore } from '@/stores/state'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'

const route = useRoute()
const stateStore = useStateStore()
const projectId = route.params.id as string

const strandList = ref<any[]>([])

const allAlerts = computed(() => {
  return strandList.value.flatMap((s: any) =>
    (s.alerts || []).map((a: any) => ({
      ...a,
      strandName: s.name,
    }))
  )
})

onMounted(async () => {
  try {
    await stateStore.fetchStrandStats(projectId)
    strandList.value = stateStore.strandStats as any[]
  } catch { /* handled by store */ }
})

function strandProgressColor(strand: any): string {
  if (strand.status === 'completed') return '#67c23a'
  if (strand.status === 'active') return '#409eff'
  return '#e6a23c'
}

function alertSeverityLabel(severity: string): string {
  if (severity === 'high') return '高'
  if (severity === 'medium') return '中'
  return '低'
}
</script>

<style scoped>
.page-header {
  margin-bottom: 20px;
}

.page-header h2 {
  margin: 0;
  font-size: 1.5rem;
  color: var(--sc-text-primary);
}

.strand-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 16px;
  margin-bottom: 20px;
}

.strand-card .strand-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
}

.strand-name {
  font-weight: 600;
  font-size: 1rem;
  color: var(--sc-text-primary);
}

.strand-progress .progress-label {
  display: block;
  margin-bottom: 8px;
  font-size: 0.85rem;
  color: var(--sc-text-secondary);
}

.alert-section {
  margin-bottom: 20px;
}

.alert-section h3 {
  margin: 0 0 12px;
  font-size: 1.05rem;
  color: var(--sc-text-primary);
}

.alert-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border-radius: var(--sc-radius-md);
  margin-bottom: 8px;
  background: var(--sc-bg-hover);
}

.alert-high {
  border-left: 4px solid #f56c6c;
}

.alert-medium {
  border-left: 4px solid #e6a23c;
}

.alert-low {
  border-left: 4px solid #409eff;
}

.alert-msg {
  flex: 1;
  font-size: 0.9rem;
  color: var(--sc-text-primary);
}

.alert-tag {
  font-size: 0.8rem;
  color: var(--sc-text-secondary);
}

.chart-placeholder {
  height: 350px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--sc-bg-hover);
  border-radius: var(--sc-radius-lg);
}

.chart-placeholder span {
  color: var(--sc-text-secondary);
}

.error-state {
  margin-bottom: 20px;
}
</style>
