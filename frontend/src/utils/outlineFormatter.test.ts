import { describe, expect, it } from 'vitest'
import { chapterOutlineToMarkdown } from './outlineFormatter'

describe('章纲约束展示', () => {
  it('转为 Markdown 后保留伏笔和全部时间约束', () => {
    const text = chapterOutlineToMarkdown({
      goal: '守住城门', conflict: '援军未到', key_scenes: ['撤走平民', '守城'],
      foreshadowing_resolve: '铜钥匙秘密', time_anchor: '第三日黎明',
      time_span: '两小时', gap_with_prev: '半小时', countdown_status: '剩余一天',
      antagonist_level: '强',
    })
    for (const value of ['铜钥匙秘密', '第三日黎明', '两小时', '半小时', '剩余一天', '**反派层级**：强']) {
      expect(text).toContain(value)
    }
  })
})
