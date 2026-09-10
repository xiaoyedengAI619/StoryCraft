<template>
  <el-config-provider :locale="locale">
    <div class="app-shell" :class="isDark ? 'dark' : ''">
      <AppSidebar />
      <div class="app-main">
        <div v-if="!online" class="offline-banner">
          网络已断开，部分功能不可用
        </div>
        <AppHeader />
        <el-main class="app-content">
          <ErrorBoundary>
            <router-view />
          </ErrorBoundary>
        </el-main>
      </div>
    </div>
  </el-config-provider>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import type { Language } from 'element-plus/es/locale'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'
import ErrorBoundary from '@/components/common/ErrorBoundary.vue'
import { useTheme } from '@/composables/useTheme'
import { useNetworkStatus } from '@/composables/useNetworkStatus'

// zh-cn.mjs 走的是 dist 路径，模块声明不完整，推断为 Record<string, any>；
// el-config-provider 需要 Language 类型。
const locale = zhCn as unknown as Language
const { isDark } = useTheme()
const { online } = useNetworkStatus()

onMounted(() => {
  useNetworkStatus()
})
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

.offline-banner {
  background: var(--sc-danger);
  color: #fff;
  text-align: center;
  padding: 6px 0;
  font-size: var(--sc-font-size-small);
  flex-shrink: 0;
}
</style>
