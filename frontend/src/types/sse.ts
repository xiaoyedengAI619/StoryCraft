// SSE 事件相关类型

import type { WritingBrief, PostProcessingResult } from './index'

export interface SSEStreamOptions {
  url: string
  method?: 'POST' | 'GET'
  body?: Record<string, any>
  headers?: Record<string, string>
  signal?: AbortSignal
  onMessage: (eventType: string, data: any) => void
  onError?: (error: Error) => void
  onComplete?: () => void
}

export interface OutlineGenerateSSEEvent {
  event: 'start' | 'progress' | 'complete' | 'error'
  data: {
    message?: string
    progress?: number
    outline?: any
    error?: string
  }
}

export interface DetailedOutlineSSEEvent {
  event: 'start' | 'progress' | 'complete' | 'error'
  data: {
    message?: string
    progress?: number
    detailed_outline?: any
    error?: string
  }
}

export interface ChapterGenerateSSEEvent {
  event: 'brief' | 'content' | 'post_processing' | 'result' | 'done' | 'error'
  data: WritingBrief | string | PostProcessingResult | { message: string; word_count: number } | { error: string }
}
