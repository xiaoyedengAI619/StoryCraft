<template>
  <div class="chapter-list">
    <div class="cl-header">
      <span class="cl-title">章节列表</span>
      <span v-if="chapters.length" class="cl-count">{{ chapters.length }} 章</span>
    </div>

    <div class="cl-items">
      <!-- 章节数 > 50 用虚拟滚动 -->
      <RecycleScroller
        v-if="sortedChapters.length > 50"
        :items="sortedChapters"
        :item-size="44"
        key-field="chapter_id"
        v-slot="{ item }"
      >
        <div
          :class="['cl-item', { active: item.chapter_number === activeNum }]"
          @click="$emit('select', item.chapter_number)"
        >
          <div class="cl-item-left">
            <span class="cl-num">{{ item.chapter_number }}</span>
            <div class="cl-info">
              <span class="cl-item-title">{{ item.title || `第${item.chapter_number}章` }}</span>
              <span class="cl-word-count" v-if="item.word_count">{{ item.word_count.toLocaleString() }} 字</span>
            </div>
          </div>
          <el-icon v-if="statusIcon(item.status)" :class="'cl-status-' + item.status">
            <component :is="statusIcon(item.status)" />
          </el-icon>
        </div>
      </RecycleScroller>

      <!-- 普通列表 -->
      <template v-else>
        <div
          v-for="ch in sortedChapters"
          :key="ch.chapter_id || ch.chapter_number"
          :class="['cl-item', { active: ch.chapter_number === activeNum }]"
          @click="$emit('select', ch.chapter_number)"
        >
          <div class="cl-item-left">
            <span class="cl-num">{{ ch.chapter_number }}</span>
            <div class="cl-info">
              <span class="cl-item-title">{{ ch.title || `第${ch.chapter_number}章` }}</span>
              <span class="cl-word-count" v-if="ch.word_count">{{ ch.word_count.toLocaleString() }} 字</span>
            </div>
          </div>
          <el-icon v-if="statusIcon(ch.status)" :class="'cl-status-' + ch.status">
            <component :is="statusIcon(ch.status)" />
          </el-icon>
        </div>
      </template>

      <div v-if="chapters.length === 0" class="cl-empty">
        暂无章节
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Edit, Document, Check, Warning } from '@element-plus/icons-vue'
import { RecycleScroller } from 'vue-virtual-scroller'
import 'vue-virtual-scroller/dist/vue-virtual-scroller.css'
import type { Chapter } from '@/types'

const props = defineProps<{
  chapters: Chapter[]
  activeNum: number
}>()

defineEmits<{
  select: [chapterNumber: number]
}>()

const sortedChapters = computed(() => {
  return [...props.chapters].sort((a, b) => a.chapter_number - b.chapter_number)
})

function statusIcon(status: string) {
  switch (status) {
    case 'writing': return Edit
    case 'completed': return Check
    case 'reviewed': return Document
    case 'draft': return Warning
    default: return null
  }
}
</script>

<style scoped>
.chapter-list {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--sc-bg-elevated);
  border-right: 1px solid var(--sc-border);
}

.cl-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-bottom: 1px solid var(--sc-border);
  flex-shrink: 0;
}

.cl-title {
  font-size: var(--sc-font-size-caption);
  font-weight: 600;
  color: var(--sc-text-primary);
}

.cl-count {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.cl-items {
  flex: 1;
  overflow-y: auto;
  padding: var(--sc-space-xs) 0;
}

.cl-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sc-space-xs) var(--sc-space-md);
  cursor: pointer;
  transition: background var(--sc-transition-fast);
  border-left: 2px solid transparent;
  min-height: 44px;
}

.cl-item:hover {
  background: var(--sc-bg-hover);
}

.cl-item.active {
  background: var(--sc-primary-bg);
  border-left-color: var(--sc-primary);
}

.cl-item-left {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  min-width: 0;
}

.cl-num {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  font-weight: 600;
  color: var(--sc-text-disabled);
  min-width: 24px;
  text-align: center;
}

.cl-item.active .cl-num {
  color: var(--sc-primary);
}

.cl-info {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.cl-item-title {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cl-word-count {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.cl-status-writing { color: var(--sc-warning); }
.cl-status-completed { color: var(--sc-success); }
.cl-status-reviewed { color: var(--sc-info); }
.cl-status-draft { color: var(--sc-text-disabled); }

.cl-empty {
  padding: var(--sc-space-xl);
  text-align: center;
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
}
</style>
