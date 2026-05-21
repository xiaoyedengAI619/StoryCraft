<template>
  <div class="outline-tree">
    <el-tree
      :data="treeData"
      node-key="id"
      default-expand-all
      :props="{ label: 'label', children: 'children' }"
      highlight-current
    >
      <template #default="{ data }">
        <span class="tree-node" @click="$emit('nodeClick', data)">
          <el-tag v-if="data.type === 'volume'" size="small" type="primary">{{ data.label }}</el-tag>
          <span v-else class="chapter-node">
            <el-icon v-if="data.status === 'completed'" class="node-done"><CircleCheckFilled /></el-icon>
            <el-icon v-else-if="data.status === 'writing'" class="node-active"><Edit /></el-icon>
            <span>{{ data.label }}</span>
          </span>
        </span>
      </template>
    </el-tree>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { Volume, Chapter } from '@/types'

const props = defineProps<{
  volumes: Volume[]
  chapters: Chapter[]
}>()

defineEmits<{
  nodeClick: [data: any]
}>()

interface TreeNode {
  id: string
  label: string
  type: 'volume' | 'chapter'
  status?: string
  children?: TreeNode[]
  chapterNumber?: number
}

const treeData = computed<TreeNode[]>(() => {
  if (!props.volumes.length) {
    // No volumes, return chapters directly
    return props.chapters.map(ch => ({
      id: `ch_${ch.chapter_number}`,
      label: `第${ch.chapter_number}章: ${ch.title || '未命名'}`,
      type: 'chapter' as const,
      status: ch.status,
      chapterNumber: ch.chapter_number,
    }))
  }

  return props.volumes.map(vol => {
    const volChapters = props.chapters.filter(
      ch => ch.chapter_number >= vol.volume_number * 10 - 9 && ch.chapter_number <= vol.volume_number * 10
    )
    return {
      id: `vol_${vol.volume_id}`,
      label: `第${vol.volume_number}卷: ${vol.title}`,
      type: 'volume' as const,
      children: volChapters.map(ch => ({
        id: `ch_${ch.chapter_number}`,
        label: `第${ch.chapter_number}章: ${ch.title || '未命名'}`,
        type: 'chapter' as const,
        status: ch.status,
        chapterNumber: ch.chapter_number,
      })),
    }
  })
})
</script>

<style scoped>
.outline-tree {
  padding: var(--sc-space-xs);
}

.tree-node {
  display: flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
}

.chapter-node {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-primary);
}

.node-done {
  color: var(--sc-success);
}

.node-active {
  color: var(--sc-primary);
}
</style>
