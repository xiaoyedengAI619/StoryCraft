<template>
  <el-aside :width="sidebarWidth + 'px'" class="app-sidebar">
    <!-- 品牌区 -->
    <div class="sidebar-brand" :class="{ collapsed: appStore.sidebarCollapsed }">
      <div class="brand-icon">
        <svg width="28" height="28" viewBox="0 0 28 28" fill="none">
          <rect width="28" height="28" rx="8" fill="var(--sc-primary)"/>
          <path d="M7 9h14M7 14h10M7 19h14" stroke="#fff" stroke-width="2" stroke-linecap="round"/>
        </svg>
      </div>
      <span v-show="!appStore.sidebarCollapsed" class="brand-text">StoryCraft</span>
    </div>

    <!-- 导航菜单 -->
    <nav class="sidebar-nav">
      <router-link to="/" class="nav-item" :class="{ active: $route.path === '/' }">
        <el-icon :size="20"><HomeFilled /></el-icon>
        <span v-show="!appStore.sidebarCollapsed" class="nav-label">项目总览</span>
      </router-link>

      <router-link to="/project/new" class="nav-item" :class="{ active: $route.path === '/project/new' }">
        <el-icon :size="20"><Plus /></el-icon>
        <span v-show="!appStore.sidebarCollapsed" class="nav-label">创建项目</span>
      </router-link>

      <!-- 项目内导航 --->
      <template v-if="appStore.currentProjectId">
        <div class="nav-divider" />

        <router-link
          v-for="item in projectNav"
          :key="item.path"
          :to="`/project/${appStore.currentProjectId}${item.path}`"
          class="nav-item"
          :class="{ active: $route.path.endsWith(item.path) || (item.path === '' && $route.path === `/project/${appStore.currentProjectId}`) }"
        >
          <el-icon :size="20"><component :is="item.icon" /></el-icon>
          <span v-show="!appStore.sidebarCollapsed" class="nav-label">{{ item.label }}</span>
          <el-badge
            v-if="item.badge && !appStore.sidebarCollapsed"
            :value="item.badge"
            class="nav-badge"
          />
        </router-link>
      </template>
    </nav>

    <!-- 底部 -->
    <div class="sidebar-footer" v-show="!appStore.sidebarCollapsed">
      <span class="footer-version">v2.0</span>
    </div>
  </el-aside>
</template>

<script setup lang="ts">
import { computed, h } from 'vue'
import { useAppStore } from '@/stores/app'
import { useFeatureFlags } from '@/composables/useFeatureFlags'

const appStore = useAppStore()
const { isEnabled } = useFeatureFlags()

const sidebarWidth = computed(() => appStore.sidebarWidth)

const projectNav = [
  { path: '', label: 'Hub 总览', icon: 'Odometer' },
  { path: '/write', label: '写作', icon: 'Edit', badge: '' },
  { path: '/outline', label: '大纲', icon: 'List' },
  { path: '/chapter-outline', label: '章纲', icon: 'Tickets' },
  { path: '/volumes', label: '分卷', icon: 'Collection' },
  { path: '/characters', label: '角色', icon: 'UserFilled' },
  { path: '/world', label: '世界观', icon: 'Globe' },
  { path: '/conversations', label: '对话', icon: 'ChatDotSquare' },
  isEnabled('diagnostics') ? { path: '/diagnostics', label: '诊断', icon: 'WarningFilled' } : null,
  { path: '/settings', label: '设置', icon: 'Setting' },
].filter(Boolean) as { path: string; label: string; icon: string; badge?: string }[]
</script>

<style scoped>
.app-sidebar {
  background: var(--sc-sidebar-bg);
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: width var(--sc-transition);
  box-shadow: var(--sc-shadow-sidebar);
  user-select: none;
}

.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 18px 16px;
  border-bottom: 1px solid var(--sc-border);
}
.sidebar-brand.collapsed {
  justify-content: center;
  padding: 18px 0;
}

.brand-icon {
  display: flex;
  align-items: center;
  flex-shrink: 0;
}

.brand-text {
  font-size: 18px;
  font-weight: 700;
  color: #fff;
  white-space: nowrap;
  letter-spacing: -0.02em;
}

.sidebar-nav {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  height: 44px;
  border-radius: var(--sc-radius-md);
  color: var(--sc-sidebar-text);
  text-decoration: none;
  cursor: pointer;
  transition: all var(--sc-transition-fast);
  position: relative;
}
.nav-item:hover {
  background: var(--sc-sidebar-hover);
  color: var(--sc-text-primary);
}
.nav-item.active {
  background: var(--sc-primary);
  color: #fff;
}

.nav-label {
  font-size: 14px;
  white-space: nowrap;
}

.nav-badge {
  margin-left: auto;
}

.nav-divider {
  height: 1px;
  background: var(--sc-border);
  margin: 8px 12px;
}

.sidebar-footer {
  padding: 12px 16px;
  border-top: 1px solid var(--sc-border);
}

.footer-version {
  font-size: 11px;
  color: var(--sc-text-disabled);
}
</style>
