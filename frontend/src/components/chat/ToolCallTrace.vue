<template>
  <div class="tool-trace" :class="{ collapsed: !expanded }">
    <div class="trace-header" @click="expanded = !expanded">
      <div class="trace-title">
        <el-icon><Monitor /></el-icon>
        <span>Agent 工具调用</span>
        <el-tag size="small" :type="summaryTag">
          {{ calls.length }} 次
        </el-tag>
      </div>
      <el-icon class="collapse-icon" :class="{ rotated: expanded }">
        <ArrowDown />
      </el-icon>
    </div>

    <div v-show="expanded" class="trace-list">
      <div
        v-for="(call, idx) in calls"
        :key="idx"
        class="trace-item"
        :class="call.status"
      >
        <div
          class="trace-item-header"
          :title="hasDetail(call) ? '点击展开参数与结果' : ''"
          @click="call._expanded = !call._expanded"
        >
          <div class="trace-item-left">
            <span class="trace-perm" :class="'perm-' + (call.permission || 'auto')">
              {{ permLabel(call.permission) }}
            </span>
            <span class="trace-name">{{ call.tool_name }}</span>
            <span v-if="call.duration_ms" class="trace-duration">
              {{ call.duration_ms }}ms
            </span>
          </div>
          <div class="trace-item-right">
            <el-icon
              v-if="call.status === 'running'"
              class="trace-spinner"
            ><Loading /></el-icon>
            <el-icon
              v-else-if="call.status === 'done'"
              class="trace-status-done"
            ><CircleCheckFilled /></el-icon>
            <el-icon
              v-else-if="call.status === 'error'"
              class="trace-status-error"
            ><CircleCloseFilled /></el-icon>
            <el-icon
              v-else-if="call.status === 'unverified'"
              class="trace-status-unverified"
            ><WarningFilled /></el-icon>
            <!-- 有明细时必须给出可展开的提示：以前"已完成"只显示一个对勾，
                 用户根本不知道这一行能点开——参数、结果和正文改动对比就这么被藏住了 -->
            <el-icon
              v-if="hasDetail(call)"
              class="trace-expand"
              :class="{ rotated: call._expanded }"
            ><ArrowDown /></el-icon>
          </div>
        </div>

        <div v-if="call._expanded" class="trace-detail">
          <div v-if="call.args" class="trace-section">
            <span class="trace-section-label">参数：</span>
            <pre class="trace-pre">{{ fmtJson(call.args) }}</pre>
          </div>
          <div v-if="call.result" class="trace-section">
            <span class="trace-section-label">结果：</span>
            <pre class="trace-pre">{{ fmtResult(call.result) }}</pre>
          </div>
          <!-- 正文改动的前后对比：像审代码一样看"改了哪几句" -->
          <DiffCard
            v-if="call.diff"
            :diff="call.diff"
            :title="call.diff_title || '正文修改前后对比'"
          />
        </div>
      </div>

      <div v-if="calls.length === 0" class="trace-empty">
        暂无工具调用记录
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import {
  Monitor, ArrowDown, Loading, CircleCheckFilled, CircleCloseFilled, WarningFilled,
} from '@element-plus/icons-vue'
import DiffCard from '@/components/chat/DiffCard.vue'
import type { DiffReport } from '@/components/chat/DiffCard.vue'

export interface ToolCall {
  tool_name: string
  permission?: 'auto' | 'confirm' | 'double_confirm'
  status: 'running' | 'done' | 'error' | 'unverified'
  args?: Record<string, any>
  result?: string
  duration_ms?: number
  /** 正文改动的前后对比（写入类工具的回执里带） */
  diff?: DiffReport
  diff_title?: string
  _expanded?: boolean
}

const props = withDefaults(defineProps<{
  calls?: ToolCall[]
}>(), {
  calls: () => [],
})

const expanded = ref(true)

const summaryTag = computed(() => {
  const hasError = props.calls.some(c => c.status === 'error')
  const hasRunning = props.calls.some(c => c.status === 'running')
  const hasUnverified = props.calls.some(c => c.status === 'unverified')
  if (hasRunning) return 'warning' as const
  if (hasError) return 'danger' as const
  // 写操作可能已落库但没核验：既不是成功也不是失败，用警告色区分出来
  if (hasUnverified) return 'warning' as const
  return 'info' as const
})

function permLabel(perm?: string) {
  switch (perm) {
    case 'double_confirm': return '!!'
    case 'confirm': return '!'
    default: return 'A'
  }
}

/** 这一行是否有点开才能看到的明细（参数 / 结果 / 改动对比）。 */
function hasDetail(call: ToolCall) {
  if (call.diff) return true
  if (call.result) return true
  return Boolean(call.args && Object.keys(call.args).length > 0)
}

function fmtJson(obj: any) {
  return JSON.stringify(obj, null, 2)
}

function fmtResult(result: string) {
  if (result.length > 300) {
    return result.slice(0, 300) + '\n... [截断]'
  }
  return result
}
</script>

<style scoped>
.tool-trace {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-md);
  overflow: hidden;
}

.trace-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-bottom: 1px solid transparent;
  cursor: pointer;
  transition: border-color var(--sc-transition-fast);
}

.tool-trace:not(.collapsed) .trace-header {
  border-bottom-color: var(--sc-border);
}

.trace-title {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
  font-size: var(--sc-font-size-caption);
  font-weight: 600;
  color: var(--sc-text-primary);
}

.collapse-icon {
  color: var(--sc-text-disabled);
  font-size: 14px;
  transition: transform var(--sc-transition-fast);
}

.collapse-icon.rotated {
  transform: rotate(180deg);
}

/* ---- 列表 ---- */
.trace-list {
  max-height: 400px;
  overflow-y: auto;
}

.trace-item {
  border-bottom: 1px solid var(--sc-border-light);
  transition: background var(--sc-transition-fast);
}

.trace-item:last-child {
  border-bottom: none;
}

.trace-item.running {
  background: rgba(245, 158, 11, 0.06);
}

.trace-item.unverified {
  background: rgba(245, 158, 11, 0.06);
}

.trace-item-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sc-space-xs) var(--sc-space-md);
  cursor: pointer;
  min-height: 32px;
  transition: background var(--sc-transition-fast);
}

/* 悬停反馈：让"这一行能点开"变得可见（否则只有对勾，用户不会去点） */
.trace-item-header:hover {
  background: var(--sc-bg-hover);
}

.trace-item-right {
  display: flex;
  align-items: center;
  gap: 6px;
}

.trace-item-left {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
}

/* 权限标记 */
.trace-perm {
  font-family: var(--sc-font-mono);
  font-size: 10px;
  font-weight: 700;
  padding: 0 5px;
  border-radius: 3px;
  line-height: 16px;
  min-width: 16px;
  text-align: center;
}

.perm-auto {
  background: var(--sc-info-bg);
  color: var(--sc-info);
}

.perm-confirm {
  background: var(--sc-warning-bg);
  color: var(--sc-warning);
}

.perm-double_confirm {
  background: var(--sc-danger-bg);
  color: var(--sc-danger);
}

.trace-name {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-primary);
}

.trace-duration {
  font-family: var(--sc-font-mono);
  font-size: 11px;
  color: var(--sc-text-disabled);
}

.trace-expand {
  color: var(--sc-text-disabled);
  font-size: 12px;
  transition: transform var(--sc-transition-fast);
}

.trace-expand.rotated {
  transform: rotate(180deg);
}

.trace-status-done {
  color: var(--sc-success);
}

.trace-status-error {
  color: var(--sc-danger);
}

.trace-status-unverified {
  color: var(--sc-warning);
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.trace-spinner {
  color: var(--sc-warning);
  animation: spin 1s linear infinite;
}

/* ---- 详情 ---- */
.trace-detail {
  padding: var(--sc-space-xs) var(--sc-space-md) var(--sc-space-sm);
  animation: detailIn 0.12s ease-out;
}

@keyframes detailIn {
  from { opacity: 0; max-height: 0; }
  to { opacity: 1; max-height: 500px; }
}

.trace-section {
  margin-top: var(--sc-space-xs);
}

.trace-section-label {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}

.trace-pre {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  background: var(--sc-bg-hover);
  border-radius: var(--sc-radius-sm);
  padding: var(--sc-space-xs) var(--sc-space-sm);
  margin: 2px 0 0;
  overflow-x: auto;
  max-height: 200px;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-all;
}

.trace-empty {
  text-align: center;
  padding: var(--sc-space-lg);
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
}
</style>
