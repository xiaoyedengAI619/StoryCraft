<template>
  <div ref="chartRef" class="review-radar-chart" style="height: 350px" />
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch } from 'vue'
import * as echarts from 'echarts/core'
import { RadarChart } from 'echarts/charts'
import { TooltipComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { ReviewDimension } from '@/types'

echarts.use([RadarChart, TooltipComponent, LegendComponent, CanvasRenderer])

const props = defineProps<{
  dimensions: ReviewDimension[]
}>()

const chartRef = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null

function renderChart() {
  if (!chartRef.value) return
  if (!chart) {
    chart = echarts.init(chartRef.value, undefined, { backgroundColor: 'transparent' } as any)
  }

  const indicator = props.dimensions.map(d => ({
    name: d.label,
    max: d.max_score,
  }))

  const dataValue = props.dimensions.map(d => d.score)

  chart.setOption({
    tooltip: {
      trigger: 'item',
      backgroundColor: '#1A1F2E',
      borderColor: '#2D3548',
      textStyle: { color: '#E2E8F0' },
    },
    legend: {
      show: false,
    },
    radar: {
      center: ['50%', '50%'],
      radius: '70%',
      indicator,
      axisName: {
        color: '#94A3B8',
        fontSize: 12,
      },
      splitArea: {
        areaStyle: {
          color: ['rgba(99,102,241,0.05)', 'rgba(99,102,241,0.1)'],
        },
      },
      splitLine: {
        lineStyle: { color: '#2D3548' },
      },
      axisLine: {
        lineStyle: { color: '#2D3548' },
      },
    },
    series: [
      {
        type: 'radar',
        data: [
          {
            value: dataValue,
            name: '评分',
            areaStyle: {
              color: 'rgba(99, 102, 241, 0.25)',
            },
            lineStyle: {
              color: '#6366F1',
              width: 2,
            },
            itemStyle: {
              color: '#818CF8',
            },
          },
        ],
      },
    ],
  })
}

onMounted(() => renderChart())
watch(() => props.dimensions, renderChart, { deep: true })

onUnmounted(() => {
  chart?.dispose()
})
</script>

<style scoped>
.review-radar-chart {
  width: 100%;
  border-radius: var(--sc-radius-lg);
}
</style>
