<template>
  <div ref="container" class="pipeline-graph" />
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as d3 from 'd3'
import type { PipelineGraph as PipelineGraphData } from '@/types'

const props = defineProps<{
  graphData: PipelineGraphData | null
  height?: number
}>()

const container = ref<HTMLDivElement>()
let simulation: d3.Simulation<any, any> | null = null

const statusColors: Record<string, string> = {
  idle: '#64748B',
  running: '#3B82F6',
  completed: '#22C55E',
  error: '#EF4444',
}

function renderGraph() {
  if (!container.value || !props.graphData?.nodes?.length) return

  d3.select(container.value).selectAll('svg').remove()

  const width = container.value.clientWidth || 800
  const h = props.height || 400
  const nodes = props.graphData.nodes.map(d => ({ ...d }))
  const edges = props.graphData.edges.map(d => ({ ...d }))

  const svg = d3.select(container.value)
    .append('svg')
    .attr('width', width)
    .attr('height', h)

  simulation = d3.forceSimulation(nodes as any)
    .force('link', d3.forceLink(edges).id((d: any) => d.node_id).distance(150))
    .force('charge', d3.forceManyBody().strength(-300))
    .force('center', d3.forceCenter(width / 2, h / 2))

  const link = svg.append('g')
    .selectAll('line')
    .data(edges)
    .join('line')
    .attr('stroke', '#2D3548')
    .attr('stroke-width', 2)
    .attr('marker-end', 'url(#arrowhead)')

  svg.append('defs').append('marker')
    .attr('id', 'arrowhead')
    .attr('viewBox', '0 -5 10 10')
    .attr('refX', 20)
    .attr('refY', 0)
    .attr('markerWidth', 6)
    .attr('markerHeight', 6)
    .attr('orient', 'auto')
    .append('path')
    .attr('d', 'M0,-5L10,0L0,5')
    .attr('fill', '#2D3548')

  const node = svg.append('g')
    .selectAll('g')
    .data(nodes)
    .join('g')

  node.append('rect')
    .attr('width', 100)
    .attr('height', 40)
    .attr('x', -50)
    .attr('y', -20)
    .attr('rx', 8)
    .attr('fill', (d: any) => statusColors[d.status] || '#64748B')
    .attr('fill-opacity', 0.85)
    .attr('stroke', (d: any) => statusColors[d.status] || '#64748B')
    .attr('stroke-width', 1.5)

  node.append('text')
    .text((d: any) => d.label)
    .attr('text-anchor', 'middle')
    .attr('dy', 5)
    .attr('fill', '#fff')
    .attr('font-size', '12px')
    .attr('font-family', 'var(--sc-font-sans)')
    .attr('font-weight', 600)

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
.pipeline-graph {
  width: 100%;
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-lg);
  background: var(--sc-bg-hover);
  overflow: hidden;
}
</style>
