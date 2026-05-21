<template>
  <div class="beatsheet-editor">
    <el-table :data="beats" stripe style="width: 100%">
      <el-table-column prop="chapter_number" label="章节" width="70" />
      <el-table-column prop="title" label="节拍标题" min-width="120">
        <template #default="{ row }">
          <el-input v-model="row.title" size="small" />
        </template>
      </el-table-column>
      <el-table-column prop="summary" label="摘要" min-width="180">
        <template #default="{ row }">
          <el-input v-model="row.summary" size="small" />
        </template>
      </el-table-column>
      <el-table-column prop="purpose" label="目的" min-width="120">
        <template #default="{ row }">
          <el-input v-model="row.purpose" size="small" />
        </template>
      </el-table-column>
      <el-table-column prop="pov_character" label="视角" width="100">
        <template #default="{ row }">
          <el-input v-model="row.pov_character" size="small" />
        </template>
      </el-table-column>
      <el-table-column prop="location" label="地点" width="100">
        <template #default="{ row }">
          <el-input v-model="row.location" size="small" />
        </template>
      </el-table-column>
      <el-table-column prop="word_count_estimate" label="预估字数" width="100">
        <template #default="{ row }">
          <el-input-number v-model="row.word_count_estimate" size="small" :min="500" :step="500" controls-position="right" style="width: 100%" />
        </template>
      </el-table-column>
      <el-table-column label="" width="50">
        <template #default="{ $index }">
          <el-button type="danger" :icon="'Delete'" circle size="small" @click="removeBeat($index)" />
        </template>
      </el-table-column>
    </el-table>

    <div class="beatsheet-actions">
      <el-button size="small" @click="addBeat">
        + 添加节拍
      </el-button>
      <el-button type="primary" size="small" :loading="saving" @click="handleSave">
        保存
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import type { Beat } from '@/types'

const props = defineProps<{
  modelValue: Beat[]
  saving?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [beats: Beat[]]
  save: [beats: Beat[]]
}>()

const beats = ref<Beat[]>(JSON.parse(JSON.stringify(props.modelValue || [])))

function addBeat() {
  const nextNum = beats.value.length + 1
  beats.value.push({
    beat_id: `beat_${Date.now()}`,
    chapter_number: nextNum,
    title: '',
    summary: '',
    purpose: '',
    pov_character: '',
    location: '',
    word_count_estimate: 2000,
  })
}

function removeBeat(index: number) {
  beats.value.splice(index, 1)
}

function handleSave() {
  emit('update:modelValue', beats.value)
  emit('save', beats.value)
}
</script>

<style scoped>
.beatsheet-editor {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-md);
}

.beatsheet-actions {
  display: flex;
  justify-content: space-between;
}
</style>
