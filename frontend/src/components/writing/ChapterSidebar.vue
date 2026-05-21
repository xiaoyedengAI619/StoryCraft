<template>
  <div class="chapter-sidebar">
    <div class="sidebar-header">
      <h4 class="sidebar-title">章节列表</h4>
      <span class="chapter-count">{{ chapters.length }} 章</span>
    </div>

    <div class="chapter-list" ref="chapterListRef">
      <div v-if="chapters.length === 0" class="empty-list">
        <el-icon :size="20" color="var(--sc-text-disabled)">
          <Document />
        </el-icon>
        <p>暂无章节</p>
      </div>

      <template v-for="group in groupedChapters" :key="group.label">
        <div class="volume-header">{{ group.label }}</div>
        <div
          v-for="chapter in group.chapters"
          :key="chapter.chapter_id"
          class="chapter-item"
          :class="{
            'is-active': chapter.chapter_number === currentChapterNum,
          }"
          @click="$emit('select', chapter.chapter_number)"
          :data-chapter-num="chapter.chapter_number"
        >
          <span class="chapter-drag-handle" title="拖动排序">
            <el-icon :size="12"><Rank /></el-icon>
          </span>
          <span class="chapter-number">第{{ chapter.chapter_number }}章</span>
          <span class="chapter-title-text" :title="chapter.title">{{ chapter.title || '未命名' }}</span>
          <span class="chapter-status">
            <el-icon v-if="chapter.status === 'completed' || chapter.status === 'reviewed'" color="var(--sc-success)" :size="14">
              <CircleCheck />
            </el-icon>
            <span v-else class="status-dot"></span>
          </span>
        </div>
      </template>
    </div>

    <div class="sidebar-footer">
      <el-button
        text
        size="small"
        class="add-chapter-btn"
        @click="handleAddChapter"
        :icon="'Plus'"
      >
        添加章节
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import type { Chapter } from '@/types'
import Sortable from 'sortablejs'

const props = defineProps<{
  chapters: Chapter[]
  currentChapterNum: number
}>()

const emit = defineEmits<{
  select: [chapterNumber: number]
  reorder: [newOrder: number[]]
  addChapter: []
}>()

const chapterListRef = ref<HTMLElement | null>(null)
let sortableInstance: Sortable | null = null

// 将章节按卷分组（简单按chapter_number范围模拟分组）
const groupedChapters = computed(() => {
  const sorted = [...props.chapters].sort((a, b) => a.chapter_number - b.chapter_number)
  if (sorted.length === 0) return []

  // 按每10章一个卷来分组
  const groups: { label: string; chapters: Chapter[] }[] = []
  const groupSize = 10

  for (let i = 0; i < sorted.length; i += groupSize) {
    const groupChapters = sorted.slice(i, i + groupSize)
    const startNum = groupChapters[0].chapter_number
    const endNum = groupChapters[groupChapters.length - 1].chapter_number
    groups.push({
      label: `第 ${Math.floor(i / groupSize) + 1} 卷`,
      chapters: groupChapters,
    })
  }

  return groups
})

function handleAddChapter() {
  emit('addChapter')
}

function initSortable() {
  if (!chapterListRef.value) return

  sortableInstance = new Sortable(chapterListRef.value, {
    draggable: '.chapter-item',
    handle: '.chapter-drag-handle',
    animation: 200,
    easing: 'cubic-bezier(0.25, 0.46, 0.45, 0.94)',
    onEnd: (evt) => {
      const newOrder: number[] = []
      const items = chapterListRef.value!.querySelectorAll('.chapter-item')
      items.forEach((item) => {
        const num = parseInt(item.getAttribute('data-chapter-num') || '0')
        if (num > 0) newOrder.push(num)
      })
      emit('reorder', newOrder)
    },
  })
}

function destroySortable() {
  if (sortableInstance) {
    sortableInstance.destroy()
    sortableInstance = null
  }
}

watch(() => props.chapters.length, async () => {
  await nextTick()
  destroySortable()
  initSortable()
})

onMounted(() => {
  nextTick(() => initSortable())
})

onUnmounted(() => {
  destroySortable()
})
</script>

<style scoped>
.chapter-sidebar {
  width: 240px;
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--sc-sidebar-bg);
  border-right: 1px solid var(--sc-border);
  overflow: hidden;
}

.sidebar-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-bottom: 1px solid var(--sc-border-light);
  min-height: 44px;
  flex-shrink: 0;
}

.sidebar-title {
  margin: 0;
  font-size: var(--sc-font-size-caption);
  font-weight: 600;
  color: var(--sc-text-primary);
}

.chapter-count {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
  background: var(--sc-bg-hover);
  padding: 2px 8px;
  border-radius: 10px;
}

.chapter-list {
  flex: 1;
  overflow-y: auto;
  padding: var(--sc-space-sm) 0;
}

.empty-list {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--sc-space-xl);
  color: var(--sc-text-disabled);
  gap: var(--sc-space-sm);
  font-size: var(--sc-font-size-caption);
}

.empty-list p {
  margin: 0;
}

.volume-header {
  padding: var(--sc-space-xs) var(--sc-space-md);
  font-size: var(--sc-font-size-small);
  font-weight: 600;
  color: var(--sc-text-disabled);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  margin-top: var(--sc-space-sm);
}

.volume-header:first-child {
  margin-top: 0;
}

.chapter-item {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
  padding: var(--sc-space-xs) var(--sc-space-md);
  cursor: pointer;
  transition: background var(--sc-transition-fast);
  border-left: 2px solid transparent;
  min-height: 32px;
}

.chapter-item:hover {
  background: var(--sc-bg-hover);
}

.chapter-item.is-active {
  background: var(--sc-primary-bg);
  border-left-color: var(--sc-primary);
}

.chapter-item.is-active .chapter-number,
.chapter-item.is-active .chapter-title-text {
  color: var(--sc-primary-light);
}

.chapter-drag-handle {
  cursor: grab;
  color: var(--sc-text-disabled);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  opacity: 0.4;
  transition: opacity var(--sc-transition-fast);
}

.chapter-item:hover .chapter-drag-handle {
  opacity: 1;
}

.chapter-drag-handle:active {
  cursor: grabbing;
}

.chapter-number {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
  white-space: nowrap;
  flex-shrink: 0;
  min-width: 42px;
}

.chapter-title-text {
  flex: 1;
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chapter-status {
  flex-shrink: 0;
  display: flex;
  align-items: center;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--sc-text-disabled);
}

.sidebar-footer {
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-top: 1px solid var(--sc-border-light);
  flex-shrink: 0;
}

.add-chapter-btn {
  width: 100%;
  color: var(--sc-text-secondary);
  justify-content: center;
}
</style>
