<template>
  <slot v-if="!error" />
  <div v-else class="error-boundary">
    <el-result icon="error" :title="title" :sub-title="subTitle">
      <template #extra>
        <el-button type="primary" @click="handleRefresh">刷新页面</el-button>
        <el-button @click="handleReset">重试</el-button>
        <el-button text @click="copyError">复制错误信息</el-button>
      </template>
    </el-result>
  </div>
</template>

<script setup lang="ts">
import { ref, onErrorCaptured } from 'vue'

const error = ref<Error | null>(null)
const title = ref('页面出错了')
const subTitle = ref('发生了未预期的错误，请尝试刷新或重试')

onErrorCaptured((err: Error) => {
  error.value = err
  subTitle.value = err.message || '发生了未预期的错误'
  // 阻止错误继续向上传播（已在本组件处理）
  return false
})

function handleReset() {
  error.value = null
}

function handleRefresh() {
  window.location.reload()
}

async function copyError() {
  try {
    await navigator.clipboard.writeText(error.value?.stack || error.value?.message || '')
  } catch {
    // clipboard 不可用时静默
  }
}
</script>

<style scoped>
.error-boundary {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 300px;
  padding: var(--sc-space-xl);
}
</style>
