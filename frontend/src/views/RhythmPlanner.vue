<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">节奏规划</h1>
      <el-button
        type="primary"
        :loading="loading"
        @click="handleRefresh"
      >
        刷新数据
      </el-button>
    </div>

    <LoadingOverlay :visible="loading" text="加载节奏预算..." />

    <div v-if="!loading && hasData" class="rhythm-planner">
      <!-- 顶部：字数估算摘要 -->
      <el-row :gutter="20" class="stats-row">
        <el-col :span="6">
          <el-card shadow="hover">
            <el-statistic title="总计字数" :value="totalWords">
              <template #suffix>字</template>
            </el-statistic>
          </el-card>
        </el-col>
        <el-col :span="6">
          <el-card shadow="hover">
            <el-statistic title="章节总数" :value="chapterCount">
              <template #suffix>章</template>
            </el-statistic>
          </el-card>
        </el-col>
        <el-col :span="6">
          <el-card shadow="hover">
            <el-statistic title="平均字数" :value="avgWords">
              <template #suffix>字/章</template>
            </el-statistic>
          </el-card>
        </el-col>
        <el-col :span="6">
          <el-card shadow="hover">
            <el-statistic title="节奏标签分布" :value="rhythmLabelDist.total">
              <template #suffix>种</template>
            </el-statistic>
          </el-card>
        </el-col>
      </el-row>

      <!-- 中间：节奏图表区域 -->
      <el-card shadow="hover" class="chart-card">
        <template #header>
          <span>节奏分布图</span>
        </template>
        <div class="chart-placeholder">
          <div class="chart-inner">
            <span class="chart-hint">RhythmChart will render here</span>
          </div>
        </div>
      </el-card>

      <!-- 底部：章节预算列表 -->
      <el-card shadow="hover" class="budget-card">
        <template #header>
          <div class="budget-header">
            <span>章节预算明细</span>
            <div class="budget-header-tags">
              <el-tag
                v-for="label in rhythmLabelKeys"
                :key="label"
                :type="rhythmTagType(label)"
                size="small"
              >
                {{ rhythmLabelMap[label] }}: {{ rhythmLabelDist[label] || 0 }}
              </el-tag>
            </div>
          </div>
        </template>

        <el-table
          :data="chapters"
          border
          stripe
          max-height="600"
          style="width: 100%"
        >
          <el-table-column
            prop="chapter_number"
            label="章节"
            width="80"
            align="center"
          />
          <el-table-column
            prop="target_words"
            label="目标字数"
            width="120"
            align="center"
            sortable
          >
            <template #default="{ row }">
              <span class="word-count">
                {{ row.target_words?.toLocaleString() || 0 }}
              </span>
            </template>
          </el-table-column>
          <el-table-column
            prop="rhythm_label"
            label="节奏标签"
            width="120"
            align="center"
          >
            <template #default="{ row }">
              <el-tag :type="rhythmTagType(row.rhythm_label)" size="small">
                {{ rhythmLabelMap[row.rhythm_label] || row.rhythm_label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="key_scenes" label="关键场景" min-width="300">
            <template #default="{ row }">
              <div class="key-scenes-cell">
                <el-tag
                  v-for="(scene, idx) in row.key_scenes"
                  :key="idx"
                  size="small"
                  type="info"
                  class="scene-tag"
                >
                  {{ scene }}
                </el-tag>
                <span v-if="!row.key_scenes?.length" class="no-scenes">
                  暂无
                </span>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </div>

    <div v-if="!loading && !hasData" class="empty-container">
      <EmptyState description="暂无节奏预算数据，请先生成大纲">
        <el-button type="primary" @click="handleRefresh">
          尝试加载
        </el-button>
      </EmptyState>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useOutlineStore } from '@/stores/outline'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { ChapterBudget, TagType } from '@/types'

const route = useRoute()
const projectId = route.params.id as string
const outlineStore = useOutlineStore()

const loading = ref(false)

const rhythmLabelMap: Record<string, string> = {
  setup: '铺垫',
  build: '发展',
  climax: '高潮',
  resolution: '收尾',
}

const rhythmLabelKeys = ['setup', 'build', 'climax', 'resolution']

function rhythmTagType(label: string): TagType {
  const types: Record<string, TagType> = {
    setup: 'info',
    build: 'primary',
    climax: 'danger',
    resolution: 'success',
  }
  return types[label] || 'info'
}

const chapters = computed<ChapterBudget[]>(() => {
  return outlineStore.rhythmBudget?.chapters || []
})

const hasData = computed(() => {
  return chapters.value.length > 0
})

const totalWords = computed(() => {
  return chapters.value.reduce(
    (sum, ch) => sum + (ch.target_words || 0),
    0
  )
})

const chapterCount = computed(() => chapters.value.length)

const avgWords = computed(() => {
  if (chapterCount.value === 0) return 0
  return Math.round(totalWords.value / chapterCount.value)
})

const rhythmLabelDist = computed<Record<string, number>>(() => {
  const dist: Record<string, number> = {}
  for (const ch of chapters.value) {
    const key = ch.rhythm_label || 'unknown'
    dist[key] = (dist[key] || 0) + 1
  }
  return {
    ...dist,
    total: Object.keys(dist).length,
  }
})

onMounted(async () => {
  loading.value = true
  try {
    await outlineStore.fetchRhythmBudget(projectId)
  } catch (e: any) {
    ElMessage.error('加载节奏预算失败：' + (e.message || '未知错误'))
  } finally {
    loading.value = false
  }
})

async function handleRefresh() {
  loading.value = true
  try {
    await outlineStore.fetchRhythmBudget(projectId)
    ElMessage.success('数据已刷新')
  } catch (e: any) {
    ElMessage.error('刷新失败：' + (e.message || '未知错误'))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.rhythm-planner {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-lg);
}

.empty-container {
  padding: var(--sc-space-xl) 0;
}

.stats-row {
  margin-bottom: 0;
}

.stats-row .el-card {
  text-align: center;
}

.chart-card {
  min-height: 300px;
}

.chart-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 240px;
  border: 2px dashed var(--el-border-color);
  border-radius: var(--el-border-radius-base);
  background: var(--el-fill-color-lighter);
}

.chart-inner {
  text-align: center;
}

.chart-hint {
  font-size: 1.1rem;
  color: var(--sc-text-secondary);
  font-style: italic;
}

.budget-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sc-space-sm);
}

.budget-header-tags {
  display: flex;
  gap: var(--sc-space-xs);
}

.word-count {
  font-weight: 600;
  color: var(--sc-text-primary);
}

.key-scenes-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.scene-tag {
  margin: 0;
}

.no-scenes {
  color: var(--sc-text-secondary);
  font-size: 0.85rem;
}
</style>
