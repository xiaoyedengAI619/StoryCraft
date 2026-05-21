<template>
  <div v-if="visible" class="loading-overlay">
    <el-skeleton v-if="variant === 'skeleton'" :rows="rows" animated />
    <div v-else class="loading-spinner">
      <el-icon class="is-loading" :size="32"><Loading /></el-icon>
      <p v-if="text" class="loading-text">{{ text }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
withDefaults(defineProps<{
  visible: boolean
  variant?: 'spinner' | 'skeleton'
  rows?: number
  text?: string
}>(), {
  variant: 'spinner',
  rows: 5,
  text: '',
})
</script>

<style scoped>
.loading-overlay {
  padding: var(--sc-space-lg);
}

.loading-spinner {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--sc-space-xl);
  gap: var(--sc-space-md);
}

.loading-text {
  color: var(--sc-text-secondary);
  font-size: 0.9rem;
}
</style>
