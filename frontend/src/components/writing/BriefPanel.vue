<template>
  <div class="brief-panel" v-if="visible">
    <div class="brief-panel-header">
      <h3 class="brief-panel-title">写作简报</h3>
      <div class="brief-panel-actions">
        <el-button
          text
          size="small"
          @click="toggleCollapseAll"
        >
          {{ allExpanded ? '全部收起' : '全部展开' }}
        </el-button>
        <el-button
          text
          size="small"
          @click="$emit('hide')"
          :icon="'Close'"
        >
        </el-button>
      </div>
    </div>

    <div class="brief-panel-body" v-loading="!brief">
      <template v-if="brief">
        <BriefCard
          title="核心任务"
          :content="brief.core_task"
          :defaultOpen="true"
        />
        <BriefCard
          title="钩子策略"
          :content="brief.hook_strategy"
        />
        <BriefCard
          title="角色约束"
          :content="brief.character_constraints"
        />
        <BriefCard
          title="场景约束"
          :content="brief.scene_constraints"
        />
        <BriefCard
          title="世界观约束"
          :content="brief.world_constraints"
        />
        <BriefCard
          title="时间约束"
          :content="brief.time_constraints"
        />
        <BriefCard
          title="风格指南"
          :content="brief.style_guide"
        />
        <BriefCard
          title="连续性 & 伏笔"
          :content="brief.continuity_foreshadowing"
        />
        <BriefCard
          title="追读力目标"
          :content="brief.reading_power_target"
        />
        <BriefCard
          title="节奏控制"
          :content="brief.rhythm_control"
        />
      </template>
      <div v-else class="brief-empty-state">
        <el-icon :size="32" color="var(--sc-text-disabled)">
          <Document />
        </el-icon>
        <p>尚未生成写作简报</p>
        <p class="brief-empty-hint">点击生成按钮，AI 将为当前章节生成详细写作指导</p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import type { WritingBrief } from '@/types'
import BriefCard from './BriefCard.vue'

const props = defineProps<{
  brief: WritingBrief | null
  visible: boolean
}>()

defineEmits<{
  hide: []
}>()

const allExpanded = ref(false)

function toggleCollapseAll() {
  allExpanded.value = !allExpanded.value
  // 通过切换 defaultOpen 无法直接控制所有 BriefCard
  // 使用 DOM 操作或重新渲染的方式
  const collapses = document.querySelectorAll('.brief-panel .el-collapse-item')
  collapses.forEach((item: any) => {
    const header = item.querySelector('.el-collapse-item__header')
    if (header) {
      if (allExpanded.value) {
        if (!item.classList.contains('is-active')) {
          header.click()
        }
      } else {
        if (item.classList.contains('is-active')) {
          header.click()
        }
      }
    }
  })
}
</script>

<style scoped>
.brief-panel {
  width: var(--sc-panel-width);
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--sc-sidebar-bg);
  border-left: 1px solid var(--sc-border);
  overflow: hidden;
}

.brief-panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-bottom: 1px solid var(--sc-border-light);
  min-height: 44px;
  flex-shrink: 0;
}

.brief-panel-title {
  margin: 0;
  font-size: var(--sc-font-size-caption);
  font-weight: 600;
  color: var(--sc-text-primary);
}

.brief-panel-actions {
  display: flex;
  gap: var(--sc-space-xs);
}

.brief-panel-body {
  flex: 1;
  overflow-y: auto;
  padding: var(--sc-space-sm);
}

.brief-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: var(--sc-text-disabled);
  text-align: center;
  padding: var(--sc-space-xl);
}

.brief-empty-state p {
  margin: var(--sc-space-sm) 0 0;
  font-size: var(--sc-font-size-caption);
}

.brief-empty-hint {
  font-size: var(--sc-font-size-small) !important;
  color: var(--sc-text-placeholder);
}
</style>
