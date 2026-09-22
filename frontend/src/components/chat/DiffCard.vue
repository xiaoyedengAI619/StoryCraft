<template>
  <div class="diff-card">
    <div class="diff-header" @click="expanded = !expanded">
      <div class="diff-title">
        <el-icon><DocumentCopy /></el-icon>
        <span>{{ title }}</span>
        <el-tag size="small" type="success">+{{ diff.added_chars }} 字</el-tag>
        <el-tag size="small" type="danger">-{{ diff.removed_chars }} 字</el-tag>
        <span class="diff-size">{{ diff.before_chars }} → {{ diff.after_chars }} 字</span>
      </div>
      <el-icon class="diff-toggle" :class="{ rotated: expanded }"><ArrowDown /></el-icon>
    </div>

    <div v-show="expanded" class="diff-body">
      <div v-if="!diff.lines.length" class="diff-empty">没有可展示的差异</div>
      <div
        v-for="(line, idx) in diff.lines"
        :key="idx"
        class="diff-line"
        :class="lineClass(line.op)"
      >
        <span class="diff-sign">{{ sign(line.op) }}</span>
        <span class="diff-text">{{ line.text || '（空行）' }}</span>
      </div>

      <!-- 行内对照：中文长段落里"段内改了哪几个字" -->
      <div v-if="expandedPairs.length" class="diff-pairs">
        <div class="diff-pairs-title">逐句对照（改了的地方）</div>
        <div v-for="(pair, idx) in expandedPairs" :key="idx" class="diff-pair">
          <div class="diff-pair-row">
            <span class="diff-sign diff-sign-old">-</span>
            <span class="diff-text">
              <span
                v-for="(seg, si) in pair.segments"
                :key="'o' + si"
                :class="segClass(seg.op, 'old')"
              >{{ seg.text }}</span>
            </span>
          </div>
          <div class="diff-pair-row">
            <span class="diff-sign diff-sign-new">+</span>
            <span class="diff-text">
              <span
                v-for="(seg, si) in pair.segments"
                :key="'n' + si"
                :class="segClass(seg.op, 'new')"
              >{{ seg.text }}</span>
            </span>
          </div>
        </div>
      </div>

      <div v-if="diff.truncated" class="diff-truncated">
        对比过长已截断；完整对比可用版本对比接口查看
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowDown, DocumentCopy } from '@element-plus/icons-vue'

export interface DiffSegment {
  op: string  // '=' | '-' | '+'
  text: string
}

export interface DiffPair {
  old: string
  new: string
  segments: DiffSegment[]
}

export interface DiffReport {
  before_chars: number
  after_chars: number
  added_chars: number
  removed_chars: number
  added_lines: number
  removed_lines: number
  lines: { op: string; text: string }[]
  pairs: DiffPair[]
  truncated: boolean
}

const props = withDefaults(defineProps<{
  diff: DiffReport
  title?: string
}>(), {
  title: '正文修改前后对比',
})

// 改动小的时候默认展开（用户就是要看改了什么）；改动大时先收起，避免刷屏
const expanded = ref(props.diff.lines.length <= 40)
const expandedPairs = computed(() => props.diff.pairs.slice(0, 8))

function lineClass(op: string) {
  if (op === '+') return 'diff-line-add'
  if (op === '-') return 'diff-line-del'
  return 'diff-line-ctx'
}

function sign(op: string) {
  return op === '+' || op === '-' ? op : ''
}

function segClass(op: string, side: 'old' | 'new') {
  if (op === '=') return 'seg-same'
  if (op === '-') return side === 'old' ? 'seg-del' : 'seg-hidden'
  if (op === '+') return side === 'new' ? 'seg-add' : 'seg-hidden'
  return ''
}
</script>

<style scoped>
.diff-card {
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-md);
  background: var(--sc-bg-card);
  overflow: hidden;
  margin-top: var(--sc-space-xs);
}

.diff-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sc-space-xs);
  padding: var(--sc-space-xs) var(--sc-space-sm);
  cursor: pointer;
}

.diff-title {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-primary);
  flex-wrap: wrap;
}

.diff-size {
  font-family: var(--sc-font-mono);
  font-size: 11px;
  color: var(--sc-text-disabled);
}

.diff-toggle {
  color: var(--sc-text-disabled);
  font-size: 14px;
  transition: transform var(--sc-transition-fast);
}

.diff-toggle.rotated {
  transform: rotate(180deg);
}

.diff-body {
  border-top: 1px solid var(--sc-border);
  max-height: 360px;
  overflow-y: auto;
  padding: var(--sc-space-xs) 0;
}

.diff-line {
  display: flex;
  gap: var(--sc-space-xs);
  padding: 0 var(--sc-space-sm);
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}

.diff-sign {
  flex: 0 0 10px;
  color: var(--sc-text-disabled);
  user-select: none;
}

.diff-line-add {
  background: rgba(34, 197, 94, 0.12);
  color: var(--sc-success, #22c55e);
}

.diff-line-del {
  background: rgba(239, 68, 68, 0.12);
  color: var(--sc-danger, #ef4444);
}

.diff-line-ctx {
  color: var(--sc-text-secondary);
}

.diff-pairs {
  margin-top: var(--sc-space-sm);
  padding: var(--sc-space-xs) var(--sc-space-sm);
  border-top: 1px dashed var(--sc-border);
}

.diff-pairs-title {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
  margin-bottom: var(--sc-space-xs);
}

.diff-pair {
  margin-bottom: var(--sc-space-xs);
}

.diff-pair-row {
  display: flex;
  gap: var(--sc-space-xs);
  font-size: var(--sc-font-size-small);
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-all;
}

.diff-sign-old { color: var(--sc-danger, #ef4444); }
.diff-sign-new { color: var(--sc-success, #22c55e); }

.seg-same { color: var(--sc-text-secondary); }
.seg-del { background: rgba(239, 68, 68, 0.2); color: var(--sc-danger, #ef4444); }
.seg-add { background: rgba(34, 197, 94, 0.2); color: var(--sc-success, #22c55e); }
.seg-hidden { display: none; }

.diff-truncated,
.diff-empty {
  padding: var(--sc-space-xs) var(--sc-space-sm);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
}
</style>
