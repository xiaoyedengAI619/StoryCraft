<template>
  <div class="sc-page">
    <div class="page-header">
      <el-button :icon="ArrowLeft" @click="goBack">返回</el-button>
      <h2>{{ store.title || 'AI 创作讨论' }}</h2>
      <span class="header-spacer"></span>
    </div>

    <LoadingOverlay :visible="loading" text="加载对话历史..." />

    <div v-if="!loading" class="chat-layout">
      <!-- 消息列表 -->
      <div class="message-list" ref="messageListRef">
        <div
          v-for="(msg, idx) in store.messages"
          :key="idx"
          :class="['message-row', msg.role]"
        >
          <div class="message-bubble">
            <div class="message-role-label">
              {{ msg.role === 'user' ? '你' : msg.role === 'assistant' ? 'AI 顾问' : '系统' }}
            </div>
            <MarkdownRenderer v-if="msg.role === 'assistant' || msg.role === 'agent'" :content="msg.content" />
            <div v-else class="message-text">{{ msg.content }}</div>
            <div class="message-time">{{ formatTime(msg.timestamp) }}</div>
          </div>
        </div>

        <!-- 加载中 -->
        <div v-if="sending" class="message-row assistant">
          <div class="message-bubble">
            <div class="message-role-label">AI 顾问</div>
            <div class="typing-indicator">
              <span></span><span></span><span></span>
            </div>
          </div>
        </div>

        <div v-if="store.messages.length === 0 && !sending" class="chat-empty">
          <EmptyState description="开始与 AI 创作顾问讨论你的小说">
            <template #default>
              <div class="quick-prompts">
                <el-button
                  v-for="q in quickPrompts"
                  :key="q"
                  size="small"
                  @click="sendQuick(q)"
                >{{ q }}</el-button>
              </div>
            </template>
          </EmptyState>
        </div>
      </div>

      <!-- 任务提案面板 -->
      <div v-if="store.taskProposals.length > 0" class="task-panel">
        <h3 class="panel-title">任务提案</h3>
        <el-card
          v-for="p in store.taskProposals"
          :key="p.task_id"
          class="task-card"
          shadow="hover"
        >
          <div class="task-header">
            <span class="task-title">{{ p.title }}</span>
            <el-tag
              :type="taskStatusTagType(p.status)"
              size="small"
            >{{ taskStatusLabel(p.status) }}</el-tag>
          </div>
          <p class="task-desc">{{ p.description }}</p>
          <div v-if="p.status === 'pending'" class="task-actions">
            <el-button type="primary" size="small" :icon="Check" @click="executeTask(p)" :loading="executing">
              执行任务
            </el-button>
            <el-button size="small" @click="rejectTask(p)">忽略</el-button>
          </div>
          <div v-else-if="p.status === 'executed' && p.result" class="task-result">
            <el-divider />
            <div class="result-text">{{ formatResult(p.result) }}</div>
          </div>
        </el-card>
      </div>

      <!-- 输入区 -->
      <div class="chat-input-bar">
        <el-input
          v-model="inputText"
          type="textarea"
          :rows="2"
          placeholder="输入你的创作想法..."
          :disabled="sending"
          resize="none"
          @keydown.enter.exact.prevent="handleSend"
        />
        <el-button
          type="primary"
          :icon="Promotion"
          :disabled="!inputText.trim() || sending"
          :loading="sending"
          @click="handleSend"
        >发送</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, Check, Promotion } from '@element-plus/icons-vue'
import { useConversationStore } from '@/stores/conversation'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import MarkdownRenderer from '@/components/writing/MarkdownRenderer.vue'
import type { TaskProposal } from '@/types'

const route = useRoute()
const router = useRouter()
const store = useConversationStore()

const projectId = route.params.id as string
const sessionId = route.params.sid as string

const inputText = ref('')
const loading = ref(false)
const sending = ref(false)
const executing = ref(false)
const messageListRef = ref<HTMLElement | null>(null)

const quickPrompts = [
  '分析一下当前故事节奏',
  '主角的性格发展有什么建议？',
  '帮我构思下一章的情节',
  '当前世界观设定是否合理？',
]

function goBack() {
  router.push(`/project/${projectId}/conversations`)
}

function formatTime(iso: string) {
  if (!iso) return ''
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function sendQuick(text: string) {
  inputText.value = text
  handleSend()
}

async function handleSend() {
  const text = inputText.value.trim()
  if (!text || sending.value) return
  inputText.value = ''
  sending.value = true
  try {
    await store.sendMessage(text)
    await nextTick()
    scrollToBottom()
  } catch (e: any) {
    ElMessage.error('发送失败：' + (e.message || '未知错误'))
  } finally {
    sending.value = false
  }
}

async function executeTask(proposal: TaskProposal) {
  executing.value = true
  try {
    await store.executeTask(proposal.task_id)
    await nextTick()
    scrollToBottom()
  } catch (e: any) {
    ElMessage.error('执行任务失败：' + (e.message || '未知错误'))
  } finally {
    executing.value = false
  }
}

function rejectTask(proposal: TaskProposal) {
  proposal.status = 'rejected'
}

function taskStatusTagType(status: string) {
  switch (status) {
    case 'pending': return 'warning'
    case 'approved': return 'primary'
    case 'executed': return 'success'
    case 'rejected': return 'info'
    default: return 'info'
  }
}

function taskStatusLabel(status: string) {
  switch (status) {
    case 'pending': return '待处理'
    case 'approved': return '已批准'
    case 'executed': return '已执行'
    case 'rejected': return '已忽略'
    default: return status
  }
}

function formatResult(result: any) {
  if (typeof result === 'string') return result
  return JSON.stringify(result, null, 2)
}

function scrollToBottom() {
  if (messageListRef.value) {
    messageListRef.value.scrollTop = messageListRef.value.scrollHeight
  }
}

onMounted(async () => {
  loading.value = true
  try {
    await store.loadHistory(sessionId)
    await nextTick()
    scrollToBottom()
  } catch (e: any) {
    ElMessage.error('加载对话历史失败：' + (e.message || '未知错误'))
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.sc-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: var(--sc-space-md) var(--sc-space-lg) var(--sc-space-md);
}

.page-header {
  display: flex;
  align-items: center;
  gap: var(--sc-space-md);
  margin-bottom: var(--sc-space-md);
  flex-shrink: 0;
}

.page-header h2 {
  font-size: var(--sc-font-size-h3);
  color: var(--sc-text-primary);
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.header-spacer {
  flex: 1;
}

.chat-layout {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

/* ---- 消息列表 ---- */
.message-list {
  flex: 1;
  overflow-y: auto;
  padding: var(--sc-space-md) 0;
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-md);
}

.chat-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

.quick-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sc-space-sm);
  justify-content: center;
  margin-top: var(--sc-space-md);
}

/* ---- 消息行 ---- */
.message-row {
  display: flex;
  animation: msgIn 0.25s ease-out;
}

@keyframes msgIn {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: translateY(0); }
}

.message-row.user {
  justify-content: flex-end;
}

.message-row.assistant {
  justify-content: flex-start;
}

.message-row.system {
  justify-content: center;
}

/* ---- 消息气泡 ---- */
.message-bubble {
  max-width: 72%;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-radius: var(--sc-radius-md);
  position: relative;
}

.message-row.user .message-bubble {
  background: var(--sc-primary);
  color: #fff;
  border-bottom-right-radius: 2px;
}

.message-row.assistant .message-bubble {
  background: var(--sc-bg-card);
  color: var(--sc-text-primary);
  border: 1px solid var(--sc-border);
  border-bottom-left-radius: 2px;
}

.message-row.system .message-bubble {
  background: var(--sc-warning-bg);
  color: var(--sc-warning);
  font-size: var(--sc-font-size-caption);
  text-align: center;
  max-width: 90%;
}

.message-role-label {
  font-size: var(--sc-font-size-small);
  font-weight: 600;
  margin-bottom: 4px;
  opacity: 0.7;
}

.message-text {
  font-size: var(--sc-font-size-body);
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}

.message-time {
  font-size: 11px;
  margin-top: 4px;
  opacity: 0.5;
  text-align: right;
}

/* ---- 加载动画 ---- */
.typing-indicator {
  display: flex;
  gap: 5px;
  padding: 4px 0;
}

.typing-indicator span {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--sc-text-disabled);
  animation: typingBounce 1.4s infinite;
}

.typing-indicator span:nth-child(2) { animation-delay: 0.2s; }
.typing-indicator span:nth-child(3) { animation-delay: 0.4s; }

@keyframes typingBounce {
  0%, 60%, 100% { transform: translateY(0); }
  30% { transform: translateY(-8px); }
}

/* ---- 任务面板 ---- */
.task-panel {
  border-top: 1px solid var(--sc-border);
  padding: var(--sc-space-md) 0;
  max-height: 260px;
  overflow-y: auto;
  flex-shrink: 0;
}

.panel-title {
  font-size: var(--sc-font-size-h3);
  color: var(--sc-text-primary);
  margin: 0 0 var(--sc-space-sm) 0;
}

.task-card {
  margin-bottom: var(--sc-space-sm);
  background: var(--sc-bg-card);
  border-color: var(--sc-border);
}

.task-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-xs);
}

.task-title {
  font-weight: 600;
  font-size: var(--sc-font-size-body);
  color: var(--sc-text-primary);
}

.task-desc {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  margin: 0 0 var(--sc-space-sm) 0;
  line-height: 1.5;
}

.task-actions {
  display: flex;
  gap: var(--sc-space-sm);
}

.task-result {
  margin-top: var(--sc-space-sm);
}

.result-text {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 160px;
  overflow-y: auto;
}

/* ---- 输入栏 ---- */
.chat-input-bar {
  display: flex;
  gap: var(--sc-space-sm);
  align-items: flex-end;
  padding-top: var(--sc-space-md);
  border-top: 1px solid var(--sc-border);
  flex-shrink: 0;
}

.chat-input-bar .el-textarea {
  flex: 1;
}
</style>
