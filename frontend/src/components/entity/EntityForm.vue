<template>
  <el-form
    ref="formRef"
    :model="form"
    :rules="rules"
    label-position="top"
    @submit.prevent="handleSubmit"
  >
    <el-form-item label="名称" prop="name">
      <el-input v-model="form.name" placeholder="输入实体名称" />
    </el-form-item>

    <el-form-item label="类型" prop="type">
      <el-select v-model="form.type" style="width: 100%">
        <el-option label="角色" value="character" />
        <el-option label="地点" value="location" />
        <el-option label="物品" value="item" />
        <el-option label="势力" value="faction" />
      </el-select>
    </el-form-item>

    <el-form-item label="描述">
      <el-input
        v-model="form.description"
        type="textarea"
        :rows="3"
        placeholder="描述该实体的基本信息"
      />
    </el-form-item>

    <el-form-item label="别名">
      <el-input
        v-model="aliasInput"
        placeholder="输入别名后按回车添加"
        @keyup.enter.prevent="addAlias"
      />
      <div v-if="form.aliases.length" style="margin-top: 8px; display: flex; flex-wrap: wrap; gap: 8px">
        <el-tag
          v-for="(a, i) in form.aliases"
          :key="i"
          closable
          @close="form.aliases.splice(i, 1)"
        >
          {{ a }}
        </el-tag>
      </div>
    </el-form-item>

    <el-form-item v-if="type === 'character'" label="属性">
      <div v-for="(attr, i) in form.attributes" :key="i" class="attr-row">
        <el-input v-model="attr.name" placeholder="属性名" style="width: 30%" />
        <el-input v-model="attr.value" placeholder="属性值" style="width: 60%" />
        <el-button type="danger" :icon="'Delete'" circle size="small" @click="form.attributes.splice(i, 1)" />
      </div>
      <el-button size="small" @click="form.attributes.push({ name: '', value: '' })" style="margin-top: 8px">
        + 添加属性
      </el-button>
    </el-form-item>

    <el-form-item>
      <el-button type="primary" :loading="loading" @click="handleSubmit">
        {{ submitLabel }}
      </el-button>
      <el-button @click="$emit('cancel')">取消</el-button>
    </el-form-item>
  </el-form>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import type { FormInstance } from 'element-plus'
import type { EntityCreateRequest, EntityType } from '@/types'

const props = withDefaults(defineProps<{
  type?: EntityType
  initialData?: Partial<EntityCreateRequest>
  loading?: boolean
  submitLabel?: string
}>(), {
  type: 'character',
  loading: false,
  submitLabel: '创建',
})

const emit = defineEmits<{
  submit: [data: EntityCreateRequest]
  cancel: []
}>()

const formRef = ref<FormInstance>()
const aliasInput = ref('')

const form = reactive<EntityCreateRequest & { aliases: string[]; attributes: { name: string; value: string }[] }>({
  name: props.initialData?.name || '',
  type: props.initialData?.type || props.type,
  description: props.initialData?.description || '',
  aliases: props.initialData?.aliases || [],
  attributes: (props.initialData?.attributes || []).map(a => typeof a === 'string' ? { name: '', value: a } : a),
})

const rules = {
  name: [{ required: true, message: '请输入名称', trigger: 'blur' }],
  type: [{ required: true, message: '请选择类型', trigger: 'change' }],
}

function addAlias() {
  const val = aliasInput.value.trim()
  if (val && !form.aliases.includes(val)) {
    form.aliases.push(val)
  }
  aliasInput.value = ''
}

function handleSubmit() {
  formRef.value?.validate((valid) => {
    if (valid) {
      emit('submit', {
        name: form.name,
        type: form.type,
        description: form.description,
        aliases: form.aliases,
        attributes: form.attributes.filter(a => a.name),
      })
    }
  })
}
</script>

<style scoped>
.attr-row {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
  align-items: center;
}
</style>
