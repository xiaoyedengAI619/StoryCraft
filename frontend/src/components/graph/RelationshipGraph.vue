<template>
  <div class="relationship-graph">
    <div ref="graphContainer" class="graph-container" />
    <transition name="slide-right">
      <div v-if="selectedEdge" class="edge-detail">
        <h3>{{ getNodeName(selectedEdge.source) }} ↔ {{ getNodeName(selectedEdge.target) }}</h3>
        <div class="detail-section">
          <span class="detail-label">关系类型</span>
          <el-tag size="small">{{ getRelationTypeText(selectedEdge.type) }}</el-tag>
        </div>
        <div class="detail-section">
          <span class="detail-label">强度</span>
          <el-progress :percentage="(selectedEdge.strength || 0.5) * 100" :stroke-width="6" :color="'#6366F1'" />
        </div>
        <div class="detail-section">
          <span class="detail-label">阶段</span>
          <span class="detail-value">{{ selectedEdge.stage || '未知' }}</span>
        </div>
        <div v-if="selectedEdge.emotion" class="emotion-pair">
          <div class="emotion-item">
            <span class="emotion-arrow">{{ getNodeName(selectedEdge.source) }} → {{ getNodeName(selectedEdge.target) }}</span>
            <el-tag size="small" type="primary">
              {{ selectedEdge.emotion['a→b']?.emotion || '未知' }}
              ({{ selectedEdge.emotion['a→b']?.intensity || 0 }})
            </el-tag>
          </div>
          <div class="emotion-item">
            <span class="emotion-arrow">{{ getNodeName(selectedEdge.target) }} → {{ getNodeName(selectedEdge.source) }}</span>
            <el-tag size="small" type="warning">
              {{ selectedEdge.emotion['b→a']?.emotion || '未知' }}
              ({{ selectedEdge.emotion['b→a']?.intensity || 0 }})
            </el-tag>
          </div>
        </div>
        <div v-if="selectedEdge.summary" class="detail-section">
          <span class="detail-label">互动摘要</span>
          <p class="detail-summary">{{ selectedEdge.summary }}</p>
        </div>
        <el-button size="small" @click="selectedEdge = null" style="width: 100%; margin-top: 12px">
          关闭
        </el-button>
      </div>
    </transition>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as d3 from 'd3'
import type { GraphData, GraphEdge } from '@/types'

const props = withDefaults(defineProps<{
  graphData?: GraphData | null
  height?: number
}>(), {
  graphData: null,
  height: 500,
})

const graphContainer = ref<HTMLDivElement>()
const selectedEdge = ref<GraphEdge | null>(null)

let simulation: d3.Simulation<any, any> | null = null

const edgeColors: Record<string, string> = {
  friend: '#22C55E', enemy: '#EF4444', lover: '#EC4899',
  family: '#3B82F6', mentor: '#F59E0B', rival: '#8B5CF6',
  ally: '#6366F1', neutral: '#64748B',
}

function getNodeName(id: string | { id: string; name: string }): string {
  if (typeof id === 'object') return (id as any).name || ''
  const node = props.graphData?.nodes?.find(n => n.id === id)
  return node?.name || String(id)
}

function getRelationTypeText(type: string): string {
  const map: Record<string, string> = {
    friend: '朋友', enemy: '敌人', lover: '恋人',
    family: '家人', mentor: '师徒', rival: '对手',
    ally: '盟友', neutral: '中立',
  }
  return map[type] || type
}

function renderGraph() {
  const container = graphContainer.value
  if (!container || !props.graphData?.nodes?.length) return

  // 清除旧图
  d3.select(container).selectAll('svg').remove()

  const width = container.clientWidth || 800
  const height = props.height

  const svg = d3.select(container)
    .append('svg')
    .attr('width', width)
    .attr('height', height)

  // 缩放
  const g = svg.append('g')
  svg.call(d3.zoom<any, unknown>()
    .scaleExtent([0.3, 3])
    .on('zoom', (event) => {
      g.attr('transform', event.transform)
    })
  )

  const nodes = props.graphData.nodes.map(d => ({ ...d }))
  const edges = props.graphData.edges.map(d => ({ ...d }))

  // 颜色映射
  const typeColors: Record<string, string> = {
    character: '#6366F1', location: '#22C55E', item: '#F59E0B', faction: '#EF4444',
  }

  simulation = d3.forceSimulation(nodes as any)
    .force('link', d3.forceLink(edges).id((d: any) => d.id).distance(120))
    .force('charge', d3.forceManyBody().strength(-350))
    .force('center', d3.forceCenter(width / 2, height / 2))
    .force('collision', d3.forceCollide(35))

  // 边
  const link = g.append('g')
    .selectAll('line')
    .data(edges)
    .join('line')
    .attr('stroke', (d: any) => edgeColors[d.type] || '#64748B')
    .attr('stroke-width', (d: any) => Math.max(1.5, (d.strength || 0.5) * 4))
    .attr('stroke-opacity', 0.6)
    .style('cursor', 'pointer')
    .on('click', (_event: any, d: any) => {
      selectedEdge.value = d
    })

  // 节点
  const node = g.append('g')
    .selectAll('g')
    .data(nodes)
    .join('g')
    .style('cursor', 'pointer')
    .call(d3.drag<any, any>()
      .on('start', (event, d) => {
        if (!event.active) simulation?.alphaTarget(0.3).restart()
        d.fx = d.x; d.fy = d.y
      })
      .on('drag', (event, d) => {
        d.fx = event.x; d.fy = event.y
      })
      .on('end', (event, d) => {
        if (!event.active) simulation?.alphaTarget(0)
        d.fx = null; d.fy = null
      })
    )

  node.append('circle')
    .attr('r', (d: any) => d.type === 'character' ? 20 : 14)
    .attr('fill', (d: any) => typeColors[d.type] || '#64748B')
    .attr('stroke', '#1A1F2E')
    .attr('stroke-width', 2)

  node.append('text')
    .text((d: any) => d.name)
    .attr('x', (d: any) => d.type === 'character' ? 25 : 19)
    .attr('y', 5)
    .attr('font-size', '12px')
    .attr('fill', '#E2E8F0')
    .attr('font-family', 'var(--sc-font-sans)')

  simulation.on('tick', () => {
    link
      .attr('x1', (d: any) => d.source.x)
      .attr('y1', (d: any) => d.source.y)
      .attr('x2', (d: any) => d.target.x)
      .attr('y2', (d: any) => d.target.y)

    node.attr('transform', (d: any) => `translate(${d.x},${d.y})`)
  })
}

watch(() => props.graphData, renderGraph, { deep: true })
onMounted(renderGraph)
onUnmounted(() => { simulation?.stop() })
</script>

<style scoped>
.relationship-graph {
  display: flex;
  gap: var(--sc-space-md);
}

.graph-container {
  flex: 1;
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-lg);
  background: var(--sc-bg-hover);
  overflow: hidden;
}

.edge-detail {
  width: 280px;
  flex-shrink: 0;
  padding: var(--sc-space-md);
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-lg);
  overflow-y: auto;
}

.edge-detail h3 {
  font-size: var(--sc-font-size-body);
  margin: 0 0 var(--sc-space-md);
  color: var(--sc-text-primary);
}

.detail-section {
  margin-bottom: var(--sc-space-sm);
}

.detail-label {
  display: block;
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
  margin-bottom: 4px;
}

.detail-value {
  color: var(--sc-text-primary);
  font-size: var(--sc-font-size-caption);
}

.detail-summary {
  margin: 4px 0 0;
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
  line-height: 1.5;
}

.emotion-pair {
  margin-bottom: var(--sc-space-sm);
  padding: var(--sc-space-sm);
  background: var(--sc-bg-hover);
  border-radius: var(--sc-radius-sm);
}

.emotion-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}

.emotion-arrow {
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
}

.slide-right-enter-active,
.slide-right-leave-active {
  transition: all var(--sc-transition);
}

.slide-right-enter-from,
.slide-right-leave-to {
  transform: translateX(20px);
  opacity: 0;
}
</style>
