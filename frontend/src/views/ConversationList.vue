<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>AI 创作对话</h2>
      <el-button type="primary" :icon="Plus" @click="openCreateDialog">新建对话</el-button>
    </div>

    <LoadingOverlay :visible="loading" text="加载对话列表..." />

    <div v-if="!loading" class="page-body">
      <el-table
        v-if="conversations.length"
        :data="conversations"
        border
        stripe
        highlight-current-row
        @row-click="goToChat"
        style="width: 100%; cursor: pointer;"
      >
        <el-table-column prop="title" label="对话标题" min-width="260">
          <template #default="{ row }">
            <span class="conv-title">{{ row.title || '未命名对话' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="message_count" label="消息数" width="100" align="center">
          <template #default="{ row }">
            <el-tag size="small" type="info">{{ row.message_count ?? 0 }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="180">
          <template #default="{ row }">
            {{ formatDateTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column prop="updated_at" label="更新时间" width="180">
          <template #default="{ row }">
            {{ formatDateTime(row.updated_at) }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click.stop="goToChat(row)">
              进入对话
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <EmptyState v-else description="暂无对话历史，点击「新建对话」开始与 AI 创作顾问交流" />
    </div>

    <!-- 新建对话框 -->
    <el-dialog v-model="dialogVisible" title="新建对话" width="420px">
      <el-form :model="newConvForm" label-position="top" @submit.prevent="createConversation">
        <el-form-item label="对话标题">
          <el-input
            v-model="newConvForm.title"
            placeholder="例如：讨论第三章情节走向"
            maxlength="100"
            show-word-limit
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="createConversation" :loading="creating">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import { useConversationStore } from '@/stores/conversation'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { Conversation } from '@/types'

const route = useRoute()
const router = useRouter()
const store = useConversationStore()
const projectId = route.params.id as string

const loading = ref(false)
const conversations = ref<Conversation[]>([])
const dialogVisible = ref(false)
const creating = ref(false)
const newConvForm = ref({ title: '' })

function goToChat(row: Conversation) {
  router.push(`/project/${projectId}/conversations/${row.session_id}`)
}

function openCreateDialog() {
  newConvForm.value.title = ''
  dialogVisible.value = true
}

async function createConversation() {
  creating.value = true
  try {
    const data = await store.createConversation(projectId, newConvForm.value.title || '新对话')
    dialogVisible.value = false
    const sid = (data as any).session_id
    if (sid) {
      router.push(`/project/${projectId}/conversations/${sid}`)
    } else {
      await loadConversations()
    }
  } catch (e: any) {
    ElMessage.error('创建对话失败：' + (e.message || '未知错误'))
  } finally {
    creating.value = false
  }
}

function formatDateTime(iso: string) {
  if (!iso) return '-'
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function loadConversations() {
  loading.value = true
  try {
    await store.fetchConversations(projectId)
    conversations.value = store.conversations || []
  } catch (e: any) {
    ElMessage.error('加载对话列表失败：' + (e.message || '未知错误'))
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadConversations()
})
</script>

<style scoped>
.sc-page {
  padding: var(--sc-space-lg);
  height: 100%;
  overflow-y: auto;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-md);
}

.page-header h2 {
  font-size: var(--sc-font-size-h2);
  color: var(--sc-text-primary);
  margin: 0;
}

.conv-title {
  font-weight: 500;
  color: var(--sc-text-primary);
}
</style>
