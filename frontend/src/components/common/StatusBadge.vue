<template>
  <el-tag
    :type="tagType"
    :effect="locked ? 'dark' : 'light'"
    :size="size"
    :hit="locked"
  >
    <el-icon v-if="locked" style="margin-right: 4px"><Lock /></el-icon>
    {{ label }}
  </el-tag>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  status: string
  locked?: boolean
  size?: 'small' | 'default' | 'large'
}>(), {
  locked: false,
  size: 'default',
})

const label = computed(() => props.status || '未知')

const tagType = computed(() => {
  const s = (props.status || '').toLowerCase()
  if (s.includes('正常') || s.includes('健康') || s.includes('活跃')) return 'success'
  if (s.includes('受伤') || s.includes('危险') || s.includes('死亡')) return 'danger'
  if (s.includes('警告') || s.includes('锁定') || s.includes('封印')) return 'warning'
  if (s.includes('修炼') || s.includes('突破')) return 'primary'
  return 'info'
})
</script>
