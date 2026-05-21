<template>
  <div ref="chartRef" class="trend-chart" style="height: 350px" />
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { TooltipComponent, LegendComponent, GridComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { TrendDataPoint } from '@/types'

echarts.use([LineChart, TooltipComponent, LegendComponent, GridComponent, CanvasRenderer])

const props = defineProps<{
  data: TrendDataPoint[]
}>()

const chartRef = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null

function renderChart() {
  if (!chartRef.value) return
  if (!chart) {
    chart = echarts.init(chartRef.value, undefined, { backgroundColor: 'transparent' } as any)
  }

  const chapters = props.data.map(d => `第${d.chapter_number}章`)

  chart.setOption({
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#1A1F2E',
      borderColor: '#2D3548',
      textStyle: { color: '#E2E8F0' },
    },
    legend: {
      data: ['追读力', '字数', '活跃伏笔'],
      top: 0,
      textStyle: { color: '#94A3B8' },
    },
    grid: {
      left: '3%', right: '4%', bottom: '3%', top: 40, containLabel: true,
    },
    xAxis: {
      type: 'category',
      data: chapters,
      axisLine: { lineStyle: { color: '#2D3548' } },
      axisLabel: { color: '#94A3B8', fontSize: 11 },
    },
    yAxis: [
      {
        type: 'value',
        name: '追读力',
        axisLabel: { color: '#94A3B8' },
        splitLine: { lineStyle: { color: '#2D3548', type: 'dashed' } },
      },
      {
        type: 'value',
        name: '字数',
        axisLabel: { color: '#94A3B8' },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '追读力',
        type: 'line',
        data: props.data.map(d => d.reading_power),
        smooth: true,
        lineStyle: { color: '#6366F1', width: 2 },
        itemStyle: { color: '#818CF8' },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: 'rgba(99,102,241,0.3)' },
            { offset: 1, color: 'rgba(99,102,241,0.02)' },
          ]),
        },
      },
      {
        name: '字数',
        type: 'line',
        yAxisIndex: 1,
        data: props.data.map(d => d.word_count),
        smooth: true,
        lineStyle: { color: '#22C55E', width: 2 },
        itemStyle: { color: '#22C55E' },
      },
      {
        name: '活跃伏笔',
        type: 'line',
        data: props.data.map(d => d.foreshadowings_active),
        smooth: true,
        lineStyle: { color: '#F59E0B', width: 1.5, type: 'dashed' },
        itemStyle: { color: '#F59E0B' },
      },
    ],
  })
}

onMounted(() => renderChart())
watch(() => props.data, renderChart, { deep: true })
onUnmounted(() => chart?.dispose())
</script>
