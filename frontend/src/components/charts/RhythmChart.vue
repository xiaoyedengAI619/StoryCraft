<template>
  <div ref="chartRef" class="rhythm-chart" style="height: 350px" />
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { TooltipComponent, LegendComponent, GridComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { ChapterBudget } from '@/types'

echarts.use([BarChart, TooltipComponent, LegendComponent, GridComponent, CanvasRenderer])

const props = defineProps<{
  data: ChapterBudget[]
}>()

const chartRef = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null

const rhythmColors: Record<string, string> = {
  setup: '#3B82F6',
  build: '#22C55E',
  climax: '#EF4444',
  resolution: '#6366F1',
}

function renderChart() {
  if (!chartRef.value || !props.data.length) return
  if (!chart) {
    chart = echarts.init(chartRef.value, undefined, { backgroundColor: 'transparent' } as any)
  }

  const xData = props.data.map(d => `第${d.chapter_number}章`)
  const barData = props.data.map(d => ({
    value: d.target_words,
    itemStyle: { color: rhythmColors[d.rhythm_label] || '#6366F1' },
  }))

  chart.setOption({
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: '#1A1F2E',
      borderColor: '#2D3548',
      textStyle: { color: '#E2E8F0' },
      formatter: (params: any) => {
        const d = props.data[params[0].dataIndex]
        return `<strong>${params[0].name}</strong><br/>
          目标字数: ${d.target_words.toLocaleString()}<br/>
          节奏: ${d.rhythm_label}<br/>
          关键场景: ${d.key_scenes.join(', ')}`
      },
    },
    legend: {
      data: ['Setup', 'Build', 'Climax', 'Resolution'],
      top: 0,
      textStyle: { color: '#94A3B8' },
    },
    grid: { left: '3%', right: '4%', bottom: '3%', top: 40, containLabel: true },
    xAxis: {
      type: 'category',
      data: xData,
      axisLabel: { color: '#94A3B8', fontSize: 11 },
      axisLine: { lineStyle: { color: '#2D3548' } },
    },
    yAxis: {
      type: 'value',
      name: '目标字数',
      axisLabel: { color: '#94A3B8', formatter: (v: number) => `${(v / 1000).toFixed(0)}k` },
      splitLine: { lineStyle: { color: '#2D3548', type: 'dashed' } },
    },
    series: [
      { name: 'Setup', type: 'bar', data: [], itemStyle: { color: rhythmColors.setup }, barGap: 0 },
      { name: 'Build', type: 'bar', data: [], itemStyle: { color: rhythmColors.build } },
      { name: 'Climax', type: 'bar', data: [], itemStyle: { color: rhythmColors.climax } },
      { name: 'Resolution', type: 'bar', data: [], itemStyle: { color: rhythmColors.resolution } },
    ],
  })

  // Use a single series with per-item coloring for simplicity
  chart.setOption({
    series: [{
      type: 'bar',
      data: barData,
      barWidth: '60%',
      itemStyle: { borderRadius: [4, 4, 0, 0] },
    }],
  })
}

onMounted(() => renderChart())
watch(() => props.data, renderChart, { deep: true })
onUnmounted(() => chart?.dispose())
</script>
