<template>
  <div ref="chartRef" class="strand-chart" style="height: 320px" />
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { TooltipComponent, GridComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { StrandStats } from '@/types'

echarts.use([BarChart, TooltipComponent, GridComponent, CanvasRenderer])

const props = defineProps<{
  data: StrandStats[]
}>()

const chartRef = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null

function renderChart() {
  if (!chartRef.value || !props.data.length) return
  if (!chart) {
    chart = echarts.init(chartRef.value, undefined, { backgroundColor: 'transparent' } as any)
  }

  const names = props.data.map(s => s.name)
  const completed = props.data.map(s => s.completed_chapters)
  const remaining = props.data.map(s => s.total_chapters - s.completed_chapters)

  chart.setOption({
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: '#1A1F2E',
      borderColor: '#2D3548',
      textStyle: { color: '#E2E8F0' },
    },
    grid: { left: '3%', right: '4%', bottom: '3%', top: 10, containLabel: true },
    xAxis: {
      type: 'value',
      axisLabel: { color: '#94A3B8' },
      splitLine: { lineStyle: { color: '#2D3548', type: 'dashed' } },
    },
    yAxis: {
      type: 'category',
      data: names,
      axisLabel: { color: '#E2E8F0', fontSize: 12 },
      axisLine: { lineStyle: { color: '#2D3548' } },
    },
    series: [
      {
        name: '已完成',
        type: 'bar',
        stack: 'total',
        data: completed,
        itemStyle: { color: '#6366F1', borderRadius: [0, 0, 0, 0] },
        barWidth: '50%',
      },
      {
        name: '未完成',
        type: 'bar',
        stack: 'total',
        data: remaining,
        itemStyle: { color: 'rgba(99,102,241,0.15)', borderRadius: [0, 4, 4, 0] },
      },
    ],
  })
}

onMounted(() => renderChart())
watch(() => props.data, renderChart, { deep: true })
onUnmounted(() => chart?.dispose())
</script>
