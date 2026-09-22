/**
 * HTML 消毒（所有 v-html 出口统一走这里）。
 *
 * 为什么必须有：`marked` 自 v5 起就不再消毒，项目里两个渲染出口
 * （MarkdownRenderer / MarkdownEditor）直接把结果交给 `v-html`。
 * 而正文来源包括模型输出、导入的 .md、以及外部资料——都属于不可信输入，
 * 一个 `<img onerror=...>` 或 `[x](javascript:...)` 就能在页面里执行脚本。
 *
 * 策略是**默认允许列表 + 显式禁用**（不用黑名单打补丁）：
 * - 危险 URL 协议由 DOMPurify 默认拦截（javascript: 等）；
 * - `style/iframe/object/embed/form/...` 以及 svg/math 两类可携带脚本的命名空间显式禁用；
 * - 保留 highlight.js 需要的 class 与表格/链接的常规属性。
 *
 * 注：没有使用 `USE_PROFILES: { html: true }`——当前配置不需要它（显式禁用清单已覆盖），
 * 少一个会替换允许列表的开关，行为更好预测。
 */
import DOMPurify from 'dompurify'

const FORBID_TAGS = [
  'style', 'iframe', 'object', 'embed', 'form', 'input', 'button', 'textarea',
  'select', 'option', 'link', 'meta', 'base', 'template',
  // 小说正文用不到 SVG/MathML，它们能携带脚本（foreignObject/onload 等），整类禁掉
  'svg', 'math',
]
const FORBID_ATTR = ['style', 'formaction', 'xlink:href', 'srcset']

export function sanitizeHtml(html: string): string {
  if (!html) return ''
  // 走"默认允许列表 + 显式禁用"（见文件头说明）
  return DOMPurify.sanitize(html, {
    FORBID_TAGS,
    FORBID_ATTR,
    ALLOW_DATA_ATTR: false,
    ADD_ATTR: ['target', 'rel'],
  })
}

/** 代码块的兜底转义：hljs 不可用时，正文里的 `<` 不能当 HTML 解析。 */
export function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}
