<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">
        <el-button
          type="text"
          @click="goBack"
        >
          分卷管理
        </el-button>
        <span class="separator">/</span>
        {{ volume?.title || '加载中...' }}
      </h1>
    </div>

    <LoadingOverlay :visible="volumeStore.loading" text="加载分卷详情..." />

    <div v-if="!volumeStore.loading && volume" class="volume-detail">
      <!-- 分卷信息头部 -->
      <el-card shadow="hover" class="volume-header-card">
        <div class="volume-header">
          <el-tag type="primary" size="large">
            第 {{ volume.volume_number }} 卷
          </el-tag>
          <div class="header-info">
            <h2 class="header-title">{{ volume.title }}</h2>
            <p v-if="volume.description" class="header-desc">
              {{ volume.description }}
            </p>
          </div>
          <div class="header-meta">
            <span>创建于：{{ formatDate(volume.created_at) }}</span>
            <span>更新于：{{ formatDate(volume.updated_at) }}</span>
          </div>
        </div>
        <div class="volume-summary">
          <div class="summary-item">
            <span class="summary-label">章节范围</span>
            <span class="summary-value">第 {{ volume.chapter_start }} - {{ volume.chapter_end }} 章</span>
          </div>
          <div class="summary-item" v-if="volume.core_conflict">
            <span class="summary-label">核心冲突</span>
            <span class="summary-value">{{ volume.core_conflict }}</span>
          </div>
          <div class="summary-item" v-if="volume.climax">
            <span class="summary-label">高潮场景</span>
            <span class="summary-value">{{ volume.climax }}</span>
          </div>
        </div>
      </el-card>

      <!-- 标签页 -->
      <el-tabs v-model="activeTab" type="border-card" class="detail-tabs">
        <!-- 节拍表 -->
        <el-tab-pane label="节拍表" name="beats">
          <div class="tab-toolbar">
            <el-button
              type="primary"
              size="small"
              :loading="beatSaving"
              @click="handleSaveBeats"
            >
              保存节拍表
            </el-button>
            <el-button size="small" @click="handleAddBeat">
              添加节拍
            </el-button>
          </div>

          <LoadingOverlay
            :visible="beatLoading"
            :variant="'skeleton'"
            :rows="5"
          />

          <div v-if="!beatLoading" class="beat-table-container">
            <div v-if="beatList.length === 0" class="table-empty">
              <EmptyState description="暂无节拍数据" />
            </div>

            <el-table
              v-else
              :data="beatList"
              border
              stripe
              style="width: 100%"
            >
              <el-table-column prop="type" label="类型" width="80">
                <template #default="{ row }">
                  <el-tag :type="row.type === '危机' ? 'danger' : row.type === '反转' ? 'warning' : row.type === '至暗' ? 'info' : 'success'" size="small">{{ row.type }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="event" label="事件" min-width="200" show-overflow-tooltip />
              <el-table-column prop="resolution" label="结果/影响" min-width="200" show-overflow-tooltip />
              <el-table-column label="操作" width="80" fixed="right">
                <template #default="{ $index }">
                  <el-button
                    type="danger"
                    size="small"
                    :icon="Delete"
                    circle
                    @click="handleRemoveBeat($index)"
                  />
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <!-- 时间线 -->
        <el-tab-pane label="时间线" name="timeline">
          <div class="tab-toolbar">
            <el-button
              type="primary"
              size="small"
              :loading="tlSaving"
              @click="handleSaveTimeline"
            >
              保存时间线
            </el-button>
            <el-button size="small" @click="handleAddTimelineEntry">
              添加时间点
            </el-button>
          </div>

          <LoadingOverlay
            :visible="tlLoading"
            :variant="'skeleton'"
            :rows="5"
          />

          <div v-if="!tlLoading" class="timeline-container">
            <div v-if="tlEntries.length === 0" class="table-empty">
              <EmptyState description="暂无时间线数据" />
            </div>

            <el-timeline v-else>
              <el-timeline-item
                v-for="(entry, idx) in tlEntries"
                :key="entry.entry_id || idx"
                :timestamp="entry.timepoint || '未设置'"
                placement="top"
                type="primary"
                :hollow="false"
              >
                <el-card shadow="hover" class="timeline-card">
                  <div class="timeline-entry-header">
                    <el-tag size="small">
                      第 {{ entry.chapter_number || idx + 1 }} 章
                    </el-tag>
                    <div class="timeline-entry-actions">
                      <el-button
                        type="primary"
                        size="small"
                        :icon="Edit"
                        circle
                        @click="handleEditTimelineEntry(idx)"
                      />
                      <el-button
                        type="danger"
                        size="small"
                        :icon="Delete"
                        circle
                        @click="handleRemoveTimelineEntry(idx)"
                      />
                    </div>
                  </div>
                  <p class="timeline-event">{{ entry.event || '暂无事件描述' }}</p>
                  <div v-if="entry.duration" class="timeline-duration">
                    持续：{{ entry.duration }}
                  </div>
                  <div
                    v-if="entry.character_focus && entry.character_focus.length"
                    class="timeline-focus"
                  >
                    <el-tag
                      v-for="(ch, cIdx) in entry.character_focus"
                      :key="cIdx"
                      size="small"
                      type="info"
                    >
                      {{ ch }}
                    </el-tag>
                  </div>
                </el-card>
              </el-timeline-item>
            </el-timeline>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 时间线条目编辑对话框 -->
    <el-dialog
      v-model="tlDialogVisible"
      title="编辑时间线条目"
      width="500px"
      destroy-on-close
    >
      <el-form :model="tlForm" label-width="100px">
        <el-form-item label="章节序号">
          <el-input-number
            v-model="tlForm.chapter_number"
            :min="1"
          />
        </el-form-item>
        <el-form-item label="时间点">
          <el-input
            v-model="tlForm.timepoint"
            placeholder="例如：黎明破晓前 / 大战第三天后"
          />
        </el-form-item>
        <el-form-item label="事件描述">
          <el-input
            v-model="tlForm.event"
            type="textarea"
            :rows="3"
            placeholder="描述此时间点发生的事件"
          />
        </el-form-item>
        <el-form-item label="持续时间">
          <el-input
            v-model="tlForm.duration"
            placeholder="例如：三天 / 一个时辰 / 瞬间"
          />
        </el-form-item>
        <el-form-item label="焦点角色">
          <el-input
            v-model="tlForm.character_focus_input"
            type="textarea"
            :rows="2"
            placeholder="每行一个角色名"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="tlDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="handleConfirmTimelineEdit">
          确定
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Edit, Delete } from '@element-plus/icons-vue'
import { useVolumeStore } from '@/stores/volume'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { Beat, TimelineEntry } from '@/types'

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string
const volumeId = route.params.vid as string
const volumeStore = useVolumeStore()

const activeTab = ref('beats')
const beatLoading = ref(false)
const beatSaving = ref(false)
const tlLoading = ref(false)
const tlSaving = ref(false)

const beatList = ref<(Beat & { temp_id?: string })[]>([])
const tlEntries = ref<(TimelineEntry & { temp_id?: string })[]>([])

// 时间线对话框
const tlDialogVisible = ref(false)
const tlEditingIdx = ref(-1)
const tlForm = reactive({
  chapter_number: 1,
  timepoint: '',
  event: '',
  duration: '',
  character_focus_input: '',
})

const volume = computed(() => volumeStore.currentVolume)

function formatDate(dateStr: string): string {
  if (!dateStr) return '-'
  try {
    return new Date(dateStr).toLocaleString('zh-CN')
  } catch {
    return dateStr
  }
}

function goBack() {
  router.push(`/project/${projectId}/volumes`)
}

onMounted(async () => {
  try {
    await volumeStore.fetchVolume(projectId, volumeId)
  } catch (e: any) {
    ElMessage.error('加载分卷失败：' + (e.message || '未知错误'))
  }
  loadBeats()
  loadTimeline()
})

// 节拍表
async function loadBeats() {
  beatLoading.value = true
  try {
    const raw: any = await volumeStore.fetchBeatSheet(projectId, volumeId)
    if (raw) {
      // 将 crisis_chain / mid_reversal / lowest_point / payoff 合并为统一节拍列表
      const beats: any[] = []
      let idx = 0
      for (const c of (raw.crisis_chain || [])) {
        beats.push({ id: ++idx, type: '危机', event: c.crisis || '', resolution: c.resolution || '', chapter: c.chapter || '' })
      }
      if (raw.mid_reversal?.event) {
        beats.push({ id: ++idx, type: '反转', event: raw.mid_reversal.event || '', resolution: raw.mid_reversal.impact || '', chapter: raw.mid_reversal.chapter || '' })
      }
      if (raw.lowest_point?.event) {
        beats.push({ id: ++idx, type: '至暗', event: raw.lowest_point.event || '', resolution: raw.lowest_point.description || '', chapter: raw.lowest_point.chapter || '' })
      }
      if (raw.payoff?.setup) {
        beats.push({ id: ++idx, type: '回报', event: raw.payoff.setup || '', resolution: raw.payoff.payoff || '', chapter: raw.payoff.chapter || '' })
      }
      beatList.value = beats
    }
  } catch {
    beatList.value = []
  } finally {
    beatLoading.value = false
  }
}

function handleAddBeat() {
  beatList.value.push({
    id: beatList.value.length + 100,
    type: '危机',
    event: '',
    resolution: '',
  })
}

function handleRemoveBeat(idx: number) {
  beatList.value.splice(idx, 1)
}

async function handleSaveBeats() {
  beatSaving.value = true
  try {
    // 只保存 AI 没生成的字段，保留已有数据
    const crisis_chain = beatList.value
      .filter(b => b.type === '危机')
      .map(b => ({ crisis: b.event, resolution: b.resolution }))
    const mid_reversal = beatList.value.find(b => b.type === '反转')
    const lowest_point = beatList.value.find(b => b.type === '至暗')
    const payoff = beatList.value.find(b => b.type === '回报')
    
    await volumeStore.saveBeatSheet(projectId, volumeId, {
      crisis_chain: crisis_chain.length > 0 ? crisis_chain : undefined,
      mid_reversal: mid_reversal ? { event: mid_reversal.event, impact: mid_reversal.resolution } : undefined,
      lowest_point: lowest_point ? { event: lowest_point.event, description: lowest_point.resolution } : undefined,
      payoff: payoff ? { setup: payoff.event, payoff: payoff.resolution } : undefined,
    })
    ElMessage.success('节拍表保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    beatSaving.value = false
  }
}

// 时间线
async function loadTimeline() {
  tlLoading.value = true
  try {
    await volumeStore.fetchTimeline(projectId, volumeId)
    const tl = volumeStore.timeline
    if (tl && Array.isArray(tl)) {
      tlEntries.value = tl.map((e: any) => ({ ...e, duration: e.duration || e.span || '' }))
    } else {
      tlEntries.value = []
    }
  } catch {
    tlEntries.value = []
  } finally {
    tlLoading.value = false
  }
}

function handleAddTimelineEntry() {
  tlEntries.value.push({
    entry_id: '',
    chapter_number: tlEntries.value.length + 1,
    timepoint: '',
    event: '',
    duration: '',
    character_focus: [],
  } as TimelineEntry)
}

function handleRemoveTimelineEntry(idx: number) {
  tlEntries.value.splice(idx, 1)
}

function handleEditTimelineEntry(idx: number) {
  tlEditingIdx.value = idx
  const entry = tlEntries.value[idx]
  tlForm.chapter_number = entry.chapter_number
  tlForm.timepoint = entry.timepoint || ''
  tlForm.event = entry.event || ''
  tlForm.duration = entry.duration || ''
  tlForm.character_focus_input = (entry.character_focus || []).join('\n')
  tlDialogVisible.value = true
}

function handleConfirmTimelineEdit() {
  const idx = tlEditingIdx.value
  if (idx >= 0 && idx < tlEntries.value.length) {
    const entry = tlEntries.value[idx]
    entry.chapter_number = tlForm.chapter_number
    entry.timepoint = tlForm.timepoint
    entry.event = tlForm.event
    entry.duration = tlForm.duration
    entry.character_focus = tlForm.character_focus_input
      .split('\n')
      .map(s => s.trim())
      .filter(Boolean)
  }
  tlDialogVisible.value = false
}

async function handleSaveTimeline() {
  tlSaving.value = true
  try {
    const entries = tlEntries.value.map(({ temp_id, ...rest }) => rest)
    await volumeStore.saveTimeline(projectId, volumeId, { timeline: entries })
    ElMessage.success('时间线保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    tlSaving.value = false
  }
}
</script>

<style scoped>
.volume-detail {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-lg);
}

.separator {
  margin: 0 var(--sc-space-sm);
  color: var(--sc-text-secondary);
  font-weight: 400;
}

.volume-header-card {
  margin-bottom: var(--sc-space-sm);
}

.volume-header {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-md);
}

.header-info {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-xs);
}

.header-title {
  margin: 0;
  font-size: 1.5rem;
  color: var(--sc-text-primary);
}

.header-desc {
  margin: 0;
  color: var(--sc-text-secondary);
  font-size: 0.95rem;
  line-height: 1.5;
}

.header-meta {
  display: flex;
  gap: var(--sc-space-lg);
  font-size: 0.8rem;
  color: var(--sc-text-secondary);
}

.detail-tabs {
  flex: 1;
}

.tab-toolbar {
  display: flex;
  gap: var(--sc-space-sm);
  margin-bottom: var(--sc-space-md);
}

.table-empty {
  padding: var(--sc-space-lg) 0;
}

.beat-table-container {
  min-height: 200px;
}

.timeline-container {
  padding: var(--sc-space-md) 0;
}

.timeline-card {
  margin-bottom: var(--sc-space-sm);
}

.timeline-entry-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-sm);
}

.timeline-entry-actions {
  display: flex;
  gap: var(--sc-space-xs);
}

.timeline-event {
  margin: 0 0 var(--sc-space-sm) 0;
  color: var(--sc-text-primary);
  line-height: 1.5;
}

.timeline-duration {
  font-size: 0.8rem;
  color: var(--sc-text-secondary);
  margin-bottom: var(--sc-space-sm);
}

.timeline-focus {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sc-space-xs);
}
</style>
