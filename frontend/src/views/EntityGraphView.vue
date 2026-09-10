<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <div class="sc-page-header-left">
        <el-button text @click="$router.push(`/project/${projectId}/characters`)">
          <el-icon><ArrowLeft /></el-icon>
          返回角色列表
        </el-button>
        <h1 class="sc-page-title">实体关系图</h1>
      </div>
      <div class="sc-page-actions">
        <el-button @click="loadGraphData">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
      </div>
    </div>

    <!-- 加载状态 -->
    <LoadingOverlay :visible="loading" text="加载关系图数据中..." />

    <!-- 错误状态 -->
    <el-alert
      v-if="error && !loading"
      :title="error"
      type="error"
      show-icon
      :closable="false"
      class="error-alert"
    >
      <template #default>
        <el-button size="small" @click="loadGraphData">重试</el-button>
      </template>
    </el-alert>

    <!-- 空状态 -->
    <EmptyState
      v-if="!loading && !error && isEmptyGraph"
      description="暂无实体关系数据，请先创建实体和关联关系"
    />

    <!-- 图内容区域 -->
    <div v-if="!loading && !error && !isEmptyGraph" class="graph-content">
      <!-- 关系图 -->
      <div class="graph-section">
        <RelationshipGraph
          :graph-data="graphData"
          @node-click="onNodeClick"
          @edge-click="onEdgeClick"
        />
      </div>

      <!-- 侧边面板 -->
      <div class="side-panel">
        <!-- 选中详情 -->
        <el-card v-if="selectedNode" class="panel-card">
          <template #header>
            <div class="panel-card-header">
              <span class="card-title">节点详情</span>
              <el-button text size="small" @click="selectedNode = null">关闭</el-button>
            </div>
          </template>
          <div class="detail-item">
            <label>名称</label>
            <span>{{ selectedNode.name }}</span>
          </div>
          <div class="detail-item">
            <label>类型</label>
            <el-tag :type="getTypeTagType(selectedNode.type)" size="small">
              {{ getTypeText(selectedNode.type) }}
            </el-tag>
          </div>
          <div v-if="selectedNode.group" class="detail-item">
            <label>分组</label>
            <span>{{ selectedNode.group }}</span>
          </div>
          <div v-if="selectedNode.attributes" class="detail-item">
            <label>属性</label>
            <div
              v-for="(val, key) in selectedNode.attributes"
              :key="key"
              class="attr-row"
            >
              <span class="attr-key">{{ key }}</span>:
              <span class="attr-val">{{ val }}</span>
            </div>
          </div>
          <el-button
            type="primary"
            size="small"
            style="margin-top: 0.5rem"
            @click="goToEntity(selectedNode.id)"
          >
            查看详情
          </el-button>
        </el-card>

        <!-- 选中边 -->
        <el-card v-if="selectedEdge" class="panel-card">
          <template #header>
            <div class="panel-card-header">
              <span class="card-title">关系详情</span>
              <el-button text size="small" @click="selectedEdge = null">关闭</el-button>
            </div>
          </template>
          <div class="detail-item">
            <label>源实体</label>
            <span class="entity-link" @click="goToEntity(selectedEdge.source)">
              {{ getNodeName(selectedEdge.source) }}
            </span>
          </div>
          <div class="detail-item">
            <label>目标实体</label>
            <span class="entity-link" @click="goToEntity(selectedEdge.target)">
              {{ getNodeName(selectedEdge.target) }}
            </span>
          </div>
          <div class="detail-item">
            <label>关系类型</label>
            <el-tag size="small">{{ getRelationTypeText(selectedEdge.type) }}</el-tag>
          </div>
          <div class="detail-item">
            <label>强度</label>
            <span>{{ selectedEdge.strength || '--' }}</span>
          </div>
          <div v-if="selectedEdge.stage" class="detail-item">
            <label>阶段</label>
            <span>{{ selectedEdge.stage }}</span>
          </div>
          <div v-if="selectedEdge.summary" class="detail-item">
            <label>摘要</label>
            <p class="summary-text">{{ selectedEdge.summary }}</p>
          </div>
          <!-- 情感详情 -->
          <div v-if="selectedEdge.emotion" class="emotion-section">
            <label class="section-label">情感分析</label>
            <div class="emotion-item">
              <span class="emotion-arrow">
                {{ getNodeName(selectedEdge.source) }} → {{ getNodeName(selectedEdge.target) }}
              </span>
              <span>{{ getEmotionText(selectedEdge.emotion?.['a→b']) }}</span>
            </div>
            <div class="emotion-item">
              <span class="emotion-arrow">
                {{ getNodeName(selectedEdge.target) }} → {{ getNodeName(selectedEdge.source) }}
              </span>
              <span>{{ getEmotionText(selectedEdge.emotion?.['b→a']) }}</span>
            </div>
          </div>
        </el-card>

        <!-- 子图社区 -->
        <el-card v-if="subplotCommunities.length > 0" class="panel-card">
          <template #header>
            <span class="card-title">子图社区</span>
          </template>
          <LoadingOverlay v-if="subplotLoading" :visible="true" variant="skeleton" :rows="3" />
          <div v-else class="community-list">
            <el-card
              v-for="community in subplotCommunities"
              :key="community.id"
              class="community-item"
              shadow="hover"
            >
              <div class="community-header">
                <strong>{{ community.name }}</strong>
                <el-tag size="small">密度 {{ community.density?.toFixed(2) }}</el-tag>
              </div>
              <p v-if="community.description" class="community-desc">
                {{ community.description }}
              </p>
              <div class="community-nodes">
                <el-tag
                  v-for="nodeId in community.nodes"
                  :key="nodeId"
                  size="small"
                  type="info"
                  class="community-node-tag"
                  @click="goToEntity(nodeId)"
                >
                  {{ getNodeName(nodeId) }}
                </el-tag>
              </div>
            </el-card>
          </div>
        </el-card>
        <el-card v-else class="panel-card">
          <template #header>
            <span class="card-title">子图社区</span>
          </template>
          <EmptyState description="暂无子图社区数据" :image-size="60" />
        </el-card>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { defineAsyncComponent } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { GraphNode, GraphEdge, GraphData, SubplotCommunity, DirectionalEmotion, TagType } from '@/types'
import { useEntityStore } from '@/stores/entity'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
const RelationshipGraph = defineAsyncComponent({
  loader: () => import('@/components/graph/RelationshipGraph.vue'),
  loadingComponent: LoadingOverlay,
})

const route = useRoute()
const router = useRouter()
const entityStore = useEntityStore()

const projectId = computed(() => route.params.id as string)

const selectedNode = ref<GraphNode | null>(null)
const selectedEdge = ref<GraphEdge | null>(null)
const subplotCommunities = ref<SubplotCommunity[]>([])
const subplotLoading = ref(false)

const loading = computed(() => entityStore.loading)
const error = computed(() => entityStore.error)
const graphData = computed<GraphData>(() => entityStore.graphData || { nodes: [], edges: [] })

const isEmptyGraph = computed(() => {
  const gd = graphData.value
  return (!gd || !gd.nodes || gd.nodes.length === 0)
})

function getNodeName(id: string): string {
  const node = graphData.value.nodes?.find((n: GraphNode) => n.id === id)
  return node?.name || id
}

function getTypeText(type: string): string {
  const map: Record<string, string> = {
    character: '角色',
    location: '地点',
    item: '物品',
    faction: '势力',
  }
  return map[type] || type
}

function getTypeTagType(type: string): TagType {
  const map: Record<string, TagType> = {
    character: 'primary',
    location: 'success',
    item: 'warning',
    faction: 'danger',
  }
  return map[type] || 'info'
}

function getRelationTypeText(type: string): string {
  const map: Record<string, string> = {
    friend: '朋友',
    enemy: '敌人',
    lover: '恋人',
    family: '家人',
    mentor: '师徒',
    rival: '对手',
  }
  return map[type] || type
}

function getEmotionText(emotion?: DirectionalEmotion): string {
  if (!emotion) return '未知'
  return `${emotion.emotion || '未知'} (强度: ${emotion.intensity || 0})`
}

function onNodeClick(node: GraphNode) {
  selectedNode.value = node
  selectedEdge.value = null
}

function onEdgeClick(edge: GraphEdge) {
  selectedEdge.value = edge
  selectedNode.value = null
}

function goToEntity(id: string) {
  router.push(`/project/${projectId.value}/characters/${id}`)
}

async function loadGraphData() {
  try {
    await entityStore.fetchGraph(projectId.value)
  } catch {
    // 错误已在 store 中处理
  }
}

async function loadSubplots() {
  subplotLoading.value = true
  try {
    const { entityApi } = await import('@/api/entities')
    const res = await entityApi.getSubplots(projectId.value)
    subplotCommunities.value = ((res as any).data || res || []) as SubplotCommunity[]
  } catch {
    subplotCommunities.value = []
  } finally {
    subplotLoading.value = false
  }
}

onMounted(() => {
  loadGraphData()
  loadSubplots()
})
</script>

<style scoped>
.sc-page {
  padding: var(--sc-space-lg);
  max-width: 1400px;
  margin: 0 auto;
}

.sc-page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-lg);
}

.sc-page-header-left {
  display: flex;
  align-items: center;
  gap: var(--sc-space-md);
}

.sc-page-title {
  font-size: 1.5rem;
  font-weight: 600;
  color: var(--sc-text-primary, #e2e8f0);
  margin: 0;
}

.sc-page-actions {
  display: flex;
  gap: 0.5rem;
}

.graph-content {
  display: flex;
  gap: var(--sc-space-lg);
  min-height: 600px;
}

.graph-section {
  flex: 1;
  min-width: 0;
  background: var(--sc-bg-card, #1a1f2e);
  border: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 8px;
  overflow: hidden;
}

.side-panel {
  width: 320px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-md);
  overflow-y: auto;
  max-height: 700px;
}

.panel-card {
  background: var(--sc-bg-card, #1a1f2e);
  border: 1px solid rgba(255, 255, 255, 0.06);
}

.panel-card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.card-title {
  font-size: 0.95rem;
  font-weight: 600;
  color: var(--sc-text-primary, #e2e8f0);
}

.detail-item {
  margin-bottom: 0.75rem;
}

.detail-item label {
  display: block;
  font-size: 0.8rem;
  color: var(--sc-text-secondary, #94a3b8);
  margin-bottom: 0.25rem;
}

.detail-item span {
  color: var(--sc-text-primary, #e2e8f0);
  font-size: 0.9rem;
}

.entity-link {
  color: var(--sc-primary, #6366f1);
  cursor: pointer;
}

.entity-link:hover {
  text-decoration: underline;
}

.attr-row {
  font-size: 0.85rem;
  margin: 2px 0;
}

.attr-key {
  color: var(--sc-text-secondary, #94a3b8);
}

.attr-val {
  color: var(--sc-text-primary, #e2e8f0);
}

.summary-text {
  margin: 0.25rem 0;
  font-size: 0.85rem;
  color: var(--sc-text-secondary, #94a3b8);
  line-height: 1.5;
}

.emotion-section {
  margin-top: 0.5rem;
  padding-top: 0.5rem;
  border-top: 1px solid rgba(255, 255, 255, 0.06);
}

.section-label {
  display: block;
  font-size: 0.8rem;
  color: var(--sc-text-secondary, #94a3b8);
  margin-bottom: 0.5rem;
}

.emotion-item {
  font-size: 0.85rem;
  margin-bottom: 0.25rem;
}

.emotion-arrow {
  display: block;
  color: var(--sc-text-secondary, #94a3b8);
  font-size: 0.75rem;
}

.community-list {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.community-item {
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.06);
}

.community-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 0.25rem;
  color: var(--sc-text-primary, #e2e8f0);
}

.community-desc {
  font-size: 0.8rem;
  color: var(--sc-text-secondary, #94a3b8);
  margin: 0.25rem 0;
}

.community-nodes {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 0.5rem;
}

.community-node-tag {
  cursor: pointer;
}

.error-alert {
  margin-bottom: var(--sc-space-md);
}
</style>
