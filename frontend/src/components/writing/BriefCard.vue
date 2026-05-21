<template>
  <div class="brief-card">
    <el-collapse v-model="activeNames">
      <el-collapse-item :name="title" :disabled="!hasContent">
        <template #title>
          <span class="brief-card-title">{{ title }}</span>
          <el-tag v-if="!hasContent" size="small" type="info" class="empty-tag">暂无</el-tag>
        </template>
        <div class="brief-card-body">
          <!-- 字符串内容 -->
          <p v-if="typeof content === 'string'" class="brief-text">{{ content }}</p>

          <!-- 对象内容 - 递归渲染键值对 -->
          <template v-else-if="typeof content === 'object' && content !== null">
            <!-- 数组内容 -->
            <template v-if="Array.isArray(content)">
              <div v-if="content.length === 0" class="brief-empty">暂无数据</div>
              <div v-else v-for="(item, idx) in content" :key="idx" class="brief-array-item">
                <div v-if="typeof item === 'string'" class="brief-text">{{ idx + 1 }}. {{ item }}</div>
                <div v-else class="brief-object">
                  <div v-for="(val, key) in item" :key="key" class="brief-field">
                    <span class="brief-field-key">{{ formatKey(String(key)) }}</span>
                    <span class="brief-field-value">{{ formatValue(val) }}</span>
                  </div>
                </div>
              </div>
            </template>
            <!-- 普通对象 -->
            <template v-else>
              <div v-for="(val, key) in content" :key="key" class="brief-field">
                <span class="brief-field-key">{{ formatKey(String(key)) }}</span>
                <span class="brief-field-value">{{ formatValue(val) }}</span>
              </div>
            </template>
          </template>

          <!-- 空值 -->
          <div v-else class="brief-empty">暂无数据</div>
        </div>
      </el-collapse-item>
    </el-collapse>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  title: string
  content: any
  defaultOpen?: boolean
}>(), {
  defaultOpen: false,
})

const activeNames = computed(() => {
  return props.defaultOpen ? [props.title] : []
})

const hasContent = computed(() => {
  if (props.content === null || props.content === undefined) return false
  if (typeof props.content === 'string') return props.content.trim().length > 0
  if (Array.isArray(props.content)) return props.content.length > 0
  if (typeof props.content === 'object') return Object.keys(props.content).length > 0
  return false
})

// 字段名中文映射
const keyLabelMap: Record<string, string> = {
  entity_id: '实体ID',
  name: '名称',
  must_appear: '必须出场',
  goal_this_chapter: '本章目标',
  status_requirement: '状态要求',
  dialogue_tone: '对话语气',
  location_entity_id: '场景实体ID',
  location_name: '场景名称',
  time_of_day: '时间',
  weather: '天气',
  atmosphere: '氛围',
  rule_name: '规则名',
  constraint: '约束',
  priority: '优先级',
  constraint_type: '约束类型',
  timepoint: '时间点',
  description: '描述',
  pov: '视角',
  prose_style: '文风',
  sentence_pacing: '句法节奏',
  dialogue_ratio: '对话占比',
  description_density: '描写密度',
  callback_items: '回收伏笔',
  new_planting: '新伏笔',
  continuity_checks: '连贯性检查',
  from_chapter: '来源章节',
  foreshadowing_id: '伏笔ID',
  content: '内容',
  resolution_type: '回收方式',
  target_chapter: '目标章节',
  importance: '重要性',
  overall_score: '总体追读力',
  opening_power: '开篇力度',
  mid_chapter_power: '中段力度',
  closing_power: '结尾力度',
  strategies: '策略',
  chapter_tempo: '章节节奏',
  action_ratio: '动作占比',
  dialogue_ratio_target: '对话占比目标',
  description_ratio: '描写占比',
  word_count_target: '目标字数',
}

function formatKey(key: string): string {
  return keyLabelMap[key] || key
}

function formatValue(val: any): string {
  if (typeof val === 'boolean') {
    return val ? '是' : '否'
  }
  if (val === null || val === undefined) {
    return '—'
  }
  if (typeof val === 'number') {
    if (keyLabelMap[String(val)]) return keyLabelMap[String(val)]
    if (val <= 1 && val >= 0) return `${Math.round(val * 100)}%`
    return String(val)
  }
  if (Array.isArray(val)) {
    return val.map(v => formatValue(v)).join('；')
  }
  return String(val)
}
</script>

<style scoped>
.brief-card {
  margin-bottom: 2px;
}

.brief-card :deep(.el-collapse-item__header) {
  background: var(--sc-bg-elevated);
  border: none;
  padding: 0 var(--sc-space-sm);
  height: 36px;
  line-height: 36px;
  color: var(--sc-text-primary);
  font-size: var(--sc-font-size-caption);
  font-weight: 500;
}

.brief-card :deep(.el-collapse-item__wrap) {
  background: transparent;
  border: none;
}

.brief-card :deep(.el-collapse-item__content) {
  padding: var(--sc-space-sm) var(--sc-space-md) var(--sc-space-md);
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-small);
}

.brief-card-title {
  flex: 1;
}

.empty-tag {
  margin-left: var(--sc-space-sm);
}

.brief-card-body {
  line-height: 1.6;
}

.brief-text {
  margin: 0;
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-small);
}

.brief-field {
  display: flex;
  gap: var(--sc-space-sm);
  margin-bottom: 4px;
}

.brief-field-key {
  color: var(--sc-text-disabled);
  min-width: 80px;
  flex-shrink: 0;
}

.brief-field-value {
  color: var(--sc-text-secondary);
  word-break: break-word;
}

.brief-array-item {
  margin-bottom: var(--sc-space-sm);
  padding-bottom: var(--sc-space-sm);
  border-bottom: 1px solid var(--sc-border-light);
}

.brief-array-item:last-child {
  border-bottom: none;
  margin-bottom: 0;
}

.brief-object {
  padding-left: var(--sc-space-sm);
  border-left: 2px solid var(--sc-primary-bg);
}

.brief-empty {
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-small);
}
</style>
