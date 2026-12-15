/**
 * 读取对话 SSE 流并解析 data 字段中的 JSON 事件。
 * 仅负责解析与分发，不处理 done 等业务终态。
 */
export async function readConversationStream(
  response: Response,
  onEvent: (event: any) => void,
): Promise<void> {
  const body = response.body
  if (!body) {
    throw new Error('响应体为空，无法读取事件流')
  }

  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let dataLines: string[] = []

  // 空行表示一个事件结束；多个 data 行按 SSE 规范用换行拼接
  const dispatchEvent = () => {
    if (dataLines.length === 0) return
    const payload = dataLines.join('\n')
    dataLines = []
    let event: any
    try {
      event = JSON.parse(payload)
    } catch {
      // 丢弃原始解析异常，避免将事件正文泄露到错误信息中
      throw new Error('SSE 事件不是合法 JSON')
    }
    onEvent(event)
  }

  const handleLine = (line: string) => {
    if (line === '') {
      dispatchEvent()
      return
    }
    if (line.startsWith(':')) return; // 忽略注释行
    if (!line.startsWith('data:')) return; // 其余 SSE 字段不参与解析
    let value = line.slice(5)
    if (value.startsWith(' ')) value = value.slice(1); // 去掉可选的单个空格
    dataLines.push(value)
  }

  const processLines = (flush: boolean) => {
    while (true) {
      let index = -1
      for (let i = 0; i < buffer.length; i++) {
        const char = buffer[i]
        if (char === '\n' || char === '\r') {
          index = i
          break
        }
      }
      if (index === -1) break

      const char = buffer[index]
      // 块尾单独的 \r 可能是被切开的 CRLF，等下一块或流结束时再判断
      if (char === '\r' && index === buffer.length - 1 && !flush) break

      const line = buffer.slice(0, index)
      const step = char === '\r' && buffer[index + 1] === '\n' ? 2 : 1
      buffer = buffer.slice(index + step)
      handleLine(line)
    }

    if (flush && buffer.length > 0) {
      handleLine(buffer)
      buffer = ''
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        buffer += decoder.decode(); // 刷新解码器中可能残留的半个中文字符
        processLines(true)
        dispatchEvent(); // 兼容没有尾换行的最后一个事件
        return
      }
      buffer += decoder.decode(value, { stream: true })
      processLines(false)
    }
  } catch (error) {
    // 解析失败或消费方回调抛错：取消未读完的响应体，避免连接继续占用到流结束
    try {
      await reader.cancel()
    } catch {
      // 取消失败不应覆盖原始错误
    }
    throw error
  } finally {
    reader.releaseLock()
  }
}
