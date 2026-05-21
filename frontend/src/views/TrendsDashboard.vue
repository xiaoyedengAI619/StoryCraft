<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>趋势分析</h2>
    </div>

    <LoadingOverlay :visible="stateStore.loading && trendData.length === 0" text="加载趋势数据..." />

    <div v-if="stateStore.error" class="error-state">
      <el-alert :title="stateStore.error" type="error" show-icon :closable="false" />
    </div>

    <EmptyState v-if="!stateStore.loading && trendData.length === 0 && !stateStore.error" description="暂无趋势数据" />

    <template v-if="trendData.length > 0">
      <!-- 趋势线图占位 -->
      <el-card shadow="hover" style="margin-bottom: 20px">
        <template #header>
          <span>追读力与趋势变化</span>
        </template>
        <div class="chart-placeholder">
          <span>趋势折线图 (ECharts)</span>
        </div>
      </el-card>

      <!-- 趋势数据表格 -->
      <el-card shadow="hover">
        <template #header>
          <span>逐章趋势数据</span>
        </template>
        <el-table :data="trendData" stripe style="width: 100%" row-key="chapter_number">
          <el-table-column prop="chapter_number" label="章节" width="90" align="center">
            <template #default="{ row }">第 {{ row.chapter_number }} 章</template>
          </el-table-column>
          <el-table-column prop="reading_power" label="追读力" width="140" align="center" sortable>
            <template #default="{ row }">
              <div class="power-cell">
                <el-progress
                  :percentage="Math.round(row.reading_power)"
                  :color="powerColor(row.reading_power)"
                  :stroke-width="8"
                  :show-text="false"
                  style="width: 80px"
                />
                <span class="power-value">{{ row.reading_power }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="word_count" label="字数" width="120" align="center" sortable />
          <el-table-column prop="entities_count" label="活跃实体" width="120" align="center" sortable />
          <el-table-column prop="foreshadowings_active" label="活跃伏笔" width="120" align="center" sortable />
        </el-table>
      </el-card>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useStateStore } from '@/stores/state'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'

const route = useRoute()
const stateStore = useStateStore()
const projectId = route.params.id as string

const trendData = ref<any[]>([])

onMounted(async () => {
  try {
    await stateStore.fetchTrends(projectId)
    trendData.value = stateStore.trends as any[]
  } catch { /* handled by store */ }
})

function powerColor(value: number): string {
  if (value >= 80) return '#67c23a'
  if (value >= 60) return '#e6a23c'
  return '#f56c6c'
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

.power-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.power-value {
  font-size: 0.9rem;
  font-weight: 600;
  color: var(--sc-text-primary);
  font-variant-numeric: tabular-nums;
  min-width: 32px;
}

.error-state {
  margin-bottom: 20px;
}
</style>
