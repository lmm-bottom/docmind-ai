/**
 * SSE 流式对话封装
 * - 使用 fetch + ReadableStream 读取 text/event-stream
 * - 通过 AbortController 支持“停止生成”
 * - 逐行解析 data: 事件，识别 [DONE] 结束标识
 */

export interface ChatCallbacks {
  /** 收到一段增量文本 */
  onDelta: (text: string) => void
  /** 流结束 */
  onDone: () => void
  /** 出错（含用户主动中断） */
  onError: (err: Error) => void
}

/**
 * 发起流式聊天请求
 * @param message 用户输入
 * @param signal AbortController 的 signal，用于中断
 * @param callbacks 回调集合
 */
export async function streamChat(
  message: string,
  signal: AbortSignal,
  callbacks: ChatCallbacks,
): Promise<void> {
  const { onDelta, onDone, onError } = callbacks

  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message }),
      signal,
    })

    if (!response.ok) {
      throw new Error(`请求失败: HTTP ${response.status}`)
    }
    if (!response.body) {
      throw new Error('响应没有 body，无法读取流')
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      // 解码并将本次数据与上次残留拼接
      buffer += decoder.decode(value, { stream: true })

      // SSE 以空行（\n\n）分隔事件
      const lines = buffer.split('\n\n')
      buffer = lines.pop() ?? ''

      for (const block of lines) {
        const dataLine = block
          .split('\n')
          .find((line) => line.startsWith('data:'))
        if (!dataLine) continue

        const data = dataLine.slice(5).trim()
        if (data === '[DONE]') {
          onDone()
          return
        }
        onDelta(data)
      }
    }

    // 流自然结束但没有收到 [DONE]
    onDone()
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      // 用户主动停止，当作正常结束处理
      onDone()
      return
    }
    onError(err instanceof Error ? err : new Error(String(err)))
  }
}
