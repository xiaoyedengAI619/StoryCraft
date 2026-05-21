<template>
  <div class="state-history">
    <el-timeline v-if="statuses.length">
      <el-timeline-item
        v-for="s in statuses"
        :key="s.status_id"
        :timestamp="s.timestamp"
        placement="top"
        :type="s.locked ? 'warning' : 'primary'"
      >
        <div class="timeline-content">
          <div class="timeline-status">
            <el-tag :type="s.locked ? 'warning' : 'primary'" size="small" effect="dark">
              {{ s.status_type }}
            </el-tag>
            <el-icon v-if="s.locked" class="lock-icon"><Lock /></el-icon>
          </div>
          <p class="timeline-value">{{ s.value }}</p>
          <p v-if="s.note" class="timeline-note">{{ s.note }}</p>
          <span v-if="s.chapter_number" class="timeline-chapter">
            第{{ s.chapter_number }}章
          </span>
        </div>
      </el-timeline-item>
    </el-timeline>
    <div v-else class="timeline-empty">
      <span class="empty-text">暂无状态变更记录</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { EntityStatus } from '@/types'

defineProps<{
  statuses: EntityStatus[]
}>()
</script>

<style scoped>
.state-history {
  padding: var(--sc-space-md) 0;
}

.timeline-content {
  padding-bottom: var(--sc-space-sm);
}

.timeline-status {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}

.lock-icon {
  color: var(--sc-warning);
  font-size: 14px;
}

.timeline-value {
  color: var(--sc-text-primary);
  margin: 4px 0;
  font-size: var(--sc-font-size-body);
}

.timeline-note {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
  margin: 2px 0;
}

.timeline-chapter {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.timeline-empty {
  padding: var(--sc-space-xl);
  text-align: center;
}

.empty-text {
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
}
</style>
