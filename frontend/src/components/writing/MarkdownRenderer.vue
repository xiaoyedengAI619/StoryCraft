<template>
  <div class="markdown-renderer" v-html="renderedHtml"></div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { marked } from 'marked'
import hljs from 'highlight.js'
import 'highlight.js/styles/github-dark.css'
import { sanitizeHtml, escapeHtml } from '@/utils/sanitizeHtml'

const props = withDefaults(defineProps<{
  content: string
  enableHighlight?: boolean
}>(), {
  enableHighlight: true,
})

const renderedHtml = computed(() => {
  if (!props.content) return '<p class="md-empty">暂无内容</p>'

  const renderer = new marked.Renderer()
  renderer.code = function (code: string, infostring: string | undefined, _escaped: boolean): string {
    if (props.enableHighlight && infostring && hljs.getLanguage(infostring)) {
      try {
        const highlighted = hljs.highlight(code, { language: infostring }).value
        return `<pre><code class="hljs language-${escapeHtml(infostring)}">${highlighted}</code></pre>`
      } catch {}
    }
    if (props.enableHighlight) {
      const highlighted = hljs.highlightAuto(code).value
      return `<pre><code class="hljs">${highlighted}</code></pre>`
    }
    // 代码原文必须转义：以前直接拼进 HTML，正文里的 `<` 会被当成标签解析
    return `<pre><code>${escapeHtml(code)}</code></pre>`
  }

  // 统一消毒：模型输出 / 导入正文都是不可信输入，不能直接进 v-html
  return sanitizeHtml(marked.parse(props.content, { breaks: true, renderer }) as string)
})
</script>

<style scoped>
.markdown-renderer {
  font-size: var(--sc-font-size-body);
  line-height: 1.8;
  color: var(--sc-text-primary);
  word-break: break-word;
}

/* 空内容 */
.markdown-renderer :deep(.md-empty) {
  color: var(--sc-text-disabled);
  text-align: center;
  padding: var(--sc-space-xl);
}

/* 标题 */
.markdown-renderer :deep(h1) {
  font-size: 26px;
  font-weight: 700;
  color: var(--sc-primary-light);
  margin: var(--sc-space-lg) 0 var(--sc-space-md);
  padding-bottom: var(--sc-space-sm);
  border-bottom: 2px solid var(--sc-primary);
  line-height: 1.3;
}

.markdown-renderer :deep(h2) {
  font-size: 22px;
  font-weight: 700;
  color: var(--sc-text-primary);
  margin: var(--sc-space-lg) 0 var(--sc-space-sm);
  padding-left: var(--sc-space-sm);
  border-left: 3px solid var(--sc-primary);
  line-height: 1.35;
}

.markdown-renderer :deep(h3) {
  font-size: 18px;
  font-weight: 600;
  color: var(--sc-text-primary);
  margin: var(--sc-space-md) 0 var(--sc-space-xs);
  line-height: 1.4;
}

.markdown-renderer :deep(h4),
.markdown-renderer :deep(h5),
.markdown-renderer :deep(h6) {
  font-size: 16px;
  font-weight: 600;
  color: var(--sc-text-secondary);
  margin: var(--sc-space-sm) 0 var(--sc-space-xs);
}

/* 段落 */
.markdown-renderer :deep(p) {
  margin: 0 0 var(--sc-space-sm);
}

/* 行内代码 */
.markdown-renderer :deep(code:not(pre code)) {
  font-family: var(--sc-font-mono);
  font-size: 0.9em;
  background: var(--sc-bg-hover);
  color: var(--sc-primary-light);
  padding: 2px 6px;
  border-radius: 4px;
}

/* 代码块 */
.markdown-renderer :deep(pre) {
  background: #0D1117;
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-md);
  padding: var(--sc-space-md);
  overflow-x: auto;
  margin: var(--sc-space-sm) 0 var(--sc-space-md);
}

.markdown-renderer :deep(pre code) {
  font-family: var(--sc-font-mono);
  font-size: var(--sc-font-size-small);
  line-height: 1.6;
  background: none;
  padding: 0;
  color: #E6EDF3;
}

/* 引用块 */
.markdown-renderer :deep(blockquote) {
  border-left: 3px solid var(--sc-primary);
  margin: var(--sc-space-sm) 0;
  padding: var(--sc-space-xs) var(--sc-space-md);
  background: var(--sc-bg-hover);
  border-radius: 0 var(--sc-radius-sm) var(--sc-radius-sm) 0;
  color: var(--sc-text-secondary);
}

.markdown-renderer :deep(blockquote p:last-child) {
  margin-bottom: 0;
}

/* 列表 */
.markdown-renderer :deep(ul),
.markdown-renderer :deep(ol) {
  padding-left: var(--sc-space-lg);
  margin: var(--sc-space-xs) 0 var(--sc-space-sm);
}

.markdown-renderer :deep(li) {
  margin-bottom: var(--sc-space-xs);
}

/* 表格 */
.markdown-renderer :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: var(--sc-space-sm) 0 var(--sc-space-md);
}

.markdown-renderer :deep(th),
.markdown-renderer :deep(td) {
  border: 1px solid var(--sc-border);
  padding: var(--sc-space-xs) var(--sc-space-sm);
  text-align: left;
  font-size: var(--sc-font-size-caption);
}

.markdown-renderer :deep(th) {
  background: var(--sc-bg-hover);
  font-weight: 600;
  color: var(--sc-text-primary);
}

.markdown-renderer :deep(td) {
  color: var(--sc-text-secondary);
}

.markdown-renderer :deep(tr:nth-child(even) td) {
  background: rgba(255, 255, 255, 0.02);
}

/* 链接 */
.markdown-renderer :deep(a) {
  color: var(--sc-primary-light);
  text-decoration: none;
}

.markdown-renderer :deep(a:hover) {
  text-decoration: underline;
}

/* 图片 */
.markdown-renderer :deep(img) {
  max-width: 100%;
  border-radius: var(--sc-radius-md);
  margin: var(--sc-space-sm) 0;
}

/* 水平线 */
.markdown-renderer :deep(hr) {
  border: none;
  border-top: 1px solid var(--sc-border);
  margin: var(--sc-space-md) 0;
}

/* 强调 — 用背景高亮替代单纯加粗 */
.markdown-renderer :deep(strong) {
  color: var(--sc-primary-light);
  font-weight: 700;
  background: var(--sc-primary-bg);
  padding: 1px 4px;
  border-radius: 3px;
}

.markdown-renderer :deep(em) {
  color: var(--sc-text-secondary);
  font-style: italic;
}
</style>
