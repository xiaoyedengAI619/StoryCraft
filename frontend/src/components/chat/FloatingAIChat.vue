<template>
  <Teleport to="body">
    <!-- 悬浮按钮 -->
    <el-button
      v-if="!visible"
      class="ai-float-btn"
      type="primary"
      size="large"
      circle
      :icon="ChatDotRound"
      @click="open"
    />

    <!-- 侧滑面板 -->
    <transition name="slide-right">
      <div v-if="visible" class="ai-panel-overlay" @click.self="minimize">
        <div
          ref="panelRef"
          class="ai-panel"
          :class="{ fullscreen: isFullscreen }"
          role="dialog"
          aria-modal="true"
          aria-label="AI 创作助手"
        >
          <!-- 头部 -->
          <div class="ai-panel-header">
            <div class="header-title">
              <el-icon><ChatDotRound /></el-icon>
              <span>AI 创作助手</span>
              <span v-if="projectTitle" class="header-project">{{ projectTitle }}</span>
            </div>
            <div class="header-actions">
              <el-button text size="small" :icon="'Clock'" @click="showHistory = !showHistory" :type="showHistory ? 'primary' : ''">历史</el-button>
              <el-button text size="small" :icon="isFullscreen ? 'Operation' : 'FullScreen'" @click="isFullscreen = !isFullscreen" />
              <el-button text size="small" :icon="'Minus'" @click="minimize" />
              <el-button text size="small" :icon="'Close'" @click="close" />
            </div>
          </div>

          <!-- 对话历史列表 -->
          <div v-if="showHistory" class="ai-history-list">
            <div class="history-header">
              <span>对话历史</span>
              <el-button size="small" type="primary" text @click="newConversation">+ 新建对话</el-button>
            </div>
            <div v-if="historyLoading" class="history-loading">加载中...</div>
            <div v-else-if="historyList.length === 0" class="history-empty">暂无对话</div>
            <div
              v-for="h in historyList"
              :key="h.session_id"
              class="history-item"
              :class="{ active: h.session_id === convStore.sessionId }"
              @click="switchConversation(h.session_id)"
            >
              <div class="history-item-title">{{ h.title || '新对话' }}</div>
              <div class="history-item-meta">{{ h.message_count || 0 }} 条消息 · {{ formatHistoryTime(h.updated_at || h.created_at) }}</div>
            </div>
          </div>

          <!-- 消息区 -->
          <div v-show="!showHistory" class="ai-panel-body" ref="bodyRef">
            <div v-if="convStore.messages.length === 0 && !sending" class="ai-empty">
              <div class="ai-welcome">
                <div class="welcome-icon">💡</div>
                <p>你好！我是你的 AI 创作伙伴。随时可以和我讨论：</p>
                <div class="welcome-hints">
                  <el-button
                    v-for="h in hints"
                    :key="h"
                    size="small"
                    text
                    @click="sendHint(h)"
                  >{{ h }}</el-button>
                </div>
              </div>
            </div>

            <template v-for="(msg, idx) in convStore.messages" :key="idx">
              <!-- 用户消息 -->
              <div v-if="msg.role === 'user'" class="ai-msg user">
                <div class="msg-bubble user-bubble">{{ msg.content }}</div>
              </div>

              <!-- AI 消息 -->
              <div v-else-if="msg.role === 'assistant' || msg.role === 'agent'" class="ai-msg assistant">
                <div class="msg-bubble ai-bubble">
                  <MarkdownRenderer :content="msg.content" />
                </div>
              </div>

              <!-- 系统消息 -->
              <div v-else class="ai-msg system">
                <div class="msg-bubble system-bubble">{{ msg.content }}</div>
              </div>
            </template>

            <!-- 思考指示器 -->
            <AgentThinkingIndicator
              v-if="sending"
              :state="thinkState"
              :tool-name="currentTool"
              :elapsed="thinkElapsed"
            />

            <!-- 计划卡片 -->
            <div v-if="activePlan && activePlan.steps?.length" class="ai-plan">
              <div class="plan-header-text">{{ activePlan.title }}</div>
              <PlanCard
                v-for="(step, si) in activePlan.steps"
                :key="si"
                :step-number="si + 1"
                :title="step.title || step.name"
                :description="step.description"
                :status="step.status || 'pending'"
                :progress="step.progress"
              />
              <!-- 确认/取消按钮 -->
              <div class="plan-actions">
                <el-button
                  type="primary"
                  size="small"
                  :loading="sending"
                  @click="handleConfirm"
                >
                  确认执行
                </el-button>
                <el-button
                  size="small"
                  :disabled="sending"
                  @click="handleReject"
                >
                  取消
                </el-button>
              </div>
            </div>

            <!-- 上次计划（服务端持久化，跨轮可见）：没有待确认计划时显示。
                 计划存在 checkpoint 里，刷新页面/切回会话后仍能看到做到哪一步，
                 而不是只剩聊天记录 -->
            <div
              v-if="!activePlan && !sending && persistedSteps.length"
              class="ai-plan persisted-plan"
            >
              <div class="plan-header-text">
                <span>上次计划 · {{ persistedSummary }}</span>
                <el-button link size="small" @click="dismissPersistedPlan">隐藏</el-button>
              </div>
              <PlanCard
                v-for="(step, si) in persistedSteps"
                :key="si"
                :step-number="step.step || si + 1"
                :title="step.description || step.tool || `步骤 ${si + 1}`"
                :description="stepDetail(step)"
                :status="step.state"
              />
            </div>

            <!-- 工具调用追踪 -->
            <ToolCallTrace v-if="toolCalls.length > 0" :calls="toolCalls" />

            <div ref="scrollAnchor"></div>
          </div>

          <!-- 输入栏 -->
          <div class="ai-panel-footer">
            <el-input
              v-model="inputText"
              type="textarea"
              :rows="2"
              placeholder="输入你的创作想法..."
              :disabled="sending"
              resize="none"
              @compositionstart="isComposing = true"
              @compositionend="isComposing = false"
              @keydown.enter.exact.prevent="!isComposing && handleSend()"
            />
            <el-button
              type="primary"
              :icon="Promotion"
              :disabled="!inputText.trim() || sending"
              :loading="sending"
              @click="handleSend"
            />
            <el-button
              v-if="sending"
              type="danger"
              plain
              @click="handleStop"
            >停止</el-button>
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup lang="ts">
import { ref, watch, nextTick, onMounted, onUnmounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ChatDotRound, Promotion } from '@element-plus/icons-vue'
import { useConversationStore } from '@/stores/conversation'
import { useFocusTrap } from '@/composables/useFocusTrap'
import MarkdownRenderer from '@/components/writing/MarkdownRenderer.vue'
import AgentThinkingIndicator from '@/components/chat/AgentThinkingIndicator.vue'
import PlanCard from '@/components/chat/PlanCard.vue'
import ToolCallTrace from '@/components/chat/ToolCallTrace.vue'
import type { ToolCall } from '@/components/chat/ToolCallTrace.vue'

const route = useRoute()
const convStore = useConversationStore()
const { trap, release: releaseTrap } = useFocusTrap()

const visible = ref(false)
const isFullscreen = ref(false)
const inputText = ref('')
const isComposing = ref(false)  // IME 输入法组合状态
const sending = ref(false)
const bodyRef = ref<HTMLElement | null>(null)
const scrollAnchor = ref<HTMLElement | null>(null)
const panelRef = ref<HTMLElement | null>(null)

const thinkState = ref<'thinking' | 'searching' | 'generating'>('thinking')
const currentTool = ref('')
const thinkElapsed = ref(0)
let thinkTimer: ReturnType<typeof setInterval> | null = null

const toolCalls = ref<ToolCall[]>([])
const activePlan = ref<any>(null)

/**
 * 把服务端给的 tool_trace 追加到工具调用轨迹里。
 * 后端以前只返回工具**名字**列表，轨迹面板因此一直是空的；
 * 现在带上入参（裁剪过）和结果摘要，展开就能看出"传了什么、返回了什么"。
 */
function pushToolTrace(trace: any) {
  if (!Array.isArray(trace) || !trace.length) return
  for (const item of trace) {
    toolCalls.value.push({
      tool_name: item?.tool || '未知工具',
      permission: 'auto',
      status: normalizeTraceStatus(item?.status),
      args: item?.args || {},
      result: item?.result_excerpt || '',
      // 写正文的工具回执里带前后对比：用户要能像审代码一样看改了什么
      diff: item?.diff,
      diff_title: item?.diff
        ? `第 ${item?.args?.chapter_number ?? currentChapterNum.value ?? '?'} 章 · 修改前后对比`
        : undefined,
      // 有对比就默认展开：改完正文最想立刻看到"改了哪几句"，不该让用户猜着去点
      _expanded: Boolean(item?.diff),
    })
  }
}

function normalizeTraceStatus(status?: string): ToolCall['status'] {
  switch (status) {
    case 'running': return 'running'
    case 'error': return 'error'
    case 'unverified': return 'unverified'
    default: return 'done'
  }
}

// ── 上次计划（服务端持久化）──
// 计划存在 LangGraph checkpoint 里：刷新页面、切走再回来都能看到上一轮做到哪一步
const persistedPlanHidden = ref(false)

const persistedSteps = computed<any[]>(() => {
  if (persistedPlanHidden.value) return []
  const plan: any = convStore.persistedPlan
  return plan?.has_plan ? (plan.steps || []) : []
})

const persistedSummary = computed(() => {
  const plan: any = convStore.persistedPlan
  if (!plan?.has_plan) return ''
  const p = plan.progress || {}
  const parts = [`${p.total || 0} 步`]
  if (p.completed) parts.push(`完成 ${p.completed}`)
  if (p.error) parts.push(`失败 ${p.error}`)
  if (p.unverified) parts.push(`待核验 ${p.unverified}`)
  if (p.pending) parts.push(`未执行 ${p.pending}`)
  const flags = plan.flags || {}
  if (flags.awaiting_approval) parts.push('等待确认')
  if (flags.stop_requested) parts.push('已停止')
  if (flags.budget_exceeded) parts.push('超预算暂停')
  if (flags.plan_degraded) parts.push('计划降级')
  return parts.join(' · ')
})

function stepDetail(step: any): string {
  const lines: string[] = []
  const stateLabel: Record<string, string> = {
    pending: '未执行', completed: '已完成', error: '出错', unverified: '待核验（可能已写入，请先核对正文）',
  }
  lines.push(`状态：${stateLabel[step.state] || step.state || '未知'}${step.tool ? `　工具：${step.tool}` : ''}`)
  // 关键参数（目标章节等）：不给的话用户看不出动的是哪一章
  if (step.arg_hint) lines.push(`目标：${step.arg_hint}`)
  if (step.result_excerpt) lines.push(step.result_excerpt)
  return lines.join('\n')
}

function dismissPersistedPlan() {
  persistedPlanHidden.value = true
}

const projectId = computed(() => route.params.id as string || '')
const projectTitle = ref('')

// 当前查看的章节：随消息带给后端（用户说"改正文"却没指明章节时，规划器据此消歧）
const currentChapterNum = computed(() => route.params.chapterNum as string | undefined)
watch(currentChapterNum, (val) => convStore.setCurrentChapter(val), { immediate: true })

// 对话历史列表
const showHistory = ref(false)
const historyList = ref<any[]>([])
const historyLoading = ref(false)

const hints = [
  '分析一下当前故事节奏',
  '主角的性格发展有什么建议？',
  '帮我构思下一章的情节',
  '当前世界观设定是否合理？',
]

function open() {
  visible.value = true
  loadHistoryList()
  // 打开面板就把上次的计划取回来（刷新页面后也还在）
  if (convStore.sessionId) convStore.loadPlan()
  nextTick(() => {
    scrollToBottom()
    if (panelRef.value) trap(panelRef.value)
  })
}

function minimize() {
  visible.value = false
  releaseTrap()
}

function close() {
  visible.value = false
  inputText.value = ''
  releaseTrap()
}

function sendHint(text: string) {
  inputText.value = text
  handleSend()
}

async function handleSend() {
  const text = inputText.value.trim()
  if (!text || sending.value) return
  inputText.value = ''
  sending.value = true
  // 新一轮开始：上次计划的"隐藏"标记复位（新计划跑完后要重新可见）
  persistedPlanHidden.value = false
  // 轨迹按轮清空：上一轮的工具调用留在面板里会让人以为是本轮做的
  toolCalls.value = []
  thinkState.value = 'thinking'
  currentTool.value = ''
  thinkElapsed.value = 0
  thinkTimer = setInterval(() => { thinkElapsed.value += 100 }, 100)

  try {
    if (!convStore.sessionId && projectId.value) {
      await convStore.createConversation(projectId.value, '')
    }
    // 走流式：用户能看到"在理解什么 / 打算怎么做 / 哪一步失败"
    // 带上当前章节：用户说"改正文"却没指明章节时，规划器据此消歧（否则会猜，曾猜中空的第 11 章）
    await convStore.sendMessageStream(text, (event: any) => {
      if (event.type === 'intent') {
        currentTool.value = `理解需求：${event.data?.intent || ''}`
      } else if (event.type === 'plan') {
        currentTool.value = '已生成执行计划'
      } else if (event.type === 'approval') {
        currentTool.value = '等待你确认计划'
      } else if (event.type === 'step_start') {
        currentTool.value = event.data?.description || event.data?.tool || ''
      } else if (event.type === 'step_done') {
        const idx = (event.data?.step || 1) - 1
        if (activePlan.value && idx >= 0 && idx < (activePlan.value.steps?.length || 0)) {
          activePlan.value.steps[idx].status = event.data?.status || 'completed'
        }
        pushToolTrace(event.data?.tool_trace)
      } else if (event.type === 'stopped') {
        currentTool.value = '已停止'
      } else if (event.type === 'error') {
        currentTool.value = ''
        ElMessage.error('执行失败：' + (event.data?.message || '未知错误'))
      }
    })
    updateActivePlan()
  } catch (e: any) {
    ElMessage.error('发送失败：' + (e.message || '未知错误'))
  } finally {
    sending.value = false
    if (thinkTimer) { clearInterval(thinkTimer); thinkTimer = null }
    await nextTick()
    scrollToBottom()
  }
}

function scrollToBottom() {
  scrollAnchor.value?.scrollIntoView({ behavior: 'smooth' })
}

// 运行中打断：请求后端在节点边界停下（服务端会给出"停在哪一步"的确定性文案）
async function handleStop() {
  const session = convStore.sessionId
  const previous = currentTool.value
  try {
    const delivered = await convStore.stopTurn()
    if (session !== convStore.sessionId || currentTool.value !== previous) return
    if (delivered) currentTool.value = '正在停止…'
    else ElMessage.info('当前没有正在执行的任务')
  } catch (e: any) {
    ElMessage.warning('停止请求发送失败：' + (e.message || '未知错误'))
  }
}

// ── 对话历史 ──
async function loadHistoryList() {
  if (!projectId.value) return
  historyLoading.value = true
  try {
    const res = await convStore.fetchConversations(projectId.value)
    historyList.value = convStore.conversations || []
  } catch {
    historyList.value = []
  } finally {
    historyLoading.value = false
  }
}

async function switchConversation(sid: string) {
  showHistory.value = false
  persistedPlanHidden.value = false
  // 轨迹属于上一个会话：不清空会把旧会话的正文修改对比显示到新会话里
  toolCalls.value = []
  try {
    await convStore.loadHistory(sid)
  } catch {
    // fallback
  }
}

async function newConversation() {
  showHistory.value = false
  persistedPlanHidden.value = false
  toolCalls.value = []
  if (projectId.value) {
    await convStore.createConversation(projectId.value, '')
    loadHistoryList()
  }
}

function formatHistoryTime(t: string) {
  if (!t) return ''
  const d = new Date(t)
  const now = new Date()
  const diff = now.getTime() - d.getTime()
  if (diff < 3600000) return Math.floor(diff / 60000) + '分钟前'
  if (diff < 86400000) return Math.floor(diff / 3600000) + '小时前'
  return d.toLocaleDateString('zh-CN')
}

// ── 确认/取消计划 ──
const pendingProposal = ref<any>(null)

function updateActivePlan() {
  const pending = convStore.taskProposals.filter((p: any) => p.status === 'pending')
  if (pending.length > 0) {
    const p = pending[0] as any
    activePlan.value = {
      taskId: p.task_id,
      title: p.title,
      description: p.description,
      steps: (p.params?.plan || []).map((s: any, i: number) => ({
        ...s,
        stepNumber: s.step || i + 1,
        title: s.description || s.tool || `步骤 ${i + 1}`,
        status: 'pending' as const,
      })),
    }
    pendingProposal.value = p
  } else {
    activePlan.value = null
    pendingProposal.value = null
  }
}

async function handleConfirm() {
  if (!pendingProposal.value || sending.value) return
  sending.value = true
  toolCalls.value = []  // 新一次执行：清掉上一轮轨迹
  thinkState.value = 'generating'
  currentTool.value = '正在执行计划...'
  try {
    await convStore.confirmPlan(true, (event: any) => {
      // 实时更新步骤状态
      if (!activePlan.value) return
      if (event.type === 'step_start') {
        currentTool.value = event.data?.description || event.data?.tool || ''
        const idx = (event.data?.step || 1) - 1
        if (idx >= 0 && idx < (activePlan.value.steps?.length || 0)) {
          activePlan.value.steps[idx].status = 'running'
        }
      } else if (event.type === 'step_done') {
        const idx = (event.data?.step || 1) - 1
        if (idx >= 0 && idx < (activePlan.value.steps?.length || 0)) {
          activePlan.value.steps[idx].status = event.data?.status || 'completed'
        }
        pushToolTrace(event.data?.tool_trace)
      } else if (event.type === 'error') {
        // 执行失败要落到具体步骤上，而不是让计划一直停在"执行中"
        currentTool.value = ''
        const running = activePlan.value.steps.find((s: any) => s.status === 'running')
        if (running) running.status = 'error'
      }
    })
    activePlan.value = null
    pendingProposal.value = null
  } catch (e: any) {
    ElMessage.error('执行失败：' + (e.message || '未知错误'))
  } finally {
    sending.value = false
    currentTool.value = ''
    await nextTick()
    scrollToBottom()
  }
}

async function handleReject() {
  if (!pendingProposal.value || sending.value) return
  sending.value = true
  try {
    await convStore.confirmPlan(false)
    activePlan.value = null
    pendingProposal.value = null
  } catch (e: any) {
    ElMessage.error('操作失败：' + (e.message || '未知错误'))
  } finally {
    sending.value = false
    await nextTick()
    scrollToBottom()
  }
}

// 刷新页面/切回会话后，从持久化计划里把上一轮的工具调用轨迹恢复出来
// （轨迹随计划进了 checkpoint；只在当前面板为空时恢复，避免和实时事件重复）
watch(() => convStore.persistedPlan, (plan: any) => {
  if (!plan?.has_plan || toolCalls.value.length) return
  for (const step of plan.steps || []) pushToolTrace(step.tool_trace)
}, { flush: 'post' })

// 会话一换，轨迹必须清空：否则新会话会显示上一个会话的工具调用与正文改动对比
// （上面的"为空才恢复"判断也让旧轨迹把新会话的恢复挡掉）
watch(() => convStore.sessionId, () => {
  toolCalls.value = []
  persistedPlanHidden.value = false
})

// 监听项目变化
watch(() => projectId.value, (id, oldId) => {
  if (id && id !== oldId) {
    // 切换项目：清空旧项目状态，加载新项目对话列表
    convStore.reset()
    activePlan.value = null
    pendingProposal.value = null
    showHistory.value = false
    loadHistoryList()
  }
})

onMounted(() => {
  if (projectId.value) {
    projectTitle.value = ''
  }
})

onUnmounted(() => {
  if (thinkTimer) clearInterval(thinkTimer)
})
</script>

<style scoped>
/* 悬浮按钮 */
.ai-float-btn {
  position: fixed;
  bottom: 24px;
  right: 24px;
  z-index: 999;
  width: 56px;
  height: 56px;
  box-shadow: var(--sc-shadow-lg);
  transition: transform var(--sc-transition-fast);
}

.ai-float-btn:hover {
  transform: scale(1.08);
}

/* 覆盖层 */
.ai-panel-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.3);
  z-index: 1000;
  display: flex;
  justify-content: flex-end;
}

/* 面板 */
.ai-panel {
  width: 420px;
  max-width: 90vw;
  height: 100%;
  background: var(--sc-bg-base);
  border-left: 1px solid var(--sc-border);
  display: flex;
  flex-direction: column;
  box-shadow: var(--sc-shadow-lg);
}

.ai-panel.fullscreen {
  width: 600px;
}

/* 滑入动画 */
.slide-right-enter-active,
.slide-right-leave-active {
  transition: all 0.25s ease-out;
}

.slide-right-enter-active .ai-panel,
.slide-right-leave-active .ai-panel {
  transition: transform 0.25s ease-out;
}

.slide-right-enter-from .ai-panel,
.slide-right-leave-to .ai-panel {
  transform: translateX(100%);
}

.slide-right-enter-from {
  opacity: 0;
}

/* 头部 */
.ai-panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-bottom: 1px solid var(--sc-border);
  flex-shrink: 0;
}

.header-title {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
  font-weight: 600;
  font-size: var(--sc-font-size-h3);
  color: var(--sc-text-primary);
}

.header-project {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
  font-weight: 400;
  margin-left: var(--sc-space-xs);
}

.header-actions {
  display: flex;
  gap: 2px;
}

/* 对话历史 */
.ai-history-list {
  flex: 1;
  overflow-y: auto;
  padding: var(--sc-space-md);
}
.history-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-md);
  color: var(--sc-text-primary);
  font-weight: 600;
}
.history-loading, .history-empty {
  text-align: center;
  color: var(--sc-text-disabled);
  padding: var(--sc-space-xl);
}
.history-item {
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-radius: var(--sc-radius-md);
  cursor: pointer;
  margin-bottom: 2px;
  transition: background var(--sc-transition-fast);
}
.history-item:hover { background: var(--sc-bg-hover); }
.history-item.active { background: var(--sc-primary-bg); }
.history-item-title {
  color: var(--sc-text-primary);
  font-size: var(--sc-font-size-body);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.history-item-meta {
  color: var(--sc-text-disabled);
  font-size: var(--sc-font-size-small);
}

/* 消息区 */
.ai-panel-body {
  flex: 1;
  overflow-y: auto;
  padding: var(--sc-space-md);
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-sm);
}

.ai-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

.ai-welcome {
  text-align: center;
  max-width: 300px;
}

.welcome-icon {
  font-size: 40px;
  margin-bottom: var(--sc-space-sm);
}

.ai-welcome p {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  margin-bottom: var(--sc-space-sm);
}

.welcome-hints {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sc-space-xs);
  justify-content: center;
}

/* 消息气泡 */
.ai-msg {
  display: flex;
  animation: msgIn 0.2s ease-out;
}

@keyframes msgIn {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: translateY(0); }
}

.ai-msg.user { justify-content: flex-end; }
.ai-msg.assistant { justify-content: flex-start; }
.ai-msg.system { justify-content: center; }

.msg-bubble {
  max-width: 88%;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-radius: var(--sc-radius-md);
  font-size: var(--sc-font-size-body);
  line-height: 1.7;
}

.user-bubble {
  background: var(--sc-primary);
  color: #fff;
  border-bottom-right-radius: 2px;
}

.ai-bubble {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  border-bottom-left-radius: 2px;
}

.system-bubble {
  background: var(--sc-warning-bg);
  color: var(--sc-warning);
  font-size: var(--sc-font-size-small);
  text-align: center;
  max-width: 95%;
}

.ai-plan {
  margin: var(--sc-space-xs) 0;
}

.plan-header-text {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sc-space-sm);
  font-size: var(--sc-font-size-caption);
  font-weight: 600;
  color: var(--sc-text-primary);
  margin-bottom: var(--sc-space-xs);
}

/* 上次计划（跨轮可见）比当前计划弱一档：它是回顾信息，不是待办 */
.persisted-plan {
  opacity: 0.92;
}

.persisted-plan .plan-header-text {
  color: var(--sc-text-secondary);
  font-weight: 500;
}

.plan-actions {
  display: flex;
  gap: var(--sc-space-sm);
  margin-top: var(--sc-space-sm);
  padding-top: var(--sc-space-sm);
  border-top: 1px dashed var(--sc-border);
}

/* 输入栏 */
.ai-panel-footer {
  display: flex;
  gap: var(--sc-space-xs);
  align-items: flex-end;
  padding: var(--sc-space-sm) var(--sc-space-md);
  border-top: 1px solid var(--sc-border);
  flex-shrink: 0;
}

.ai-panel-footer .el-textarea {
  flex: 1;
}
</style>
