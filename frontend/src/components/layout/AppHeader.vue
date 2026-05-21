<template>
  <header class="app-header">
    <div class="header-left">
      <button
        class="toggle-btn"
        @click="appStore.toggleSidebar()"
        :aria-label="appStore.sidebarCollapsed ? '展开侧边栏' : '折叠侧边栏'"
      >
        <el-icon :size="20">
          <Fold v-if="!appStore.sidebarCollapsed" />
          <Expand v-else />
        </el-icon>
      </button>

      <!-- 面包屑（深度 ≥3 层时显示） -->
      <nav v-if="appStore.breadcrumbs.length >= 3" class="app-breadcrumb" aria-label="面包屑导航">
        <template v-for="(item, i) in appStore.breadcrumbs" :key="i">
          <span v-if="i > 0" class="breadcrumb-sep">/</span>
          <router-link
            v-if="item.path"
            :to="item.path"
            class="breadcrumb-link"
          >
            {{ item.title }}
          </router-link>
          <span v-else class="breadcrumb-current">{{ item.title }}</span>
        </template>
      </nav>

      <h1 v-else class="header-title">
        {{ appStore.breadcrumbs[appStore.breadcrumbs.length - 1]?.title || 'StoryCraft' }}
      </h1>
    </div>

    <div class="header-right">
      <!-- 项目切换 -->
      <el-select
        v-if="appStore.currentProjectId"
        :model-value="appStore.currentProjectId"
        size="small"
        class="project-switcher"
        placeholder="切换项目"
        @change="(val: string) => navigateToProject(val)"
      >
        <el-option
          v-for="p in projectStore.projects"
          :key="p.project_id"
          :label="p.title"
          :value="p.project_id"
        />
      </el-select>

      <!-- 主题 -->
      <button
        class="toggle-btn"
        @click="toggleTheme()"
        :aria-label="isDark ? '切换亮色模式' : '切换暗色模式'"
        :title="isDark ? '切换亮色模式' : '切换暗色模式'"
      >
        <el-icon :size="20">
          <Sunny v-if="isDark" />
          <Moon v-else />
        </el-icon>
      </button>

      <!-- 移动端汉堡 -->
      <button
        v-if="appStore.isMobile"
        class="toggle-btn mobile-menu-btn"
        @click="appStore.toggleSidebar()"
        aria-label="菜单"
      >
        <el-icon :size="20"><Menu /></el-icon>
      </button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { useProjectStore } from '@/stores/project'
import { useTheme } from '@/composables/useTheme'

const router = useRouter()
const appStore = useAppStore()
const projectStore = useProjectStore()
const { isDark, toggleTheme } = useTheme()

function navigateToProject(projectId: string) {
  appStore.setCurrentProject(projectId)
  router.push(`/project/${projectId}`)
}
</script>

<style scoped>
.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: var(--sc-header-height);
  padding: 0 var(--sc-space-lg);
  background: var(--sc-header-bg);
  backdrop-filter: var(--sc-header-blur);
  border-bottom: 1px solid var(--sc-border);
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: var(--sc-space-md);
  min-width: 0;
}

.header-title {
  font-size: var(--sc-font-size-h2);
  font-weight: 700;
  color: var(--sc-text-primary);
  margin: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.toggle-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border: none;
  border-radius: var(--sc-radius-md);
  background: transparent;
  color: var(--sc-text-secondary);
  cursor: pointer;
  transition: all var(--sc-transition-fast);
}
.toggle-btn:hover {
  background: var(--sc-bg-hover);
  color: var(--sc-text-primary);
}

/* 面包屑 */
.app-breadcrumb {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--sc-font-size-caption);
}

.breadcrumb-link {
  color: var(--sc-text-secondary);
  text-decoration: none;
  transition: color var(--sc-transition-fast);
}
.breadcrumb-link:hover {
  color: var(--sc-primary);
}

.breadcrumb-current {
  color: var(--sc-text-primary);
  font-weight: 600;
}

.breadcrumb-sep {
  color: var(--sc-text-disabled);
}

.header-right {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
}

.project-switcher {
  width: 180px;
}

@media (max-width: 768px) {
  .project-switcher {
    width: 140px;
  }
}
</style>
