<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">项目设置</h1>
    </div>

    <!-- 加载中 -->
    <div v-if="loading" class="sc-loading-wrap">
      <el-icon class="is-loading" :size="32"><Loading /></el-icon>
      <p>加载中...</p>
    </div>

    <!-- 错误 -->
    <div v-else-if="loadError" class="sc-error-wrap">
      <p>{{ loadError }}</p>
      <el-button type="primary" @click="loadProject">重试</el-button>
    </div>

    <template v-else-if="projectStore.currentProject">
      <el-card class="sc-section-card">
        <el-form
          ref="formRef"
          :model="form"
          :rules="rules"
          label-position="top"
          style="max-width: 600px;"
        >
          <el-form-item label="项目标题" prop="title">
            <el-input v-model="form.title" maxlength="100" show-word-limit />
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
              maxlength="500"
              show-word-limit
            />
          </el-form-item>

          <el-form-item label="世界观设定" prop="world_setting">
            <el-input
              v-model="form.world_setting"
              type="textarea"
              :rows="3"
              maxlength="1000"
              show-word-limit
              placeholder="描述小说的世界观、力量体系..."
            />
          </el-form-item>

          <el-form-item label="自定义规则" prop="custom_rules">
            <el-input
              v-model="form.custom_rules"
              type="textarea"
              :rows="3"
              maxlength="1000"
              show-word-limit
              placeholder="AI 生成时必须遵守的规则..."
            />
          </el-form-item>

          <el-form-item label="目标字数" prop="target_word_count">
            <el-input-number
              v-model="form.target_word_count"
              :min="10000"
              :max="5000000"
              :step="10000"
              style="width: 100%"
            />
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
          </el-form-item>

          <el-form-item label="项目状态" prop="status">
            <el-select v-model="form.status" style="width: 100%">
              <el-option label="已创建" value="created" />
              <el-option label="大纲完成" value="outline_completed" />
              <el-option label="细纲完成" value="detailed_completed" />
              <el-option label="写作中" value="writing" />
              <el-option label="已完成" value="completed" />
              <el-option label="已归档" value="archived" />
            </el-select>
          </el-form-item>

          <el-form-item>
            <el-button
              type="primary"
              :loading="saving"
              @click="handleSave"
            >
              保存设置
            </el-button>
            <el-button @click="$router.push(`/project/${projectId}`)">
              返回项目
            </el-button>
          </el-form-item>
        </el-form>
      </el-card>

      <!-- Danger Zone -->
      <el-card class="sc-section-card sc-danger-card">
        <template #header>
          <div class="sc-danger-header">
            <span class="sc-danger-title">危险操作区</span>
          </div>
        </template>
        <p class="sc-danger-desc">
          删除项目后将无法恢复，所有章节、角色、设定等数据将被永久删除。
        </p>
        <el-button type="danger" @click="showDeleteDialog = true">
          删除项目
        </el-button>
      </el-card>
    </template>

    <!-- 删除确认对话框 -->
    <el-dialog
      v-model="showDeleteDialog"
      title="确认删除"
      width="460px"
      :close-on-click-modal="false"
    >
      <div class="sc-delete-confirm">
        <el-icon :size="48" color="var(--sc-danger)"><WarningFilled /></el-icon>
        <p>确定要删除项目 <strong>"{{ projectStore.currentProject?.title }}"</strong> 吗？</p>
        <p class="sc-delete-warning">此操作不可撤销，所有数据将永久删除。</p>
        <el-input
          v-model="deleteConfirmInput"
          placeholder="请输入项目标题以确认删除"
          style="margin-top: var(--sc-space-md);"
        />
      </div>
      <template #footer>
        <el-button @click="showDeleteDialog = false">取消</el-button>
        <el-button
          type="danger"
          :disabled="deleteConfirmInput !== projectStore.currentProject?.title"
          :loading="deleting"
          @click="handleDelete"
        >
          确认删除
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Loading, WarningFilled } from '@element-plus/icons-vue'
import { useProjectStore } from '@/stores/project'
import type { FormInstance, FormRules } from 'element-plus'
import type { ProjectUpdateRequest } from '@/types'
import { GENRE_OPTIONS, TIME_SETTING_OPTIONS } from '@/constants/genre'

const route = useRoute()
const router = useRouter()
const projectStore = useProjectStore()

const projectId = route.params.id as string

const loading = ref(true)
const loadError = ref<string | null>(null)
const saving = ref(false)
const deleting = ref(false)
const showDeleteDialog = ref(false)
const deleteConfirmInput = ref('')
const formRef = ref<FormInstance>()

const form = reactive({
  title: '',
  genre: '',
  time_setting: '',
  description: '',
  world_setting: '',
  custom_rules: '',
  target_word_count: 100000,
  temperature: 0.8,
  status: 'created' as string,
})

const rules: FormRules = {
  title: [
    { required: true, message: '请输入项目标题', trigger: 'blur' },
    { min: 1, max: 100, message: '标题长度在 1 到 100 个字符之间', trigger: 'blur' },
  ],
  genre: [
    { required: true, message: '请选择题材类型', trigger: 'change' },
  ],
  target_word_count: [
    { required: true, message: '请设置目标字数', trigger: 'blur' },
    { type: 'number', min: 10000, message: '目标字数至少为 10000 字', trigger: 'blur' },
  ],
}

onMounted(() => {
  loadProject()
})

async function loadProject() {
  loading.value = true
  loadError.value = null
  try {
    await projectStore.fetchProject(projectId)
    const p = projectStore.currentProject
    if (p) {
      form.title = p.title
      form.genre = p.genre
      form.time_setting = p.time_setting || ''
      form.description = p.description || ''
      form.world_setting = p.world_setting || ''
      form.custom_rules = p.custom_rules || ''
      form.target_word_count = p.target_word_count || 100000
      form.temperature = p.temperature ?? 0.8
      form.status = p.status
    }
  } catch (e: any) {
    loadError.value = e.message || '加载项目失败'
  } finally {
    loading.value = false
  }
}

async function handleSave() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  saving.value = true
  try {
    const updateData: ProjectUpdateRequest = {
      title: form.title,
      description: form.description,
      status: form.status as any,
      genre: form.genre,
      time_setting: form.time_setting,
      world_setting: form.world_setting || undefined,
      custom_rules: form.custom_rules || undefined,
      target_word_count: form.target_word_count,
      temperature: form.temperature,
    }
    await projectStore.updateProject(projectId, updateData)
    ElMessage.success('项目设置已保存')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

async function handleDelete() {
  deleting.value = true
  try {
    await projectStore.deleteProject(projectId)
    ElMessage.success('项目已删除')
    router.push('/')
  } catch (e: any) {
    ElMessage.error('删除失败：' + (e.message || '未知错误'))
  } finally {
    deleting.value = false
    showDeleteDialog.value = false
  }
}
</script>

<style scoped>
.sc-page {
  max-width: 800px;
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

.sc-loading-wrap,
.sc-error-wrap {
  text-align: center;
  padding: var(--sc-space-2xl) 0;
  color: var(--sc-text-secondary);
}

.sc-error-wrap p {
  margin-bottom: var(--sc-space-md);
}

.sc-section-card {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  margin-bottom: var(--sc-space-lg);
}

.sc-danger-card {
  border-color: rgba(239, 68, 68, 0.25);
}

.sc-danger-header {
  display: flex;
  align-items: center;
}

.sc-danger-title {
  color: var(--sc-danger);
  font-weight: 600;
}

.sc-danger-desc {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
  margin-bottom: var(--sc-space-md);
  line-height: 1.6;
}

.sc-delete-confirm {
  text-align: center;
}

.sc-delete-confirm p {
  color: var(--sc-text-primary);
  margin: var(--sc-space-md) 0;
}

.sc-delete-warning {
  color: var(--sc-danger) !important;
  font-size: var(--sc-font-size-caption);
}
</style>
