<template>
  <div class="beatsheet-editor">
    <el-table :data="beats" stripe style="width: 100%">
      <el-table-column prop="chapter" label="章节" width="90">
        <template #default="{ row }">
          <el-input v-model="row.chapter" size="small" />
        </template>
      </el-table-column>
      <el-table-column prop="type" label="类型" width="110">
        <template #default="{ row }">
          <el-select v-model="row.type" size="small" style="width: 100%">
            <el-option v-for="t in BEAT_TYPES" :key="t" :label="t" :value="t" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column prop="event" label="事件" min-width="200">
        <template #default="{ row }">
          <el-input v-model="row.event" size="small" />
        </template>
      </el-table-column>
      <el-table-column prop="resolution" label="结果 / 收束" min-width="200">
        <template #default="{ row }">
          <el-input v-model="row.resolution" size="small" />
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
/**
 * 节拍表编辑器 —— 编辑 VolumeDetail.vue 使用的本地 Beat 模型。
 *
 * 注意：早期版本按另一套字段（beat_id / chapter_number / title / summary /
 * purpose / pov_character / location / word_count_estimate）编写，而后端
 * GET /volumes/{id}/beats 返回的是扁平节拍表（crisis_chain / mid_reversal /
 * lowest_point / payoff），前端在 VolumeDetail.vue:loadBeats() 里转换成本模型。
 * 该组件当前未被任何页面引用，此处按真实契约对齐以保持类型自洽。
 */
import { ref } from 'vue'
import type { Beat } from '@/types'

const BEAT_TYPES: Beat['type'][] = ['危机', '反转', '至暗', '回报']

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
  beats.value.push({
    id: beats.value.length + 100,
    type: '危机',
    event: '',
    resolution: '',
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
