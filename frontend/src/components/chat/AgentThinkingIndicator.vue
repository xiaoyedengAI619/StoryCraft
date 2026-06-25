<template>
  <div class="agent-thinking">
    <div class="thinking-dots" :class="state">
      <span class="dot"></span>
      <span class="dot"></span>
      <span class="dot"></span>
    </div>
    <div class="thinking-info">
      <span class="thinking-label">{{ stateLabel }}</span>
      <span v-if="toolName" class="thinking-tool">
        <el-icon class="tool-icon"><Tools /></el-icon>
        {{ toolName }}
      </span>
      <span v-if="elapsed" class="thinking-elapsed">{{ formatElapsed }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Tools } from '@element-plus/icons-vue'

const props = withDefaults(defineProps<{
  state?: 'thinking' | 'searching' | 'generating'
  toolName?: string
  elapsed?: number  // ms
}>(), {
  state: 'thinking',
})

const stateLabel = computed(() => {
  switch (props.state) {
    case 'thinking': return '正在思考...'
    case 'searching': return '正在检索...'
    case 'generating': return '正在生成...'
    default: return '处理中...'
  }
})

const formatElapsed = computed(() => {
  if (!props.elapsed || props.elapsed < 0) return ''
  const s = (props.elapsed / 1000).toFixed(1)
  return `${s}s`
})
</script>

<style scoped>
.agent-thinking {
  display: flex;
  align-items: center;
  gap: var(--sc-space-sm);
  padding: var(--sc-space-sm) var(--sc-space-md);
  background: var(--sc-bg-card);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-md);
  width: fit-content;
  animation: fadeIn 0.2s ease-out;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(4px); }
  to { opacity: 1; transform: translateY(0); }
}

/* ---- 跳动点 ---- */
.thinking-dots {
  display: flex;
  gap: 4px;
  align-items: center;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--sc-primary);
  animation: dotPulse 1.4s infinite ease-in-out;
}

.dot:nth-child(2) { animation-delay: 0.2s; }
.dot:nth-child(3) { animation-delay: 0.4s; }

@keyframes dotPulse {
  0%, 60%, 100% {
    transform: scale(0.6);
    opacity: 0.4;
  }
  30% {
    transform: scale(1.2);
    opacity: 1;
  }
}

/* 检索状态 — 扫描动画 */
.thinking-dots.searching .dot {
  background: var(--sc-info);
  animation: scanPulse 1.2s infinite;
}

.thinking-dots.searching .dot:nth-child(2) { animation-delay: 0.15s; }
.thinking-dots.searching .dot:nth-child(3) { animation-delay: 0.30s; }

@keyframes scanPulse {
  0%, 100% { transform: scale(0.5); opacity: 0.3; }
  50% { transform: scale(1.3); opacity: 1; }
}

/* 生成状态 — 绿色呼吸 */
.thinking-dots.generating .dot {
  background: var(--sc-success);
  animation: genPulse 1.6s infinite;
}

.thinking-dots.generating .dot:nth-child(2) { animation-delay: 0.25s; }
.thinking-dots.generating .dot:nth-child(3) { animation-delay: 0.50s; }

@keyframes genPulse {
  0%, 70%, 100% { transform: scale(0.7); opacity: 0.5; }
  35% { transform: scale(1); opacity: 1; }
}

/* ---- 信息文本 ---- */
.thinking-info {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
  flex-wrap: wrap;
}

.thinking-label {
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-secondary);
}

.thinking-tool {
  font-size: var(--sc-font-size-small);
  color: var(--sc-primary-light);
  display: flex;
  align-items: center;
  gap: 2px;
  background: var(--sc-primary-bg);
  padding: 1px 8px;
  border-radius: 10px;
}

.tool-icon {
  font-size: 13px;
}

.thinking-elapsed {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-disabled);
  margin-left: var(--sc-space-xs);
}
</style>
