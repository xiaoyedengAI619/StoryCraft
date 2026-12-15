import { describe, expect, it } from 'vitest'
import { readConversationStream } from './conversationStream'

/** 根据文本或字节块构造 SSE 响应，并返回底层流用于检查 reader 是否释放 */
function makeResponse(chunks: Array<string | Uint8Array>) {
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(typeof chunk === 'string' ? encoder.encode(chunk) : chunk)
      }
      controller.close()
    },
  })
  return {
    response: new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } }),
    stream,
  }
}

describe('readConversationStream', () => {
  it('解析 data 事件，忽略注释，兼容 CRLF、data 无空格和无尾换行', async () => {
    const text =
      ': 心跳注释\r\n\r\n' +
      'data:{"type":"content","data":"第一段"}\r\n\r\n' +
      ':忽略这条注释\r\n' +
      'data: {"type":"done","data":"第二段"}'
    const { response } = makeResponse([text])
    const events: any[] = []

    await readConversationStream(response, (event) => events.push(event))

    expect(events).toEqual([
      { type: 'content', data: '第一段' },
      { type: 'done', data: '第二段' },
    ])
  })

  it('跨块切分 UTF-8 中文、CRLF 和结尾时仍能正确解析', async () => {
    const text =
      'data:{"message":"你好，世界"}\r\n\r\n' +
      'data:{"message":"跨块中文"}\r\n\r\n' +
      'data:{"message":"最后一条无尾换行"}'
    const encoder = new TextEncoder()
    const bytes = encoder.encode(text)
    const firstChinese = encoder.encode('你')
    const chineseStart = bytes.findIndex((_, index) =>
      firstChinese.every((byte, offset) => bytes[index + offset] === byte),
    )
    const crlfStart = bytes.findIndex(
      (byte, index) => byte === 0x0d && bytes[index + 1] === 0x0a,
    )
    const splitPoints = [chineseStart + 1, crlfStart + 1]
    const chunks: Uint8Array[] = []
    let start = 0
    for (const end of splitPoints) {
      chunks.push(bytes.slice(start, end))
      start = end
    }
    chunks.push(bytes.slice(start))
    const { response } = makeResponse(chunks)
    const events: any[] = []

    await readConversationStream(response, (event) => events.push(event))

    expect(events).toEqual([
      { message: '你好，世界' },
      { message: '跨块中文' },
      { message: '最后一条无尾换行' },
    ])
  })

  it('非法 JSON 抛出错误且不泄露正文内容，同时释放 reader', async () => {
    const secret = '绝密正文-123456'
    const text = `data:{"type":"content","secret":"${secret}"\r\n\r\n`
    const { response, stream } = makeResponse([text])
    let caught: unknown

    try {
      await readConversationStream(response, () => undefined)
    } catch (error) {
      caught = error
    }

    expect(caught).toBeInstanceOf(Error)
    const message = (caught as Error).message
    expect(message).toContain('JSON')
    expect(message).not.toContain(secret)
    expect(message).not.toContain('secret')
    expect(stream.locked).toBe(false)
  })

  it('解析出错时取消底层流，不把连接留在读取中', async () => {
    let cancelled = false
    const encoder = new TextEncoder()
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('data:{"broken":\n\n'))
      },
      cancel() {
        cancelled = true
      },
    })
    const response = new Response(stream, {
      headers: { 'Content-Type': 'text/event-stream' },
    })

    await expect(readConversationStream(response, () => undefined)).rejects.toThrow('JSON')
    expect(cancelled).toBe(true)
    expect(stream.locked).toBe(false)
  })

  it('回调异常向上传递，并释放 reader', async () => {
    const boom = new Error('回调自身失败')
    const { response, stream } = makeResponse(['data:{"type":"content","data":"正文"}\n\n'])

    await expect(
      readConversationStream(response, () => {
        throw boom
      }),
    ).rejects.toBe(boom)
    expect(stream.locked).toBe(false)
  })

  it('只负责解析，不拦截 done 等终态，后续事件仍会回调', async () => {
    const text =
      'data:{"type":"done","data":1}\n\n' +
      'data:{"type":"after_done","data":2}'
    const { response, stream } = makeResponse([text])
    const events: any[] = []

    await readConversationStream(response, (event) => events.push(event))

    expect(events).toEqual([
      { type: 'done', data: 1 },
      { type: 'after_done', data: 2 },
    ])
    expect(stream.locked).toBe(false)
  })
})
