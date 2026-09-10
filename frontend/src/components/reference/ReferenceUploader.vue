<template>
  <div class="ref-uploader">
    <!-- 拖拽上传区域 -->
    <div
      class="ref-dropzone"
      :class="{ 'is-dragover': isDragOver }"
      @dragover.prevent="isDragOver = true"
      @dragleave.prevent="isDragOver = false"
      @drop.prevent="handleDrop"
    >
      <input
        ref="fileInput"
        type="file"
        :accept="acceptFormats"
        style="display: none"
        @change="handleFileSelect"
      />
      <div class="ref-dropzone-inner" @click="($refs.fileInput as HTMLInputElement).click()">
        <el-icon :size="32" color="var(--sc-text-disabled)"><UploadFilled /></el-icon>
        <p class="ref-dropzone-text">拖拽文件到此处，或点击选择</p>
        <p class="ref-dropzone-hint">
          支持 PDF、TXT、Markdown、EPUB（最大 50MB）
        </p>
      </div>
    </div>

    <!-- 上传中的文件 -->
    <div v-if="uploading" class="ref-uploading">
      <el-progress :percentage="uploadProgress" :stroke-width="6" />
      <span class="ref-uploading-name">{{ uploadingFile }}</span>
    </div>

    <!-- 已上传文件列表 -->
    <div v-if="files.length > 0" class="ref-file-list">
      <h4 class="ref-list-title">
        已上传参考资料
        <span class="ref-count">{{ files.length }}</span>
      </h4>
      <div
        v-for="f in files"
        :key="f.file_id"
        class="ref-file-item"
      >
        <div class="ref-file-info">
          <span class="ref-file-name">{{ f.source_file }}</span>
          <span class="ref-file-meta">
            <el-tag size="small" :type="domainTagType(f.domain)">
              {{ f.domain || '未分类' }}
            </el-tag>
            <span class="ref-file-chunks">{{ f.total_chunks }} 块</span>
          </span>
        </div>
        <el-button
          type="danger"
          size="small"
          :icon="Delete"
          circle
          text
          @click="handleDelete(f.file_id)"
        />
      </div>
    </div>

    <!-- 空状态 -->
    <div v-if="!uploading && files.length === 0" class="ref-empty">
      <p>暂无参考资料，上传文件以扩充 AI 知识库</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { UploadFilled, Delete } from '@element-plus/icons-vue'
import type { TagType } from '@/types'

const props = defineProps<{
  projectId: string
}>()

const emit = defineEmits<{
  uploaded: [file: any]
  deleted: [fileId: string]
}>()

const acceptFormats = '.pdf,.txt,.md,.epub'
const fileInput = ref<HTMLInputElement | null>(null)
const isDragOver = ref(false)
const uploading = ref(false)
const uploadProgress = ref(0)
const uploadingFile = ref('')
const files = ref<any[]>([])

onMounted(() => {
  if (props.projectId) fetchFiles()
})

watch(() => props.projectId, () => {
  if (props.projectId) fetchFiles()
})

async function fetchFiles() {
  try {
    const res = await fetch(`/api/v1/projects/${props.projectId}/references`)
    const data = await res.json()
    if (data.success) files.value = data.files
  } catch {}
}

async function uploadFile(file: File, domain: string = '') {
  uploading.value = true
  uploadProgress.value = 0
  uploadingFile.value = file.name

  const formData = new FormData()
  formData.append('file', file)
  formData.append('domain', domain)
  formData.append('tags', inferTags(file.name))
  formData.append('is_global', 'false')

  try {
    const res = await fetch(
      `/api/v1/projects/${props.projectId}/references/upload`,
      { method: 'POST', body: formData }
    )
    if (!res.ok) {
      const err = await res.json()
      throw new Error(err.detail || `HTTP ${res.status}`)
    }
    const data = await res.json()
    if (data.success) {
      ElMessage.success(`"${file.name}" 上传成功 (${data.chunks_count} 块)`)
      emit('uploaded', data)
      await fetchFiles()
    }
  } catch (e: any) {
    ElMessage.error('上传失败：' + (e.message || '未知错误'))
  } finally {
    uploading.value = false
    uploadProgress.value = 0
    uploadingFile.value = ''
  }
}

async function handleDelete(fileId: string) {
  try {
    await ElMessageBox.confirm('确定删除该参考资料？', '确认删除', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    const res = await fetch(
      `/api/v1/projects/${props.projectId}/references/${fileId}`,
      { method: 'DELETE' }
    )
    const data = await res.json()
    if (data.success) {
      ElMessage.success(`已删除 (${data.deleted_chunks} 条记录)`)
      emit('deleted', fileId)
      await fetchFiles()
    }
  } catch (e: any) {
    ElMessage.error('删除失败：' + (e.message || '未知错误'))
  }
}

function handleDrop(e: DragEvent) {
  isDragOver.value = false
  const dt = e.dataTransfer
  if (dt && dt.files.length > 0) {
    for (const file of Array.from(dt.files)) {
      if (isSupported(file.name)) uploadFile(file)
    }
  }
}

function handleFileSelect(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.files) {
    for (const file of Array.from(input.files)) {
      if (isSupported(file.name)) uploadFile(file)
    }
    input.value = ''
  }
}

function isSupported(name: string): boolean {
  const ext = '.' + name.split('.').pop()?.toLowerCase()
  return acceptFormats.split(',').includes(ext)
}

function inferTags(name: string): string {
  const map: Record<string, string> = {
    '历史': '历史', '朝代': '历史', '明': '历史,明朝', '清': '历史,清朝',
    '唐': '历史,唐朝', '宋': '历史,宋朝',
    '科技': '科技', '科学': '科技', '军事': '军事', '武器': '军事',
    '医学': '医学', '医药': '医学', '中医': '医学',
    '文化': '文化', '民俗': '文化',
  }
  for (const [k, v] of Object.entries(map)) {
    if (name.includes(k)) return v
  }
  return ''
}

function domainTagType(domain: string): TagType {
  const map: Record<string, TagType> = {
    '历史': 'warning', '科技': 'primary', '军事': 'danger',
    '医学': 'success', '文化': 'info',
  }
  return map[domain] || 'info'
}
</script>

<style scoped>
.ref-uploader {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-sm);
}

/* 拖拽区域 */
.ref-dropzone {
  border: 2px dashed var(--sc-border);
  border-radius: var(--sc-radius-md);
  padding: var(--sc-space-lg);
  text-align: center;
  cursor: pointer;
  transition: border-color .2s, background .2s;
}

.ref-dropzone:hover,
.ref-dropzone.is-dragover {
  border-color: var(--sc-primary);
  background: var(--sc-bg-hover);
}

.ref-dropzone-inner {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sc-space-xs);
}

.ref-dropzone-text {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-body);
  margin: 0;
}

.ref-dropzone-hint {
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
  margin: 0;
}

/* 上传进度 */
.ref-uploading {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  padding: var(--sc-space-xs) var(--sc-space-sm);
  background: var(--sc-bg-hover);
  border-radius: var(--sc-radius-sm);
}

.ref-uploading-name {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 文件列表 */
.ref-file-list {
  max-height: 240px;
  overflow-y: auto;
}

.ref-list-title {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-disabled);
  margin: 0 0 var(--sc-space-xs);
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
}

.ref-count {
  background: var(--sc-bg-hover);
  color: var(--sc-text-secondary);
  padding: 0 6px;
  border-radius: 10px;
  font-size: 11px;
}

.ref-file-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sc-space-xs) var(--sc-space-sm);
  border-radius: var(--sc-radius-sm);
  margin-bottom: 2px;
}

.ref-file-item:hover {
  background: var(--sc-bg-hover);
}

.ref-file-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.ref-file-name {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ref-file-meta {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
}

.ref-file-chunks {
  font-size: 11px;
  color: var(--sc-text-disabled);
}

/* 空状态 */
.ref-empty {
  text-align: center;
  padding: var(--sc-space-md);
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-caption);
}
</style>
