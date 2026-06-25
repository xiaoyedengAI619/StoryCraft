<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">分卷管理</h1>
      <el-button type="primary" @click="handleAddVolume">
        添加分卷
      </el-button>
    </div>

    <LoadingOverlay :visible="volumeStore.loading" text="加载分卷列表..." />

    <div v-if="!volumeStore.loading" class="volume-list">
      <div v-if="volumeStore.volumes.length === 0" class="list-empty">
        <EmptyState description="暂无分卷，请添加第一个分卷">
          <el-button type="primary" @click="handleAddVolume">
            添加分卷
          </el-button>
        </EmptyState>
      </div>

      <el-card
        v-for="vol in volumeStore.volumes"
        :key="vol.volume_id"
        shadow="hover"
        class="volume-card"
        @click="goToVolumeDetail(vol.volume_id)"
      >
        <div class="volume-card-body">
          <div class="volume-info">
            <div class="volume-title-row">
              <el-tag type="primary" size="small">
                第 {{ vol.volume_number }} 卷
              </el-tag>
              <h3 class="volume-title">{{ vol.title }}</h3>
            </div>
            <p v-if="vol.description" class="volume-desc">
              {{ vol.description }}
            </p>
            <div class="volume-meta">
              <span class="meta-item">
                创建于：{{ formatDate(vol.created_at) }}
              </span>
              <span class="meta-item">
                更新于：{{ formatDate(vol.updated_at) }}
              </span>
            </div>
          </div>
          <div class="volume-actions" @click.stop>
            <el-button
              type="primary"
              size="small"
              :icon="Edit"
              circle
              @click="handleEditVolume(vol)"
            />
            <el-button
              type="danger"
              size="small"
              :icon="Delete"
              circle
              @click="handleDeleteVolume(vol)"
            />
          </div>
        </div>
      </el-card>
    </div>

    <!-- 添加/编辑分卷对话框 -->
    <el-dialog
      v-model="dialogVisible"
      :title="isEditing ? '编辑分卷' : '添加分卷'"
      width="500px"
      destroy-on-close
    >
      <el-form
        ref="formRef"
        :model="formData"
        :rules="formRules"
        label-width="100px"
      >
        <el-form-item label="分卷序号" prop="volume_number">
          <el-input-number
            v-model="formData.volume_number"
            :min="1"
            :max="999"
            placeholder="请输入分卷序号"
          />
        </el-form-item>
        <el-form-item label="分卷标题" prop="title">
          <el-input
            v-model="formData.title"
            placeholder="请输入分卷标题"
            maxlength="100"
            show-word-limit
          />
        </el-form-item>
        <el-form-item label="分卷描述" prop="description">
          <el-input
            v-model="formData.description"
            type="textarea"
            :rows="4"
            placeholder="请输入分卷描述（可选）"
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
        <el-form-item label="起始章节" prop="chapter_start">
          <el-input-number
            v-model="formData.chapter_start"
            :min="1"
            placeholder="起始章节号"
          />
        </el-form-item>
        <el-form-item label="结束章节" prop="chapter_end">
          <el-input-number
            v-model="formData.chapter_end"
            :min="1"
            placeholder="结束章节号"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="handleSubmit"
        >
          {{ isEditing ? '保存修改' : '确认添加' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Edit, Delete } from '@element-plus/icons-vue'
import type { FormInstance, FormRules } from 'element-plus'
import { useVolumeStore } from '@/stores/volume'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { Volume } from '@/types'

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string
const volumeStore = useVolumeStore()

const dialogVisible = ref(false)
const isEditing = ref(false)
const editingId = ref<string | null>(null)
const submitting = ref(false)
const formRef = ref<FormInstance>()

const formData = reactive({
  volume_number: 1,
  title: '',
  description: '',
  chapter_start: 1,
  chapter_end: 10,
})

const formRules: FormRules = {
  volume_number: [
    { required: true, message: '请输入分卷序号', trigger: 'blur' },
  ],
  title: [
    { required: true, message: '请输入分卷标题', trigger: 'blur' },
    { max: 100, message: '标题不能超过100个字符', trigger: 'blur' },
  ],
}

onMounted(async () => {
  try {
    await volumeStore.fetchVolumes(projectId)
  } catch (e: any) {
    ElMessage.error('加载分卷列表失败：' + (e.message || '未知错误'))
  }
})

function formatDate(dateStr: string): string {
  if (!dateStr) return '-'
  try {
    return new Date(dateStr).toLocaleString('zh-CN')
  } catch {
    return dateStr
  }
}

function goToVolumeDetail(volumeId: string) {
  router.push(`/project/${projectId}/volumes/${volumeId}`)
}

// 添加分卷
function handleAddVolume() {
  isEditing.value = false
  editingId.value = null
  formData.volume_number =
    volumeStore.volumes.length > 0
      ? Math.max(...volumeStore.volumes.map(v => v.volume_number)) + 1
      : 1
  formData.title = ''
  formData.description = ''
  formData.chapter_start = 1
  formData.chapter_end = 10
  dialogVisible.value = true
}

// 编辑分卷
function handleEditVolume(vol: Volume) {
  isEditing.value = true
  editingId.value = vol.volume_id
  formData.volume_number = vol.volume_number
  formData.title = vol.title
  formData.description = vol.description || ''
  formData.chapter_start = vol.chapter_start || 1
  formData.chapter_end = vol.chapter_end || 10
  dialogVisible.value = true
}

// 删除分卷
async function handleDeleteVolume(vol: Volume) {
  try {
    await ElMessageBox.confirm(
      `确定要删除分卷「${vol.title}」吗？此操作不可恢复。`,
      '确认删除',
      { confirmButtonText: '确定删除', cancelButtonText: '取消', type: 'warning' }
    )
    await volumeStore.deleteVolume(projectId, vol.volume_id)
    ElMessage.success('分卷已删除')
  } catch (e: any) {
    if (e !== 'cancel' && e !== 'close') {
      ElMessage.error('删除失败：' + (e.message || '未知错误'))
    }
  }
}

// 提交表单
async function handleSubmit() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    if (isEditing.value && editingId.value) {
      await volumeStore.updateVolume(projectId, editingId.value, {
        volume_number: formData.volume_number,
        title: formData.title,
        description: formData.description,
      })
      ElMessage.success('分卷已更新')
    } else {
      await volumeStore.createVolume(projectId, {
        volume_number: formData.volume_number,
        title: formData.title,
        description: formData.description,
        chapter_start: formData.chapter_start,
        chapter_end: formData.chapter_end,
      })
      ElMessage.success('分卷已创建')
    }
    dialogVisible.value = false
  } catch (e: any) {
    ElMessage.error('操作失败：' + (e.message || '未知错误'))
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.volume-list {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-md);
}

.list-empty {
  padding: var(--sc-space-xl) 0;
}

.volume-card {
  cursor: pointer;
  transition: all 0.2s ease;
  border: 1px solid transparent;
}

.volume-card:hover {
  border-color: var(--el-color-primary);
  transform: translateX(4px);
}

.volume-card-body {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--sc-space-md);
}

.volume-info {
  flex: 1;
  min-width: 0;
}

.volume-title-row {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  margin-bottom: var(--sc-space-sm);
}

.volume-title {
  margin: 0;
  font-size: 1.15rem;
  color: var(--sc-text-primary);
}

.volume-desc {
  color: var(--sc-text-secondary);
  font-size: 0.9rem;
  line-height: 1.5;
  margin: 0 0 var(--sc-space-sm) 0;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.volume-meta {
  display: flex;
  gap: var(--sc-space-lg);
}

.meta-item {
  font-size: 0.8rem;
  color: var(--sc-text-secondary);
}

.volume-actions {
  display: flex;
  gap: var(--sc-space-sm);
  flex-shrink: 0;
}
</style>
