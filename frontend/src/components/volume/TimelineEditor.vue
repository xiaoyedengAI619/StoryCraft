<template>
  <div class="timeline-editor">
    <el-timeline v-if="entries.length">
      <el-timeline-item
        v-for="(entry, i) in entries"
        :key="entry.entry_id || i"
        :timestamp="`第${entry.chapter_number}章`"
        placement="top"
        type="primary"
      >
        <el-card shadow="hover" class="timeline-card">
          <template #header>
            <div class="timeline-card-header">
              <el-tag size="small">{{ entry.timepoint }}</el-tag>
              <span class="timeline-event">{{ entry.event }}</span>
              <el-button type="danger" :icon="'Delete'" circle size="small" @click="removeEntry(i)" />
            </div>
          </template>
          <div class="timeline-card-body">
            <div class="timeline-field">
              <span class="field-label">时长:</span>
              <el-input v-model="entry.duration" size="small" style="width: 150px" placeholder="如: 3天" />
            </div>
            <div class="timeline-field">
              <span class="field-label">焦点角色:</span>
              <el-input v-model="characterInput[i]" size="small" style="width: 200px"
                placeholder="输入后按回车添加"
                @keyup.enter.prevent="addCharacter(i, characterInput[i])"
              />
              <div v-if="entry.character_focus?.length" style="display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px">
                <el-tag
                  v-for="(c, ci) in entry.character_focus"
                  :key="ci"
                  closable
                  size="small"
                  @close="entry.character_focus!.splice(ci, 1)"
                >
                  {{ c }}
                </el-tag>
              </div>
            </div>
          </div>
        </el-card>
      </el-timeline-item>
    </el-timeline>
    <div v-else class="timeline-empty">
      <span class="empty-text">暂无时间线条目</span>
    </div>

    <div class="timeline-actions">
      <el-button size="small" @click="addEntry">+ 添加时间点</el-button>
      <el-button type="primary" size="small" :loading="saving" @click="handleSave">保存</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import type { TimelineEntry } from '@/types'

const props = defineProps<{
  modelValue: TimelineEntry[]
  saving?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [entries: TimelineEntry[]]
  save: [entries: TimelineEntry[]]
}>()

const entries = ref<TimelineEntry[]>(JSON.parse(JSON.stringify(props.modelValue || [])))
const characterInput = ref<string[]>(entries.value.map(() => ''))

function addEntry() {
  entries.value.push({
    entry_id: `entry_${Date.now()}`,
    chapter_number: entries.value.length + 1,
    timepoint: '',
    event: '',
    duration: '',
    character_focus: [],
  })
  characterInput.value.push('')
}

function removeEntry(index: number) {
  entries.value.splice(index, 1)
  characterInput.value.splice(index, 1)
}

function addCharacter(index: number, name: string) {
  if (!name.trim()) return
  if (!entries.value[index].character_focus) {
    entries.value[index].character_focus = []
  }
  if (!entries.value[index].character_focus!.includes(name.trim())) {
    entries.value[index].character_focus!.push(name.trim())
  }
  characterInput.value[index] = ''
}

function handleSave() {
  emit('update:modelValue', entries.value)
  emit('save', entries.value)
}
</script>

<style scoped>
.timeline-editor {
  padding: var(--sc-space-md) 0;
}

.timeline-card {
  margin-bottom: 0;
}

.timeline-card-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.timeline-event {
  flex: 1;
  font-weight: 600;
}

.timeline-card-body {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-sm);
}

.timeline-field {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.field-label {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  width: 70px;
  flex-shrink: 0;
}

.timeline-empty {
  padding: var(--sc-space-xl);
  text-align: center;
}

.empty-text {
  color: var(--sc-text-disabled);
}

.timeline-actions {
  display: flex;
  justify-content: space-between;
  margin-top: var(--sc-space-md);
}
</style>
