<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>章节审查</h2>
      <div class="header-actions">
        <el-select
          v-model="selectedChapter"
          placeholder="选择章节"
          :disabled="reviewStore.reviewing"
          style="width: 180px; margin-right: 12px"
        >
          <el-option
            v-for="ch in chapterStore.chapters"
            :key="ch.chapter_number"
            :label="`第 ${ch.chapter_number} 章${ch.title ? ' - ' + ch.title : ''}`"
            :value="ch.chapter_number"
          />
        </el-select>
        <el-button
          type="primary"
          :loading="reviewStore.reviewing"
          @click="handleReview"
        >
          {{ reviewStore.reviewing ? '审查中...' : '开始审查' }}
        </el-button>
      </div>
    </div>

    <LoadingOverlay :visible="reviewStore.loading && !reviewResult" text="加载审查结果..." />

    <div v-if="reviewStore.error" class="error-state">
      <el-alert :title="reviewStore.error" type="error" show-icon :closable="false" />
    </div>

    <EmptyState v-if="!reviewStore.loading && !reviewResult && !reviewStore.error" description="请选择章节并点击「开始审查」" />

    <template v-if="reviewResult">
      <!-- 总体评分 -->
      <div class="score-section">
        <el-card shadow="hover">
          <div class="overall-score">
            <el-statistic title="综合评分" :value="reviewResult.overall_score" suffix="分" />
          </div>
        </el-card>
      </div>

      <!-- 六维度分析 -->
      <div class="dimensions-grid">
        <el-card
          v-for="dim in reviewResult.dimensions"
          :key="dim.name"
          shadow="hover"
          class="dimension-card"
        >
          <div class="dim-header">
            <span class="dim-label">{{ dim.label }}</span>
            <span class="dim-score">{{ dim.score }} / {{ dim.max_score }}</span>
          </div>
          <el-progress
            :percentage="Math.round((dim.score / dim.max_score) * 100)"
            :color="dimProgressColor(dim.score, dim.max_score)"
            :stroke-width="8"
          />
          <ul class="dim-comments" v-if="dim.comments.length">
            <li v-for="(c, idx) in dim.comments" :key="idx">{{ c }}</li>
          </ul>
          <span v-else class="no-comments">暂无评语</span>
        </el-card>
      </div>

      <!-- 雷达图占位 -->
      <el-card shadow="hover" style="margin-top: 20px">
        <template #header>
          <span>六维雷达图</span>
        </template>
        <div class="chart-placeholder">
          <span>六维雷达图 (ECharts)</span>
        </div>
      </el-card>

      <!-- 问题列表 -->
      <el-card shadow="hover" style="margin-top: 20px" v-if="reviewResult.issues.length">
        <template #header>
          <span>发现的问题 ({{ reviewResult.issues.length }})</span>
        </template>
        <el-table :data="reviewResult.issues" stripe style="width: 100%">
          <el-table-column prop="type" label="类型" width="100">
            <template #default="{ row }">
              <el-tag
                :type="row.type === 'error' ? 'danger' : row.type === 'warning' ? 'warning' : 'info'"
                size="small"
              >
                {{ row.type === 'error' ? '错误' : row.type === 'warning' ? '警告' : '建议' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="description" label="描述" min-width="300" show-overflow-tooltip />
          <el-table-column prop="location" label="位置" width="150">
            <template #default="{ row }">
              <span v-if="row.location">{{ row.location }}</span>
              <span v-else style="color: var(--sc-text-secondary)">-</span>
            </template>
          </el-table-column>
          <el-table-column prop="severity" label="严重程度" width="120" align="center">
            <template #default="{ row }">
              <el-progress
                :percentage="row.severity * 10"
                :color="severityColor(row.severity)"
                :stroke-width="6"
                :show-text="false"
                style="width: 80px"
              />
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <!-- 建议 -->
      <el-card shadow="hover" style="margin-top: 20px" v-if="reviewResult.suggestions.length">
        <template #header>
          <span>优化建议</span>
        </template>
        <ul class="suggestions-list">
          <li v-for="(s, idx) in reviewResult.suggestions" :key="idx">{{ s }}</li>
        </ul>
      </el-card>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useReviewStore } from '@/stores/review'
import { useChapterStore } from '@/stores/chapter'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'

const route = useRoute()
const reviewStore = useReviewStore()
const chapterStore = useChapterStore()

const projectId = route.params.id as string
const selectedChapter = ref<number | null>(null)
const reviewResult = ref<any>(null)

onMounted(async () => {
  try {
    await chapterStore.fetchChapters(projectId)
    if (chapterStore.chapters.length > 0) {
      selectedChapter.value = chapterStore.chapters[0].chapter_number
    }
  } catch { /* handled by store */ }
})

watch(() => reviewStore.reviewResult, (val) => {
  reviewResult.value = val
})

async function handleReview() {
  if (!selectedChapter.value) return
  try {
    // 先加载章节内容，再提交审查
    const chapter = await chapterStore.fetchChapter(projectId, selectedChapter.value)
    const content = chapter?.content || chapterStore.content || ''
    await reviewStore.reviewChapter(projectId, selectedChapter.value, {
      content,
      context: '',
    })
  } catch { /* handled by store */ }
}

function dimProgressColor(score: number, max: number): string {
  const ratio = score / max
  if (ratio >= 0.8) return '#67c23a'
  if (ratio >= 0.6) return '#e6a23c'
  return '#f56c6c'
}

function severityColor(level: number): string {
  if (level >= 8) return '#f56c6c'
  if (level >= 5) return '#e6a23c'
  return '#409eff'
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

.header-actions {
  display: flex;
  align-items: center;
}

.score-section {
  margin-bottom: 20px;
}

.overall-score {
  text-align: center;
  padding: 12px 0;
}

.dimensions-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}

.dimension-card {
  min-height: 180px;
}

.dim-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}

.dim-label {
  font-weight: 600;
  color: var(--sc-text-primary);
  font-size: 0.95rem;
}

.dim-score {
  font-size: 0.85rem;
  color: var(--sc-text-secondary);
  font-variant-numeric: tabular-nums;
}

.dim-comments {
  margin: 10px 0 0 0;
  padding-left: 18px;
}

.dim-comments li {
  font-size: 0.85rem;
  color: var(--sc-text-secondary);
  line-height: 1.7;
}

.no-comments {
  display: block;
  margin-top: 10px;
  font-size: 0.8rem;
  color: var(--sc-text-tertiary);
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

.suggestions-list {
  margin: 0;
  padding-left: 18px;
}

.suggestions-list li {
  font-size: 0.9rem;
  color: var(--sc-text-secondary);
  line-height: 1.8;
}

.error-state {
  margin-bottom: 20px;
}
</style>
