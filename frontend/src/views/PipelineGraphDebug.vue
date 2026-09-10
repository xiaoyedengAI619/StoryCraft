<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>管道调试</h2>
      <div class="header-controls">
        <el-select
          v-model="selectedPipelineId"
          placeholder="选择管道"
          style="width: 240px;"
          @change="onPipelineChange"
        >
          <el-option
            v-for="p in pipelines"
            :key="p.pipeline_id"
            :label="p.name"
            :value="p.pipeline_id"
          />
        </el-select>
      </div>
    </div>

    <LoadingOverlay :visible="loading" text="加载管道数据..." />

    <div v-if="!loading" class="page-body">
      <div class="debug-layout">
        <!-- 左侧：DAG 图占位 -->
        <div class="graph-panel">
          <h3 class="panel-title">管道 DAG 图</h3>
          <div v-if="graphData" class="graph-container">
            <div class="graph-placeholder">
              <svg viewBox="0 0 800 500" class="graph-svg">
                <!-- 节点 -->
                <template v-for="(node, idx) in graphData.nodes" :key="node.node_id">
                  <g :transform="`translate(${nodePositions[idx].x}, ${nodePositions[idx].y})`">
                    <rect
                      :width="140"
                      :height="52"
                      rx="8"
                      :fill="nodeFill(node.status)"
                      stroke="var(--sc-border)"
                      stroke-width="1.5"
                    />
                    <text
                      x="70"
                      y="22"
                      text-anchor="middle"
                      :fill="nodeTextFill(node.status)"
                      font-size="13"
                      font-weight="600"
                    >{{ node.label }}</text>
                    <text
                      x="70"
                      y="40"
                      text-anchor="middle"
                      :fill="nodeTextFill(node.status)"
                      font-size="11"
                      opacity="0.7"
                    >{{ node.type }}</text>
                  </g>
                </template>
                <!-- 边 -->
                <line
                  v-for="(edge, ei) in graphData.edges"
                  :key="'e' + ei"
                  :x1="getEdgePos(edge.source).x"
                  :y1="getEdgePos(edge.source).y"
                  :x2="getEdgePos(edge.target).x"
                  :y2="getEdgePos(edge.target).y"
                  stroke="var(--sc-primary)"
                  stroke-width="2"
                  stroke-opacity="0.5"
                  marker-end="url(#arrowhead)"
                />
                <defs>
                  <marker id="arrowhead" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto">
                    <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--sc-primary)" opacity="0.5" />
                  </marker>
                </defs>
              </svg>
            </div>
          </div>
          <EmptyState v-else description="请选择管道查看 DAG 图" :imageSize="80" />
        </div>

        <!-- 右侧：步骤时间线 -->
        <div class="timeline-panel">
          <h3 class="panel-title">管道步骤</h3>
          <div v-if="selectedSteps.length" class="steps-list">
            <el-timeline>
              <el-timeline-item
                v-for="step in selectedSteps"
                :key="step.step_id"
                :timestamp="formatTimestamp(step)"
                :type="stepTimelineType(step.status)"
                placement="top"
              >
                <div class="step-card">
                  <div class="step-header">
                    <span class="step-name">{{ step.name }}</span>
                    <el-tag :type="stepTagType(step.status)" size="small" effect="dark">
                      {{ stepStatusLabel(step.status) }}
                    </el-tag>
                  </div>
                  <div class="step-times">
                    <span v-if="step.started_at">开始：{{ formatDateTime(step.started_at) }}</span>
                    <span v-if="step.completed_at">完成：{{ formatDateTime(step.completed_at) }}</span>
                  </div>
                  <div v-if="step.error" class="step-error">
                    <el-alert :title="step.error" type="error" show-icon :closable="false" />
                  </div>
                </div>
              </el-timeline-item>
            </el-timeline>
          </div>
          <EmptyState v-else description="暂无步骤数据" :imageSize="80" />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { usePipelineStore } from '@/stores/pipeline'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { Pipeline, PipelineStep, PipelineNode, TagType } from '@/types'

const route = useRoute()
const projectId = route.params.id as string
const store = usePipelineStore()

const loading = ref(false)
const pipelines = ref<Pipeline[]>([])
const graphData = ref<{ nodes: PipelineNode[]; edges: any[] } | null>(null)
const selectedPipelineId = ref('')

const selectedSteps = computed(() => {
  const p = pipelines.value.find((p) => p.pipeline_id === selectedPipelineId.value)
  return p?.steps || []
})

const nodePositions = computed(() => {
  if (!graphData.value) return []
  const nodes = graphData.value.nodes
  const cols = 3
  return nodes.map((_: any, idx: number) => {
    const col = idx % cols
    const row = Math.floor(idx / cols)
    return {
      x: 60 + col * 240,
      y: 60 + row * 120,
    }
  })
})

function getEdgePos(nodeId: string) {
  const idx = graphData.value?.nodes.findIndex((n) => n.node_id === nodeId) ?? -1
  if (idx >= 0 && nodePositions.value[idx]) {
    return {
      x: nodePositions.value[idx].x + 140,
      y: nodePositions.value[idx].y + 26,
    }
  }
  return { x: 0, y: 0 }
}

function nodeFill(status: string) {
  switch (status) {
    case 'completed': return 'rgba(34, 197, 94, 0.15)'
    case 'running': return 'rgba(99, 102, 241, 0.2)'
    case 'error': return 'rgba(239, 68, 68, 0.15)'
    default: return 'var(--sc-bg-card)'
  }
}

function nodeTextFill(status: string) {
  switch (status) {
    case 'completed': return 'var(--sc-success)'
    case 'running': return 'var(--sc-primary)'
    case 'error': return 'var(--sc-danger)'
    default: return 'var(--sc-text-secondary)'
  }
}

function stepTimelineType(status: string) {
  switch (status) {
    case 'completed': return 'success'
    case 'running': return 'primary'
    case 'error': return 'danger'
    default: return 'info'
  }
}

function stepTagType(status: string): TagType {
  switch (status) {
    case 'completed': return 'success'
    case 'running': return 'primary'
    case 'error': return 'danger'
    default: return 'info'
  }
}

function stepStatusLabel(status: string) {
  switch (status) {
    case 'idle': return '等待中'
    case 'running': return '执行中'
    case 'completed': return '已完成'
    case 'error': return '失败'
    default: return status
  }
}

function formatTimestamp(step: PipelineStep) {
  if (step.completed_at) return formatDateTime(step.completed_at)
  if (step.started_at) return formatDateTime(step.started_at)
  return ''
}

function formatDateTime(iso: string) {
  if (!iso) return '-'
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

function onPipelineChange() {
  loadGraph()
}

async function loadGraph() {
  try {
    graphData.value = (await store.fetchPipelineGraph(projectId)) as any
  } catch {
    graphData.value = null
  }
}

onMounted(async () => {
  loading.value = true
  try {
    await store.fetchPipelines(projectId)
    pipelines.value = store.pipelines || []
    if (pipelines.value.length > 0) {
      selectedPipelineId.value = pipelines.value[0].pipeline_id
      await loadGraph()
    }
  } catch (e: any) {
    ElMessage.error('加载管道数据失败：' + (e.message || '未知错误'))
  } finally {
    loading.value = false
  }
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

.header-controls {
  display: flex;
  gap: var(--sc-space-sm);
}

.page-body {
  min-height: 0;
}

.debug-layout {
  display: grid;
  grid-template-columns: 1fr 420px;
  gap: var(--sc-space-lg);
  min-height: 500px;
}

/* ---- 左侧图面板 ---- */
.graph-panel {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-lg);
  padding: var(--sc-space-md);
  display: flex;
  flex-direction: column;
}

.panel-title {
  font-size: var(--sc-font-size-h3);
  color: var(--sc-text-primary);
  margin: 0 0 var(--sc-space-md) 0;
}

.graph-container {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

.graph-placeholder {
  width: 100%;
  height: 100%;
  min-height: 360px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.graph-svg {
  width: 100%;
  height: 100%;
}

/* ---- 右侧时间线 ---- */
.timeline-panel {
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-lg);
  padding: var(--sc-space-md);
  overflow-y: auto;
}

.steps-list {
  max-height: 560px;
  overflow-y: auto;
  padding-right: var(--sc-space-sm);
}

.step-card {
  padding: var(--sc-space-sm);
  background: var(--sc-bg-elevated);
  border-radius: var(--sc-radius-sm);
  border: 1px solid var(--sc-border-light);
}

.step-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}

.step-name {
  font-weight: 600;
  font-size: var(--sc-font-size-body);
  color: var(--sc-text-primary);
}

.step-times {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
}

.step-error {
  margin-top: var(--sc-space-sm);
}
</style>
