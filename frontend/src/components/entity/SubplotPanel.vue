<template>
  <div class="subplot-panel">
    <h3 class="panel-title">子剧情社区</h3>
    <div v-if="communities.length" class="community-list">
      <el-card
        v-for="c in communities"
        :key="c.id"
        shadow="hover"
        class="community-card"
      >
        <div class="community-header">
          <span class="community-name">{{ c.name }}</span>
          <el-tag size="small">{{ c.nodes.length }} 个节点</el-tag>
        </div>
        <div class="community-meta">
          <span>密度: {{ (c.density * 100).toFixed(1) }}%</span>
        </div>
        <p v-if="c.description" class="community-desc">{{ c.description }}</p>
      </el-card>
    </div>
    <div v-else class="panel-empty">
      <span class="empty-text">暂无子剧情检测结果</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { SubplotCommunity } from '@/types'

defineProps<{
  communities: SubplotCommunity[]
}>()
</script>

<style scoped>
.subplot-panel {
  padding: var(--sc-space-md);
}

.panel-title {
  font-size: var(--sc-font-size-h3);
  font-weight: 600;
  margin: 0 0 var(--sc-space-md);
  color: var(--sc-text-primary);
}

.community-list {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-sm);
}

.community-card {
  cursor: default;
}

.community-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}

.community-name {
  font-weight: 600;
  font-size: var(--sc-font-size-body);
  color: var(--sc-text-primary);
}

.community-meta {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  margin-bottom: 4px;
}

.community-desc {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  margin: 4px 0 0;
  line-height: 1.5;
}

.panel-empty {
  padding: var(--sc-space-lg);
  text-align: center;
}

.empty-text {
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
}
</style>
