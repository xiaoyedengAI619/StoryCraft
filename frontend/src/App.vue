<template>
  <el-config-provider :locale="locale" :theme="isDark ? 'dark' : 'light'">
    <div class="app-shell">
      <AppSidebar />
      <div class="app-main">
        <AppHeader />
        <el-main class="app-content">
          <router-view />
        </el-main>
      </div>
    </div>
  </el-config-provider>
</template>

<script setup lang="ts">
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'
import { useTheme } from '@/composables/useTheme'

const locale = zhCn
const { isDark } = useTheme()
</script>

<style scoped>
.app-shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

.app-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: var(--sc-bg-base);
}

.app-content {
  flex: 1;
  overflow-y: auto;
  padding: 0;
  background: var(--sc-bg-base);
}
</style>
