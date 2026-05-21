<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">创建新项目</h1>
    </div>

    <el-card class="sc-wizard-card">
      <!-- 步骤条 -->
      <el-steps :active="activeStep" finish-status="success" align-center class="sc-wizard-steps">
        <el-step title="基本信息" />
        <el-step title="创作设定" />
        <el-step title="目标设定" />
      </el-steps>

      <!-- 步骤 1：基本信息 -->
      <el-form
        v-show="activeStep === 0"
        ref="formRef1"
        :model="form"
        :rules="rules1"
        label-position="top"
        class="sc-wizard-form"
      >
        <el-form-item label="项目标题" prop="title">
          <el-input
            v-model="form.title"
            placeholder="例如：剑道至尊"
            maxlength="100"
            show-word-limit
          />
        </el-form-item>

        <el-form-item label="题材类型" prop="genre">
          <el-select v-model="form.genre" placeholder="请选择题材" filterable style="width: 100%">
            <el-option
              v-for="g in GENRE_OPTIONS"
              :key="g"
              :label="g"
              :value="g"
            />
          </el-select>
        </el-form-item>

        <el-form-item label="时空背景" prop="time_setting">
          <el-select v-model="form.time_setting" placeholder="请选择时空背景" style="width: 100%">
            <el-option
              v-for="t in TIME_SETTING_OPTIONS"
              :key="t"
              :label="t"
              :value="t"
            />
          </el-select>
        </el-form-item>

        <el-form-item label="项目描述" prop="description">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="4"
            placeholder="简要描述你的小说主题、背景和核心情节..."
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
      </el-form>

      <!-- 步骤 2：创作设定 -->
      <el-form
        v-show="activeStep === 1"
        ref="formRef2"
        :model="form"
        :rules="rules2"
        label-position="top"
        class="sc-wizard-form"
      >
        <el-form-item label="世界观设定" prop="world_setting">
          <el-input
            v-model="form.world_setting"
            type="textarea"
            :rows="3"
            placeholder="例如：修仙世界，以灵气为根基，分九境..."
            maxlength="1000"
            show-word-limit
          />
          <span class="sc-form-hint">描述小说的世界观、力量体系、物理法则等</span>
        </el-form-item>

        <el-form-item label="自定义规则" prop="custom_rules">
          <el-input
            v-model="form.custom_rules"
            type="textarea"
            :rows="3"
            placeholder="例如：主角不能使用传送技能；反派智商不低于主角..."
            maxlength="1000"
            show-word-limit
          />
          <span class="sc-form-hint">AI 生成时必须遵守的规则</span>
        </el-form-item>

        <el-form-item label="情节标签" prop="tags">
          <el-input
            v-model="tagsInput"
            placeholder="输入标签后按回车添加，如：重生、逆袭、争霸"
            @keydown.enter.prevent="addTag"
          />
          <div class="sc-tags-wrap">
            <el-tag
              v-for="(tag, idx) in form.tags"
              :key="idx"
              closable
              class="sc-tag"
              @close="removeTag(idx)"
            >
              {{ tag }}
            </el-tag>
          </div>
        </el-form-item>

        <el-form-item label="情绪标签" prop="emotion_tags">
          <el-input
            v-model="emotionInput"
            placeholder="输入情绪标签后按回车添加，如：爽文、热血、虐心"
            @keydown.enter.prevent="addEmotionTag"
          />
          <div class="sc-tags-wrap">
            <el-tag
              v-for="(tag, idx) in form.emotion_tags"
              :key="idx"
              type="warning"
              closable
              class="sc-tag"
              @close="removeEmotionTag(idx)"
            >
              {{ tag }}
            </el-tag>
          </div>
        </el-form-item>

        <el-form-item label="创造性参数 (temperature)" prop="temperature">
          <el-slider
            v-model="form.temperature"
            :min="0"
            :max="2"
            :step="0.1"
            show-input
            :show-input-controls="false"
          />
          <span class="sc-form-hint">值越高生成越有创意，越低越稳定。推荐 0.7-0.9</span>
        </el-form-item>
      </el-form>

      <!-- 步骤 3：目标设定 -->
      <el-form
        v-show="activeStep === 2"
        ref="formRef3"
        :model="form"
        :rules="rules3"
        label-position="top"
        class="sc-wizard-form"
      >
        <el-form-item label="目标字数" prop="target_word_count">
          <el-input-number
            v-model="form.target_word_count"
            :min="10000"
            :max="5000000"
            :step="10000"
            style="width: 100%"
            placeholder="例如：500000"
          />
          <span class="sc-form-hint">设置全书的目标字数（字）</span>
        </el-form-item>

        <el-form-item label="每章最大 Token 数" prop="max_tokens">
          <el-input-number
            v-model="form.max_tokens"
            :min="100"
            :max="8000"
            :step="100"
            style="width: 100%"
          />
          <span class="sc-form-hint">控制每章生成的长度上限，推荐 2000-4000</span>
        </el-form-item>
      </el-form>

      <!-- 操作按钮 -->
      <div class="sc-wizard-actions">
        <el-button @click="$router.push('/')">取消</el-button>
        <el-button v-if="activeStep > 0" @click="prevStep">上一步</el-button>
        <el-button v-if="activeStep < 2" type="primary" @click="nextStep">下一步</el-button>
        <el-button
          v-if="activeStep === 2"
          type="primary"
          :loading="submitting"
          @click="handleSubmit"
        >
          创建项目
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useProjectStore } from '@/stores/project'
import type { FormInstance, FormRules } from 'element-plus'
import type { ProjectCreateRequest } from '@/types'
import { GENRE_OPTIONS, TIME_SETTING_OPTIONS } from '@/constants/genre'

const router = useRouter()
const projectStore = useProjectStore()

const activeStep = ref(0)
const submitting = ref(false)
const tagsInput = ref('')
const emotionInput = ref('')
const formRef1 = ref<FormInstance>()
const formRef2 = ref<FormInstance>()
const formRef3 = ref<FormInstance>()

const form = reactive({
  title: '',
  genre: '',
  time_setting: '架空',
  description: '',
  world_setting: '',
  custom_rules: '',
  tags: [] as string[],
  emotion_tags: [] as string[],
  temperature: 0.8,
  target_word_count: 100000,
  max_tokens: 2000,
})

const rules1: FormRules = {
  title: [
    { required: true, message: '请输入项目标题', trigger: 'blur' },
    { min: 1, max: 100, message: '标题长度在 1 到 100 个字符之间', trigger: 'blur' },
  ],
  genre: [
    { required: true, message: '请选择题材类型', trigger: 'change' },
  ],
  time_setting: [
    { required: true, message: '请选择时空背景', trigger: 'change' },
  ],
}

const rules2: FormRules = {}

const rules3: FormRules = {
  target_word_count: [
    { required: true, message: '请设置目标字数', trigger: 'blur' },
    { type: 'number', min: 10000, message: '目标字数至少为 10000 字', trigger: 'blur' },
  ],
}

async function nextStep() {
  const refMap = [formRef1, formRef2, formRef3]
  const currentRef = refMap[activeStep.value]
  if (!currentRef.value) return
  const valid = await currentRef.value.validate().catch(() => false)
  if (valid) {
    activeStep.value++
  }
}

function prevStep() {
  activeStep.value--
}

function addTag() {
  const tag = tagsInput.value.trim()
  if (tag && !form.tags.includes(tag)) {
    form.tags.push(tag)
  }
  tagsInput.value = ''
}

function removeTag(idx: number) {
  form.tags.splice(idx, 1)
}

function addEmotionTag() {
  const tag = emotionInput.value.trim()
  if (tag && !form.emotion_tags.includes(tag)) {
    form.emotion_tags.push(tag)
  }
  emotionInput.value = ''
}

function removeEmotionTag(idx: number) {
  form.emotion_tags.splice(idx, 1)
}

async function handleSubmit() {
  if (!formRef3.value) return
  const valid = await formRef3.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const createData: ProjectCreateRequest = {
      title: form.title,
      description: form.description || undefined,
      config: {
        genre: form.genre,
        time_setting: form.time_setting,
        plot_tags: form.tags,
        emotion_tags: form.emotion_tags,
        max_tokens: form.max_tokens,
        temperature: form.temperature,
        world_setting: form.world_setting || undefined,
        custom_rules: form.custom_rules || undefined,
        target_word_count: form.target_word_count,
      },
    }
    const project = await projectStore.createProject(createData)
    ElMessage.success('项目创建成功！')
    router.push(`/project/${project.project_id}`)
  } catch (e: any) {
    ElMessage.error('创建失败：' + (e.message || '未知错误'))
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.sc-page {
  max-width: 720px;
  margin: 0 auto;
  padding: var(--sc-space-lg);
}

.sc-page-header {
  margin-bottom: var(--sc-space-lg);
}

.sc-page-title {
  font-size: var(--sc-font-size-h1);
  color: var(--sc-text-primary);
  margin: 0;
}

.sc-wizard-card {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
}

.sc-wizard-steps {
  margin-bottom: var(--sc-space-xl);
}

.sc-wizard-form {
  max-width: 560px;
  margin: 0 auto;
  padding-top: var(--sc-space-md);
}

.sc-form-hint {
  display: block;
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  margin-top: var(--sc-space-xs);
}

.sc-tags-wrap {
  margin-top: var(--sc-space-sm);
  display: flex;
  flex-wrap: wrap;
  gap: var(--sc-space-xs);
}

.sc-tag {
  margin: 0;
}

.sc-wizard-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--sc-space-sm);
  margin-top: var(--sc-space-lg);
  padding-top: var(--sc-space-md);
  border-top: 1px solid var(--sc-border-light);
}
</style>
