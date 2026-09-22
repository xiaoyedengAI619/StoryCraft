// @vitest-environment jsdom
/**
 * 用 jsdom 而不是 happy-dom：happy-dom 的 HTML 序列化器会把标签丢掉
 * （实测 `<h1>标题</h1>` 消毒后只剩 `标题`），无法验证"正常渲染保留"这一类断言。
 * jsdom 也是 DOMPurify 的标准测试环境。
 */
import { describe, it, expect } from 'vitest'
import { marked } from 'marked'
import { sanitizeHtml, escapeHtml } from './sanitizeHtml'

/** 模拟真实渲染出口：marked 输出 → 消毒 */
function render(markdown: string) {
  return sanitizeHtml(marked.parse(markdown) as string)
}

describe('sanitizeHtml · 攻击面', () => {
  it('移除事件属性（onerror/onclick）', () => {
    const out = render('<img src="x" onerror="alert(1)">')
    expect(out).not.toContain('onerror')
    expect(out).not.toContain('alert(1)')
  })

  it('移除 script 标签与内容', () => {
    const out = render('<script>alert(1)</script>正文')
    expect(out).not.toContain('<script')
    expect(out).not.toContain('alert(1)')
    expect(out).toContain('正文')
  })

  it('拦截 javascript: 链接', () => {
    const out = render('[点我](javascript:alert(1))')
    expect(out).not.toContain('javascript:')
  })

  it('移除 iframe / style / form 等无关标签', () => {
    const out = sanitizeHtml(
      '<iframe src="https://evil"></iframe><style>body{display:none}</style><form action="/x"></form>'
    )
    expect(out).not.toContain('<iframe')
    expect(out).not.toContain('<style')
    expect(out).not.toContain('<form')
  })

  it('移除 data-* 属性（可被脚本读取）', () => {
    const out = sanitizeHtml('<p data-evil="1">文字</p>')
    expect(out).not.toContain('data-evil')
    expect(out).toContain('文字')
  })
})

describe('sanitizeHtml · 正常渲染必须保留', () => {
  it('保留 highlight.js 的高亮结构（class 与 pre/code）', () => {
    const html = '<pre><code class="hljs language-js"><span class="hljs-keyword">const</span> a = 1</code></pre>'
    const out = sanitizeHtml(html)
    expect(out).toContain('hljs')
    expect(out).toContain('hljs-keyword')
    expect(out).toContain('language-js')
  })

  it('保留标题、列表、表格、链接与引用语义', () => {
    const md = [
      '# 标题',
      '',
      '- 项一',
      '- 项二',
      '',
      '| A | B |',
      '| --- | --- |',
      '| 1 | 2 |',
      '',
      '> 引用',
      '',
      '[官网](https://example.com)',
    ].join('\n')
    const out = render(md)
    expect(out).toContain('<h1')
    expect(out).toContain('<li>')
    expect(out).toContain('<table')
    expect(out).toContain('<blockquote')
    expect(out).toContain('href="https://example.com"')
  })

  it('中文正文与换行保持可读', () => {
    const out = render('第一段。\n\n第二段。')
    expect(out).toContain('第一段。')
    expect(out).toContain('第二段。')
  })

  it('escapeHtml 让代码块里的尖括号不成为标签', () => {
    expect(escapeHtml('<img src=x onerror=1>')).toBe('&lt;img src=x onerror=1&gt;')
  })
})
