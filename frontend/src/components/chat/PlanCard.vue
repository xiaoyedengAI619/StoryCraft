<template>
  <div class="plan-card" :class="{ expanded: isExpanded }">
    <div class="plan-header" @click="toggleExpand">
      <div class="plan-step">
        <span class="step-number">{{ stepNumber }}</span>
        <span class="step-title">{{ title }}</span>
      </div>
      <div class="plan-meta">
        <el-tag v-if="statusTag" :type="statusTag.type" size="small">
          {{ statusTag.label }}
        </el-tag>
        <el-icon v-if="description" class="expand-icon" :class="{ rotated: isExpanded }">
          <ArrowDown />
        </el-icon>
      </div>
    </div>

    <div v-if="showProgress" class="plan-progress">
      <el-progress
        :percentage="progress"
        :stroke-width="4"
        :status="progressStatus"
        :show-text="false"
      />
    </div>

    <div v-if="isExpanded && description" class="plan-body">
      <div class="plan-desc">{{ description }}</div>
      <div v-if="errorMsg" class="plan-error">
        <el-icon><WarningFilled /></el-icon>
        {{ errorMsg }}
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { ArrowDown, WarningFilled } from '@element-plus/icons-vue'
import type { TagType } from '@/types'

export interface PlanStepStatus {
  status: 'pending' | 'in_progress' | 'completed' | 'error' | 'unverified'
  progress?: number  // 0-100
}

const props = withDefaults(defineProps<{
  stepNumber: number
  title: string
  description?: string
  status?: 'pending' | 'in_progress' | 'completed' | 'error' | 'unverified'
  progress?: number
  errorMsg?: string
}>(), {
  status: 'pending',
  progress: 0,
})

const isExpanded = ref(false)

const statusTag = computed<{ type: TagType; label: string } | null>(() => {
  switch (props.status) {
    case 'pending': return { type: 'info', label: '等待中' }
    case 'in_progress': return { type: 'warning', label: '执行中' }
    case 'completed': return { type: 'success', label: '已完成' }
    case 'error': return { type: 'danger', label: '出错' }
    // 写操作可能已落库但没回读到确认：既不能显示"已完成"，也不能显示"出错"
    case 'unverified': return { type: 'warning', label: '待核验' }
    default: return null
  }
})

const showProgress = computed(() => {
  return props.status === 'in_progress' && props.progress > 0
})

const progressStatus = computed(() => {
  return props.status === 'error' ? 'exception' : undefined
})

function toggleExpand() {
  if (props.description) {
    isExpanded.value = !isExpanded.value
  }
}
</script>

<style scoped>
.plan-card {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-md);
  overflow: hidden;
  transition: border-color var(--sc-transition-fast);
}

.plan-card:hover {
  border-color: var(--sc-border-light);
}

.plan-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sc-space-sm) var(--sc-space-md);
  cursor: pointer;
  min-height: 36px;
}

.plan-step {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
}

.step-number {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  background: var(--sc-primary-bg);
  color: var(--sc-primary-light);
  padding: 1px 8px;
  border-radius: 10px;
  min-width: 24px;
  text-align: center;
}

.step-title {
  font-size: var(--sc-font-size-caption);
  font-weight: 600;
  color: var(--sc-text-primary);
}

.plan-meta {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
}

.expand-icon {
  color: var(--sc-text-disabled);
  font-size: 14px;
  transition: transform var(--sc-transition-fast);
}

.expand-icon.rotated {
  transform: rotate(180deg);
}

.plan-progress {
  padding: 0 var(--sc-space-md) var(--sc-space-xs);
}

.plan-body {
  padding: 0 var(--sc-space-md) var(--sc-space-md);
  animation: expandIn 0.15s ease-out;
}

@keyframes expandIn {
  /* 只做淡入+位移：以前用 max-height 收尾会写死在 200px，
     步骤详情（目标参数 + 结果摘要）超过这个高度会被裁掉 */
  from { opacity: 0; transform: translateY(-2px); }
  to { opacity: 1; transform: none; }
}

.plan-desc {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  /* 详情是多行的（状态 / 目标 / 结果各一行），必须保留换行 */
  white-space: pre-line;
  overflow-wrap: anywhere;
}

.plan-error {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
  margin-top: var(--sc-space-xs);
  padding: var(--sc-space-xs) var(--sc-space-sm);
  background: var(--sc-danger-bg);
  color: var(--sc-danger);
  font-size: var(--sc-font-size-small);
  border-radius: var(--sc-radius-sm);
}
</style>
