<template>
  <div class="relationship-graph">
    <div ref="graphContainer" class="graph-container"></div>
    <div v-if="selectedEdge" class="edge-detail">
      <h4>{{ getNodeName(selectedEdge.source) }} ↔ {{ getNodeName(selectedEdge.target) }}</h4>
      <div class="detail-row">
        <strong>关系类型：</strong>
        <span>{{ getRelationTypeText(selectedEdge.type) }}</span>
      </div>
      <div class="detail-row">
        <strong>阶段：</strong>
        <span>{{ selectedEdge.stage || '未知' }}</span>
      </div>
      <div class="emotion-detail" v-if="selectedEdge.emotion">
        <div class="emotion-item">
          <span class="label">{{ getNodeName(selectedEdge.source) }} → {{ getNodeName(selectedEdge.target) }}</span>
          <span>{{ getEmotionText(selectedEdge.emotion['a→b']) }}</span>
        </div>
        <div class="emotion-item">
          <span class="label">{{ getNodeName(selectedEdge.target) }} → {{ getNodeName(selectedEdge.source) }}</span>
          <span>{{ getEmotionText(selectedEdge.emotion['b→a']) }}</span>
        </div>
      </div>
      <div class="detail-row" v-if="selectedEdge.summary">
        <strong>互动摘要：</strong>
        <p>{{ selectedEdge.summary }}</p>
      </div>
      <button class="btn-close" @click="selectedEdge = null">关闭</button>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as d3 from 'd3'

const props = defineProps({
  graphData: { type: Object, default: () => ({ nodes: [], edges: [] }) }
})

const graphContainer = ref(null)
const selectedEdge = ref(null)

let simulation = null
let svg = null

const getNodeName = (id) => {
  const node = props.graphData.nodes?.find(n => n.id === id)
  return node?.name || id
}

const getRelationTypeText = (type) => {
  const map = {
    friend: '朋友', enemy: '敌人', lover: '恋人',
    family: '家人', mentor: '师徒', rival: '对手'
  }
  return map[type] || type
}

const getEmotionText = (emotion) => {
  if (!emotion) return '未知'
  return `${emotion.emotion || '未知'} (${emotion.intensity || 0})`
}

const edgeColors = {
  friend: '#4CAF50', enemy: '#F44336', lover: '#E91E63',
  family: '#2196F3', mentor: '#FF9800', rival: '#9C27B0'
}

const renderGraph = () => {
  if (!graphContainer.value || !props.graphData.nodes?.length) return

  const container = graphContainer.value
  const width = container.clientWidth || 800
  const height = container.clientHeight || 500

  // 清除旧图
  d3.select(container).selectAll('svg').remove()

  svg = d3.select(container)
    .append('svg')
    .attr('width', width)
    .attr('height', height)

  const nodes = props.graphData.nodes.map(d => ({ ...d }))
  const edges = props.graphData.edges.map(d => ({ ...d }))

  // 力导向模拟
  simulation = d3.forceSimulation(nodes)
    .force('link', d3.forceLink(edges).id(d => d.id).distance(150))
    .force('charge', d3.forceManyBody().strength(-400))
    .force('center', d3.forceCenter(width / 2, height / 2))
    .force('collision', d3.forceCollide(40))

  // 绘制边
  const link = svg.append('g')
    .selectAll('line')
    .data(edges)
    .join('line')
    .attr('stroke', d => edgeColors[d.type] || '#999')
    .attr('stroke-width', d => Math.max(1, (d.strength || 0.5) * 5))
    .attr('stroke-opacity', 0.7)
    .style('cursor', 'pointer')
    .on('click', (event, d) => {
      event.stopPropagation()
      selectedEdge.value = d
    })

  // 绘制节点
  const node = svg.append('g')
    .selectAll('g')
    .data(nodes)
    .join('g')
    .style('cursor', 'pointer')
    .call(d3.drag()
      .on('start', (event, d) => {
        if (!event.active) simulation.alphaTarget(0.3).restart()
        d.fx = d.x
        d.fy = d.y
      })
      .on('drag', (event, d) => {
        d.fx = event.x
        d.fy = event.y
      })
      .on('end', (event, d) => {
        if (!event.active) simulation.alphaTarget(0)
        d.fx = null
        d.fy = null
      })
    )

  node.append('circle')
    .attr('r', d => d.type === 'character' ? 20 : 15)
    .attr('fill', d => d.type === 'character' ? '#007bff' : '#6c757d')

  node.append('text')
    .text(d => d.name)
    .attr('x', 25)
    .attr('y', 5)
    .attr('font-size', '13px')
    .attr('fill', '#333')

  simulation.on('tick', () => {
    link
      .attr('x1', d => d.source.x)
      .attr('y1', d => d.source.y)
      .attr('x2', d => d.target.x)
      .attr('y2', d => d.target.y)

    node.attr('transform', d => `translate(${d.x},${d.y})`)
  })
}

watch(() => props.graphData, () => {
  renderGraph()
}, { deep: true })

onMounted(() => {
  renderGraph()
})

onUnmounted(() => {
  if (simulation) simulation.stop()
})
</script>

<style scoped>
.relationship-graph {
  display: flex;
  gap: 1rem;
  height: 500px;
}

.graph-container {
  flex: 1;
  border: 1px solid #ddd;
  border-radius: 8px;
  background: #fafafa;
  min-height: 400px;
}

.edge-detail {
  width: 280px;
  padding: 1rem;
  border: 1px solid #ddd;
  border-radius: 8px;
  background: white;
  overflow-y: auto;
}

.edge-detail h4 {
  margin: 0 0 1rem;
  font-size: 1rem;
}

.detail-row {
  margin-bottom: 0.75rem;
}

.detail-row strong {
  display: block;
  font-size: 0.85rem;
  color: #666;
  margin-bottom: 0.25rem;
}

.detail-row p {
  margin: 0.25rem 0;
  font-size: 0.85rem;
  color: #333;
  line-height: 1.4;
}

.emotion-detail {
  margin-bottom: 0.75rem;
  padding: 0.5rem;
  background: #f5f5f5;
  border-radius: 4px;
}

.emotion-item {
  margin-bottom: 0.5rem;
  font-size: 0.85rem;
}

.emotion-item .label {
  display: block;
  color: #888;
  font-size: 0.8rem;
}

.btn-close {
  width: 100%;
  padding: 0.5rem;
  margin-top: 1rem;
  border: 1px solid #ddd;
  border-radius: 4px;
  background: #f5f5f5;
  cursor: pointer;
}
</style>
