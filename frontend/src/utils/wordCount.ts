/**
 * 字数的唯一口径（前端）。
 *
 * 为什么需要它：同一章曾同时显示两个数——
 *   · 章节列表 / 后端 `word_count`：正文字符数（去掉 `# 标题` 行）→ 第 1 章 5,562
 *   · 编辑器底栏：只数汉字 + 英文单词 → 同一章 4,450
 * 用户在同一屏看到两个"字数"无法判断哪个是真的。这里统一成**与后端一致的字符数口径**：
 * 去掉开头的 markdown 标题行与紧随的空行，其余字符（含标点与段内换行）都算。
 */
export function countWords(text: string): number {
  if (!text) return 0
  // 只去掉首个标题行（`# xxx` 及其后的一个空行），不碰正文里的任何内容
  const body = text.replace(/^#\s[^\n]*\n(\n)?/, '')
  return body.length
}
