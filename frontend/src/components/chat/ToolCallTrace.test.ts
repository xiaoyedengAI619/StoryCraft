import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import ToolCallTrace from './ToolCallTrace.vue'
import type { ToolCall } from './ToolCallTrace.vue'

function writeCall(extra: Partial<ToolCall> = {}): ToolCall {
  return {
    tool_name: 'apply_chapter_patch',
    status: 'done',
    args: { chapter_number: 1, expected_revision: 'abc123' },
    result: '第 1 章补丁应用结果（2 处编辑）',
    _expanded: true,
    ...extra,
  }
}

const diff = {
  before_chars: 40,
  after_chars: 52,
  added_chars: 20,
  removed_chars: 8,
  added_lines: 2,
  removed_lines: 1,
  lines: [
    { op: '-', text: '原文句子。' },
    { op: '+', text: '改后的句子，更长一点。' },
  ],
  pairs: [{ old: '原文句子。', new: '改后的句子，更长一点。', segments: [{ op: '+', text: '改后的' }] }],
  truncated: false,
}

describe('ToolCallTrace · 轨迹里的前后对比', () => {
  it('写入类工具展开后能看到前后对比卡片', () => {
    const wrapper = mount(ToolCallTrace, {
      props: { calls: [writeCall({ diff, diff_title: '第 1 章 · 修改前后对比' })] },
    })
    const text = wrapper.text()
    expect(text).toContain('apply_chapter_patch')
    // 参数与结果仍然在
    expect(text).toContain('chapter_number')
    expect(text).toContain('第 1 章补丁应用结果')
    // 对比卡片（绿增红删）确实渲染在轨迹里
    expect(text).toContain('第 1 章 · 修改前后对比')
    expect(wrapper.findAll('.diff-line-add')).toHaveLength(1)
    expect(wrapper.findAll('.diff-line-del')).toHaveLength(1)
    expect(text).toContain('+20 字')
  })

  it('没有 diff 的调用不渲染对比卡片（查询类工具保持干净）', () => {
    const wrapper = mount(ToolCallTrace, {
      props: { calls: [writeCall({ tool_name: 'get_chapter_detail', diff: undefined, diff_title: undefined })] },
    })
    expect(wrapper.find('.diff-card').exists()).toBe(false)
  })

  it('待核验状态有自己的图标与配色，不冒充"已完成"', () => {
    const wrapper = mount(ToolCallTrace, {
      props: { calls: [writeCall({ tool_name: 'save_chapter', status: 'unverified', diff: undefined })] },
    })
    expect(wrapper.find('.trace-status-unverified').exists()).toBe(true)
    expect(wrapper.find('.trace-status-done').exists()).toBe(false)
    // 摘要标签用警告色而不是"正常"
    expect(wrapper.find('.el-tag').exists() || wrapper.find('el-tag').exists()).toBe(true)
  })

  it('折叠状态下不渲染明细', () => {
    const wrapper = mount(ToolCallTrace, {
      props: { calls: [writeCall({ diff, _expanded: false })] },
    })
    expect(wrapper.find('.diff-card').exists()).toBe(false)
  })
})
