<template>
  <div class="sse-stream-renderer" v-if="text || isStreaming">
    <div class="stream-content" ref="contentRef">
      <pre class="stream-text">{{ text }}</pre>
      <span v-if="isStreaming" class="typing-cursor">|</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, nextTick } from 'vue'

const props = defineProps<{
  text: string
  isStreaming: boolean
}>()

const contentRef = ref<HTMLElement | null>(null)

watch(() => props.text, async () => {
  await nextTick()
  if (contentRef.value) {
    contentRef.value.scrollTop = contentRef.value.scrollHeight
  }
})
</script>

<style scoped>
.sse-stream-renderer {
  position: relative;
}

.stream-content {
  max-height: 300px;
  overflow-y: auto;
  background: var(--sc-bg-elevated);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-md);
  padding: var(--sc-space-md);
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-caption);
  line-height: 1.7;
  color: var(--sc-text-secondary);
}

.stream-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--sc-font-mono);
}

.typing-cursor {
  display: inline-block;
  color: var(--sc-primary);
  animation: blink 0.8s infinite;
  font-weight: bold;
}

@keyframes blink {
  0%, 50% { opacity: 1; }
  51%, 100% { opacity: 0; }
}
</style>
