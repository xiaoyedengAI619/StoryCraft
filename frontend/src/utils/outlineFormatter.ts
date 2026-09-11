/**
 * 将结构化大纲 JSON 转换为自然语言 Markdown
 * 支持总纲（OverallOutline）和章纲（ChapterOutline）两种格式
 */

interface OverallOutline {
  title?: string
  theme?: string
  core_conflict?: string
  ending_direction?: string
  story_arc?: {
    opening?: string
    development?: string
    twist?: string
    climax?: string
    resolution?: string
  }
  main_characters?: Array<{
    name?: string
    role?: string
    brief?: string
    personality?: string
    goal?: string
    arc?: string
  }>
  world_setting?: {
    power_system?: string
    factions?: string[]
    locations?: string[]
    hard_rules?: string[]
    era_background?: string
  }
}

interface ChapterOutline {
  goal?: string
  conflict?: string
  key_scenes?: string[]
  pov_character?: string
  locations?: string[]
  foreshadowing_plant?: string
  foreshadowing_resolve?: string
  word_budget?: number
  pacing_label?: string
  time_anchor?: string
  time_span?: string
  gap_with_prev?: string
  countdown_status?: string
  antagonist_level?: string
}

/** 防御性 stringify：防止 AI 返回对象数组时渲染为 [object Object] */
function safeStr(v: any): string {
  if (typeof v === 'string') return v
  if (v && typeof v === 'object') return v.name || v.title || JSON.stringify(v)
  return String(v ?? '')
}

const PACING_LABELS: Record<string, string> = {
  quest: 'Quest 导向（任务驱动）',
  fire: 'Fire 系（爆点密集）',
  constellation: 'Constellation 系（多线并行）',
}

function isOverallOutline(data: any): data is OverallOutline {
  return data && (data.title || data.theme || data.core_conflict)
}

function isChapterOutline(data: any): data is ChapterOutline {
  return data && (data.goal || data.conflict || data.key_scenes)
}

export function overallOutlineToMarkdown(data: OverallOutline): string {
  const lines: string[] = []

  if (data.title) {
    lines.push(`# 📖 ${data.title}`)
    lines.push('')
  }

  if (data.theme) {
    lines.push(`**核心主题**：${data.theme}`)
    lines.push('')
  }

  if (data.core_conflict) {
    lines.push(`**核心冲突**：${data.core_conflict}`)
    lines.push('')
  }

  if (data.ending_direction) {
    lines.push(`**结局方向**：${data.ending_direction}`)
    lines.push('')
  }

  // 故事弧线
  if (data.story_arc) {
    const arc = data.story_arc
    lines.push('## 故事弧线')
    lines.push('')
    if (arc.opening) lines.push(`- **开篇**：${arc.opening}`)
    if (arc.development) lines.push(`- **发展**：${arc.development}`)
    if (arc.twist) lines.push(`- **转折**：${arc.twist}`)
    if (arc.climax) lines.push(`- **高潮**：${arc.climax}`)
    if (arc.resolution) lines.push(`- **结局**：${arc.resolution}`)
    lines.push('')
  }

  // 主要人物
  if (data.main_characters?.length) {
    lines.push('## 主要人物')
    lines.push('')
    for (const char of data.main_characters) {
      lines.push(`### ${char.name || '未命名'}（${char.role || '未知角色'}）`)
      if (char.brief) lines.push(`${char.brief}`)
      lines.push('')
      const details: string[] = []
      if (char.personality) details.push(`**性格**：${char.personality}`)
      if (char.goal) details.push(`**目标**：${char.goal}`)
      if (char.arc) details.push(`**人物弧线**：${char.arc}`)
      if (details.length) {
        lines.push(details.join('  \n'))
        lines.push('')
      }
    }
  }

  // 世界观
  if (data.world_setting) {
    const ws = data.world_setting
    lines.push('## 世界观设定')
    lines.push('')

    if (ws.power_system) {
      lines.push(`**力量体系**：${ws.power_system}`)
      lines.push('')
    }

    if (ws.era_background) {
      lines.push(`**时代背景**：${ws.era_background}`)
      lines.push('')
    }

    if (ws.factions?.length) {
      lines.push('**势力分布**：')
      for (const f of ws.factions) {
        lines.push(`- ${safeStr(f)}`)
      }
      lines.push('')
    }

    if (ws.locations?.length) {
      lines.push('**主要地点**：')
      for (const l of ws.locations) {
        lines.push(`- ${safeStr(l)}`)
      }
      lines.push('')
    }

    if (ws.hard_rules?.length) {
      lines.push('**硬规则**：')
      for (const r of ws.hard_rules) {
        lines.push(`- ${safeStr(r)}`)
      }
      lines.push('')
    }
  }

  return lines.join('\n').trim()
}

export function chapterOutlineToMarkdown(data: ChapterOutline): string {
  const lines: string[] = []

  if (data.goal) {
    lines.push(`## 本章目标`)
    lines.push('')
    lines.push(data.goal)
    lines.push('')
  }

  if (data.conflict) {
    lines.push(`## 核心冲突`)
    lines.push('')
    lines.push(data.conflict)
    lines.push('')
  }

  if (data.key_scenes?.length) {
    lines.push(`## 关键场景`)
    lines.push('')
    for (let i = 0; i < data.key_scenes.length; i++) {
      lines.push(`${i + 1}. ${safeStr(data.key_scenes[i])}`)
    }
    lines.push('')
  }

  if (data.pov_character) {
    lines.push(`**主视角**：${data.pov_character}`)
    lines.push('')
  }

  if (data.locations?.length) {
    lines.push(`**场景地点**：${data.locations.map(safeStr).join('、')}`)
    lines.push('')
  }

  if (data.foreshadowing_plant) {
    lines.push(`**伏笔种植**：${data.foreshadowing_plant}`)
    lines.push('')
  }

  if (data.foreshadowing_resolve) {
    lines.push(`**伏笔回收**：${data.foreshadowing_resolve}`)
    lines.push('')
  }

  if (data.word_budget) {
    lines.push(`**字数预算**：${data.word_budget} 字`)
    lines.push('')
  }

  if (data.pacing_label) {
    const label = PACING_LABELS[data.pacing_label] || data.pacing_label
    lines.push(`**节奏类型**：${label}`)
    lines.push('')
  }

  // 时间与反派约束也会随 Markdown 自动保存，不能在展示时丢弃。
  const constraints: Array<[string, string | undefined]> = [
    ['时间锚点', data.time_anchor],
    ['章内时间跨度', data.time_span],
    ['与上章时间间隔', data.gap_with_prev],
    ['倒计时状态', data.countdown_status],
    ['反派层级', data.antagonist_level],
  ]
  for (const [label, value] of constraints) {
    if (value) lines.push(`**${label}**：${value}`, '')
  }

  return lines.join('\n').trim()
}

/**
 * 智能转换：自动检测大纲类型并转为 Markdown
 * 如果已经是纯文本（非 JSON 对象），直接返回原内容
 */
export function outlineToMarkdown(data: any): string {
  if (!data) return ''

  // 已经是字符串，直接返回
  if (typeof data === 'string') return data

  // 如果 .content 字段是字符串，尝试 JSON.parse
  // 后端 GET /detailed-outline 会把 sections 用 json.dumps 序列化到 content 字段
  if (data.content && typeof data.content === 'string') {
    try {
      const parsed = JSON.parse(data.content)
      // 解析成功 — 检查是否是 {raw_text: "..."} 兜底（用户输入的原始 Markdown）
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        if (parsed.raw_text) return parsed.raw_text
      }
      // 替换 content 为解析后的结构化数据，继续走下方格式化
      data = { ...data, content: parsed }
    } catch {
      // 解析失败 → content 是真实的纯文本（用户输入的 Markdown）
      return data.content
    }
  }

  // 尝试解析为总体大纲
  if (isOverallOutline(data)) {
    return overallOutlineToMarkdown(data)
  }

  // 尝试解析为章纲
  if (isChapterOutline(data)) {
    return chapterOutlineToMarkdown(data)
  }

  // 处理 sections 数组（来自详细大纲 / 分卷结构）
  if (data.sections && Array.isArray(data.sections)) {
    return data.sections.map((s: any, i: number) => {
      if (typeof s === 'string') return s
      if (isOverallOutline(s)) return overallOutlineToMarkdown(s)
      if (isChapterOutline(s)) return chapterOutlineToMarkdown(s)
      return `## 第 ${i + 1} 部分\n\n${JSON.stringify(s, null, 2)}`
    }).join('\n\n---\n\n')
  }

  // 兜底：返回 JSON 格式化（但标记为代码块让 Markdown 渲染）
  return '```json\n' + JSON.stringify(data, null, 2) + '\n```'
}
