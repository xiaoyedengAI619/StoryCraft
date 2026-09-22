<template>
  <div class="markdown-editor">
    <el-tabs v-model="activeTab" class="editor-tabs">
      <el-tab-pane label="编辑" name="edit">
        <textarea
          class="editor-textarea"
          :value="modelValue"
          @input="handleInput"
          :placeholder="'在此输入内容，或点击「生成」让 AI 帮你写作...'"
          spellcheck="false"
        ></textarea>
      </el-tab-pane>
      <el-tab-pane label="预览" name="preview">
        <div
          class="preview-content markdown-body"
          v-html="renderedHtml"
          v-if="modelValue"
        ></div>
        <div v-else class="preview-empty">
          <el-icon :size="24" color="var(--sc-text-disabled)">
            <View />
          </el-icon>
          <p>暂无内容可预览</p>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { marked } from 'marked'
import { sanitizeHtml } from '@/utils/sanitizeHtml'

const props = defineProps<{
  modelValue: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const activeTab = ref('edit')

const renderedHtml = computed(() => {
  if (!props.modelValue) return ''
  // 预览出口同样要消毒：编辑的是导入/模型产出的正文，属于不可信输入
  return sanitizeHtml(marked(props.modelValue) as string)
})

function handleInput(e: Event) {
  const target = e.target as HTMLTextAreaElement
  emit('update:modelValue', target.value)
}
</script>

<style scoped>
.markdown-editor {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.editor-tabs {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.editor-tabs :deep(.el-tabs__content) {
  flex: 1;
  overflow: hidden;
}

.editor-tabs :deep(.el-tab-pane) {
  height: 100%;
  overflow: hidden;
}

.editor-textarea {
  width: 100%;
  height: 100%;
  border: none;
  outline: none;
  resize: none;
  padding: var(--sc-space-lg);
  font-family: var(--sc-font-mono);
  font-size: 15px;
  line-height: 1.8;
  color: var(--sc-text-primary);
  background: var(--sc-bg-base);
  box-sizing: border-box;
  max-width: var(--sc-editor-max-width);
  margin: 0 auto;
  display: block;
}

.editor-textarea::placeholder {
  color: var(--sc-text-placeholder);
}

.editor-textarea:focus {
  background: var(--sc-bg-editor);
}

.editor-tabs :deep(.el-tabs__header) {
  margin: 0;
  padding: 0 var(--sc-space-lg);
  background: var(--sc-bg-elevated);
  border-bottom: 1px solid var(--sc-border-light);
}

.editor-tabs :deep(.el-tabs__nav-wrap::after) {
  display: none;
}

.editor-tabs :deep(.el-tabs__item) {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
  height: 36px;
  line-height: 36px;
}

.editor-tabs :deep(.el-tabs__item.is-active) {
  color: var(--sc-primary);
}

.preview-content {
  height: 100%;
  overflow-y: auto;
  padding: var(--sc-space-lg);
  max-width: var(--sc-editor-max-width);
  margin: 0 auto;
  line-height: var(--sc-editor-line-height);
  color: var(--sc-text-primary);
}

.preview-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: var(--sc-text-disabled);
  gap: var(--sc-space-sm);
}

.preview-empty p {
  margin: 0;
  font-size: var(--sc-font-size-caption);
}

/* 预览 Markdown 样式 */
.preview-content :deep(h1),
.preview-content :deep(h2),
.preview-content :deep(h3) {
  color: var(--sc-text-primary);
  margin: 1.2em 0 0.6em;
}

.preview-content :deep(h1) { font-size: 1.5em; }
.preview-content :deep(h2) { font-size: 1.25em; }
.preview-content :deep(h3) { font-size: 1.1em; }

.preview-content :deep(p) {
  margin: 0.8em 0;
}

.preview-content :deep(blockquote) {
  border-left: 3px solid var(--sc-primary);
  padding-left: var(--sc-space-md);
  color: var(--sc-text-secondary);
  margin: var(--sc-space-md) 0;
}

.preview-content :deep(code) {
  background: var(--sc-bg-elevated);
  padding: 2px 6px;
  border-radius: 4px;
  font-family: var(--sc-font-mono);
  font-size: 0.9em;
}

.preview-content :deep(pre) {
  background: var(--sc-bg-elevated);
  padding: var(--sc-space-md);
  border-radius: var(--sc-radius-md);
  overflow-x: auto;
}

.preview-content :deep(pre code) {
  background: none;
  padding: 0;
}
</style>
