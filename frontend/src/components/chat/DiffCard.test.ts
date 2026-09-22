import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import DiffCard from './DiffCard.vue'
import type { DiffReport } from './DiffCard.vue'

function report(overrides: Partial<DiffReport> = {}): DiffReport {
  return {
    before_chars: 40,
    after_chars: 52,
    added_chars: 20,
    removed_chars: 8,
    added_lines: 2,
    removed_lines: 1,
    lines: [
      { op: ' ', text: '# 第 1 章' },
      { op: '-', text: '行刑室的水泥墙上有一道裂缝，一路蜿蜒到墨笑脚边。' },
      { op: '+', text: '行刑室的水泥墙面上有一道裂缝，一直延伸到墨笑脚边。' },
      { op: '+', text: '裂缝里积着陈年的水渍。' },
    ],
    pairs: [{
      old: '一路蜿蜒到墨笑脚边。',
      new: '一直延伸到墨笑脚边。',
      segments: [
        { op: '=', text: '到墨笑脚边。' },
        { op: '-', text: '一路蜿蜒' },
        { op: '+', text: '一直延伸' },
      ],
    }],
    truncated: false,
    ...overrides,
  }
}

function manyLines(count: number): DiffReport {
  return report({
    lines: Array.from({ length: count }, (_, i) => ({ op: '+', text: `新增第 ${i} 行` })),
  })
}

describe('DiffCard · 渲染', () => {
  it('展示增删字数与前后字数', () => {
    const wrapper = mount(DiffCard, { props: { diff: report() } })
    const text = wrapper.text()
    expect(text).toContain('+20 字')
    expect(text).toContain('-8 字')
    expect(text).toContain('40 → 52 字')
  })

  it('按 op 给行着色：新增绿、删除红、上下文中性', () => {
    const wrapper = mount(DiffCard, { props: { diff: report() } })
    const adds = wrapper.findAll('.diff-line-add')
    const dels = wrapper.findAll('.diff-line-del')
    const ctx = wrapper.findAll('.diff-line-ctx')

    expect(adds).toHaveLength(2)
    expect(dels).toHaveLength(1)
    expect(ctx).toHaveLength(1)
    expect(adds[0].text()).toContain('一直延伸到墨笑脚边')
    expect(dels[0].text()).toContain('一路蜿蜒到墨笑脚边')
    // 行首标记让"哪行是增/删"一眼可辨
    expect(adds[0].find('.diff-sign').text()).toBe('+')
    expect(dels[0].find('.diff-sign').text()).toBe('-')
  })

  it('行内对照把段内改动标出来（改前红、改后绿）', () => {
    const wrapper = mount(DiffCard, { props: { diff: report() } })
    expect(wrapper.findAll('.diff-pair')).toHaveLength(1)
    expect(wrapper.findAll('.seg-del').map(n => n.text())).toContain('一路蜿蜒')
    expect(wrapper.findAll('.seg-add').map(n => n.text())).toContain('一直延伸')
    // 相同片段也要显示，用户才知道哪部分没动
    expect(wrapper.findAll('.seg-same').map(n => n.text())).toContain('到墨笑脚边。')
  })

  it('改动小时默认展开，改动大时默认收起', () => {
    // v-show 的行为直接看内联 style：happy-dom 下 isVisible() 不可靠
    const small = mount(DiffCard, { props: { diff: report() } })
    expect(small.find('.diff-body').attributes('style') || '').not.toContain('display: none')

    const big = mount(DiffCard, { props: { diff: manyLines(60) } })
    expect(big.find('.diff-body').attributes('style') || '').toContain('display: none')
    expect(big.text()).toContain('+20 字')  // 收起时摘要仍然可见
    expect(big.findAll('.diff-line-add')).toHaveLength(60)  // 数据仍在 DOM 里，点开即可见
  })

  it('截断时明确提示，不假装完整', () => {
    const wrapper = mount(DiffCard, { props: { diff: report({ truncated: true }) } })
    expect(wrapper.text()).toContain('对比过长已截断')
  })

  it('空对比给明确文案', () => {
    const wrapper = mount(DiffCard, { props: { diff: report({ lines: [] }) } })
    expect(wrapper.text()).toContain('没有可展示的差异')
  })

  it('标题可定制（用于标注"第 N 章"）', () => {
    const wrapper = mount(DiffCard, { props: { diff: report(), title: '第 3 章 · 修改前后对比' } })
    expect(wrapper.text()).toContain('第 3 章 · 修改前后对比')
  })
})
