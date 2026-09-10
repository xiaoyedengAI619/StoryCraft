<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">
        {{ projectStore.currentProject?.title || '加载中...' }}
      </h1>
      <el-tag
        v-if="projectStore.currentProject"
        :type="getStatusTagType(projectStore.currentProject.status)"
        size="large"
        effect="dark"
      >
        {{ getStatusText(projectStore.currentProject.status) }}
      </el-tag>
    </div>

    <!-- 加载中 -->
    <div v-if="loading" class="sc-loading-wrap">
      <el-icon class="is-loading" :size="32"><Loading /></el-icon>
      <p>加载中...</p>
    </div>

    <template v-else-if="projectStore.currentProject">
      <!-- 统计卡片行 -->
      <div class="sc-stat-row">
        <el-card class="sc-stat-card">
          <el-statistic title="章节数" :value="chapters.length">
            <template #suffix>
              <span class="sc-stat-suffix">章</span>
            </template>
          </el-statistic>
        </el-card>
        <el-card class="sc-stat-card">
          <el-statistic title="角色/实体数" :value="entityCount">
            <template #suffix>
              <span class="sc-stat-suffix">个</span>
            </template>
          </el-statistic>
        </el-card>
        <el-card class="sc-stat-card">
          <el-statistic
            title="追读力"
            :value="projectState?.reading_power ?? 0"
            :value-style="{ visibility: projectState ? 'visible' : 'hidden' }"
          >
            <template #suffix>
              <span class="sc-stat-suffix">{{ projectState ? '分' : '--' }}</span>
            </template>
          </el-statistic>
        </el-card>
        <el-card class="sc-stat-card">
          <el-statistic
            title="活跃支线"
            :value="projectState?.active_strands ?? 0"
            :value-style="{ visibility: projectState ? 'visible' : 'hidden' }"
          >
            <template #suffix>
              <span class="sc-stat-suffix">{{ projectState ? '条' : '--' }}</span>
            </template>
          </el-statistic>
        </el-card>
      </div>

      <!-- 最近章节 -->
      <el-card class="sc-section-card">
        <template #header>
          <div class="sc-section-card__header">
            <span>最近章节</span>
            <el-button text type="primary" @click="goToWrite">查看全部</el-button>
          </div>
        </template>
        <el-empty v-if="chapters.length === 0" description="暂无章节" :image-size="80" />
        <el-table v-else :data="recentChapters" stripe style="width: 100%">
          <el-table-column prop="chapter_number" label="章节" width="80" align="center" />
          <el-table-column prop="title" label="标题" min-width="200" show-overflow-tooltip />
          <el-table-column prop="word_count" label="字数" width="100" align="right" />
          <el-table-column prop="status" label="状态" width="110" align="center">
            <template #default="{ row }">
              <el-tag :type="getChapterStatusTag(row.status)" size="small" effect="dark">
                {{ getChapterStatusText(row.status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="更新于" width="160" align="center">
            <template #default="{ row }">
              <span class="sc-time-text">{{ formatDate(row.updated_at) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <!-- 快捷操作 -->
      <el-card class="sc-section-card">
        <template #header>
          <span>快捷操作</span>
        </template>
        <div class="sc-quick-actions">
          <el-button type="primary" :icon="Edit" @click="goToWrite">开始写作</el-button>
          <el-button :icon="Document" @click="goToOutline">大纲</el-button>
          <el-button :icon="Tickets" @click="goToChapterOutline">章纲</el-button>
          <el-button :icon="Document" @click="goToDetailedOutline">细纲</el-button>
          <el-button :icon="User" @click="goToCharacters">角色管理</el-button>
          <el-button :icon="Monitor" @click="goToDiagnostics">诊断面板</el-button>
        </div>
      </el-card>
    </template>

    <!-- 错误 -->
    <div v-else class="sc-error-wrap">
      <p>加载项目失败</p>
      <el-button type="primary" @click="$router.push('/')">返回项目列表</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Loading, Edit, Document, Tickets, User, Monitor } from '@element-plus/icons-vue'
import { useProjectStore } from '@/stores/project'
import { useStateStore } from '@/stores/state'
import { useChapterStore } from '@/stores/chapter'
import { useEntityStore } from '@/stores/entity'
import type { Chapter, ProjectStateVars, TagType } from '@/types'

const route = useRoute()
const router = useRouter()
const projectStore = useProjectStore()
const stateStore = useStateStore()
const chapterStore = useChapterStore()
const entityStore = useEntityStore()

const loading = ref(true)
const projectState = ref<ProjectStateVars | null>(null)
const chapters = ref<Chapter[]>([])
const entityCount = ref(0)

onMounted(async () => {
  const projectId = route.params.id as string
  try {
    await projectStore.fetchProject(projectId)
    const [stateResult, chapterResult, entityResult] = await Promise.allSettled([
      stateStore.fetchProjectState(projectId),
      chapterStore.fetchChapters(projectId),
      entityStore.fetchEntities(projectId),
    ])
    if (stateResult.status === 'fulfilled') projectState.value = stateResult.value ?? null
    if (chapterResult.status === 'fulfilled') chapters.value = chapterStore.chapters
    if (entityResult.status === 'fulfilled') entityCount.value = entityStore.entities.length
  } catch {
    // fetchProject handles errors internally
  } finally {
    loading.value = false
  }
})

const recentChapters = computed(() => {
  return [...chapters.value]
    .sort((a, b) => b.chapter_number - a.chapter_number)
    .slice(0, 5)
})

function getStatusTagType(status: string): TagType {
  const map: Record<string, TagType> = {
    completed: 'success',
    writing: 'primary',
    draft: 'info',
    archived: 'danger',
  }
  return map[status] || 'info'
}

function getStatusText(status: string): string {
  const map: Record<string, string> = {
    draft: '草稿',
    writing: '写作中',
    completed: '已完成',
    archived: '已归档',
  }
  return map[status] || status
}

function getChapterStatusTag(status: string): TagType {
  const map: Record<string, TagType> = {
    completed: 'success',
    reviewed: 'primary',
    writing: 'warning',
    draft: 'info',
  }
  return map[status] || 'info'
}

function getChapterStatusText(status: string): string {
  const map: Record<string, string> = {
    draft: '草稿',
    writing: '写作中',
    completed: '已完成',
    reviewed: '已审查',
  }
  return map[status] || status
}

function formatDate(dateStr: string): string {
  if (!dateStr) return '--'
  const d = new Date(dateStr)
  return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function goToWrite() {
  router.push(`/project/${route.params.id}/write`)
}
function goToOutline() {
  router.push(`/project/${route.params.id}/outline`)
}
function goToChapterOutline() {
  router.push(`/project/${route.params.id}/chapter-outline`)
}
function goToDetailedOutline() {
  router.push(`/project/${route.params.id}/detailed-outline`)
}
function goToCharacters() {
  router.push(`/project/${route.params.id}/characters`)
}
function goToDiagnostics() {
  router.push(`/project/${route.params.id}/diagnostics`)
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

.sc-loading-wrap,
.sc-error-wrap {
  text-align: center;
  padding: var(--sc-space-2xl) 0;
  color: var(--sc-text-secondary);
}

.sc-error-wrap p {
  margin-bottom: var(--sc-space-md);
}

.sc-stat-row {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--sc-space-md);
  margin-bottom: var(--sc-space-lg);
}

.sc-stat-card {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
}

.sc-stat-card :deep(.el-statistic__head) {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
}

.sc-stat-card :deep(.el-statistic__number) {
  color: var(--sc-text-primary);
  font-size: 24px;
}

.sc-stat-suffix {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  margin-left: 2px;
}

.sc-section-card {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  margin-bottom: var(--sc-space-md);
}

.sc-section-card__header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.sc-time-text {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.sc-quick-actions {
  display: flex;
  gap: var(--sc-space-sm);
  flex-wrap: wrap;
}

/* 响应式 */
@media (max-width: 1200px) {
  .sc-stat-row {
    grid-template-columns: repeat(2, 1fr);
  }
}

@media (max-width: 768px) {
  .sc-stat-row {
    grid-template-columns: 1fr;
  }
}
</style>
