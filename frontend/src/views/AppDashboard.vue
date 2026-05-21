<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">项目总览</h1>
      <el-button type="primary" @click="$router.push('/project/new')" round>
        + 新建项目
      </el-button>
    </div>

    <!-- 加载中 -->
    <div v-if="projectStore.loading" class="sc-loading-wrap">
      <el-icon class="is-loading" :size="32"><Loading /></el-icon>
      <p>加载中...</p>
    </div>

    <!-- 错误 -->
    <div v-else-if="projectStore.error" class="sc-error-wrap">
      <p>{{ projectStore.error }}</p>
      <el-button type="primary" @click="projectStore.fetchProjects()">重试</el-button>
    </div>

    <!-- 内容 -->
    <template v-else>
      <!-- 快速统计 -->
      <div class="sc-stat-row">
        <el-card class="sc-stat-card">
          <el-statistic title="项目总数" :value="projectStore.projects.length" />
        </el-card>
        <el-card class="sc-stat-card">
          <el-statistic
            title="已完成"
            :value="projectStore.projects.filter(p => p.status === 'completed').length"
          />
        </el-card>
        <el-card class="sc-stat-card">
          <el-statistic
            title="创作中"
            :value="projectStore.projects.filter(p => p.status === 'writing' || p.status === 'created').length"
          />
        </el-card>
        <el-card class="sc-stat-card">
          <el-statistic
            title="总章节数"
            :value="projectStore.projects.reduce((sum, p) => sum + (p.current_chapter || 0), 0)"
          />
        </el-card>
      </div>

      <!-- 空状态 -->
      <el-empty
        v-if="projectStore.projects.length === 0"
        description="还没有项目，创建一个开始吧！"
        :image-size="140"
      >
        <el-button type="primary" @click="$router.push('/project/new')">创建项目</el-button>
      </el-empty>

      <!-- 项目卡片网格 -->
      <div v-else class="sc-card-grid-3">
        <el-card
          v-for="project in projectStore.projects"
          :key="project.project_id"
          class="sc-project-card"
          shadow="hover"
          @click="$router.push(`/project/${project.project_id}`)"
        >
          <div class="sc-project-card__header">
            <h3 class="sc-project-card__title">{{ project.title }}</h3>
            <el-tag
              :type="getStatusTagType(project.status)"
              size="small"
              effect="dark"
            >
              {{ getStatusText(project.status) }}
            </el-tag>
          </div>
          <p class="sc-project-card__genre">
            <el-tag size="small" effect="plain">{{ project.genre || '未设定' }}</el-tag>
          </p>
          <p v-if="project.description" class="sc-project-card__desc">
            {{ project.description }}
          </p>
          <div class="sc-project-card__progress">
            <el-progress
              :percentage="getProgress(project)"
              :stroke-width="6"
              color="var(--sc-primary)"
            />
            <span class="sc-project-card__progress-text">
              {{ project.current_chapter || 0 }} / {{ project.total_chapters || '?' }} 章
            </span>
          </div>
          <div class="sc-project-card__footer">
            <span class="sc-project-card__time">更新于 {{ formatDate(project.updated_at) }}</span>
          </div>
        </el-card>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { Loading } from '@element-plus/icons-vue'
import { useProjectStore } from '@/stores/project'
import type { Project } from '@/types'

const projectStore = useProjectStore()

onMounted(() => {
  projectStore.fetchProjects()
})

function getStatusTagType(status: string): 'success' | 'warning' | 'info' | 'danger' | '' {
  const map: Record<string, 'success' | 'warning' | 'info' | 'danger' | ''> = {
    completed: 'success',
    writing: '',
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

function getProgress(project: Project): number {
  if (!project.total_chapters || project.total_chapters === 0) return 0
  return Math.round((project.current_chapter / project.total_chapters) * 100)
}

function formatDate(dateStr: string): string {
  if (!dateStr) return '--'
  const d = new Date(dateStr)
  return d.toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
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

.sc-card-grid-3 {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--sc-space-md);
}

.sc-project-card {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  cursor: pointer;
  transition: transform var(--sc-transition), box-shadow var(--sc-transition);
}

.sc-project-card:hover {
  transform: translateY(-4px);
}

.sc-project-card__header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: var(--sc-space-sm);
}

.sc-project-card__title {
  font-size: var(--sc-font-size-h3);
  color: var(--sc-text-primary);
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  margin-right: var(--sc-space-sm);
}

.sc-project-card__genre {
  margin-bottom: var(--sc-space-sm);
}

.sc-project-card__desc {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
  margin-bottom: var(--sc-space-md);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  line-height: 1.5;
  min-height: 2em;
}

.sc-project-card__progress {
  margin-bottom: var(--sc-space-sm);
}

.sc-project-card__progress-text {
  display: block;
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  margin-top: 4px;
}

.sc-project-card__footer {
  padding-top: var(--sc-space-sm);
  border-top: 1px solid var(--sc-border-light);
}

.sc-project-card__time {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

/* 响应式 */
@media (max-width: 1200px) {
  .sc-card-grid-3 {
    grid-template-columns: repeat(2, 1fr);
  }
  .sc-stat-row {
    grid-template-columns: repeat(2, 1fr);
  }
}

@media (max-width: 768px) {
  .sc-card-grid-3 {
    grid-template-columns: 1fr;
  }
  .sc-stat-row {
    grid-template-columns: 1fr;
  }
}
</style>
