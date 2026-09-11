import api from './index'

// 后端 writing_assist_routes 挂载于 /api/v1/ai
// 与章节生成不同：这里不依赖大纲/实体图谱，只把已有文字当作前缀让模型往下写
export const writingAssistApi = {
  /** AI 续写：prefix 为光标之前的正文，suffix 可选（做中间填充）
   *  use_context=true 时会带上总纲/世界设定续写（更贴合本书）；false 为纯 FIM 补全 */
  continueWriting(data: {
    prefix: string
    suffix?: string
    max_tokens?: number
    project_id?: string
    use_context?: boolean
  }): Promise<{ success: boolean; data: { continuation: string; mode: string } }> {
    return api.post('/ai/continue', data)
  },
}
