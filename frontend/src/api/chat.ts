/**
 * 对话相关接口封装
 * - 会话管理：增删改查走普通 JSON 请求
 * - 流式对话：fetch + ReadableStream 读取 text/event-stream，支持中断
 */
import { ElMessage } from 'element-plus'
import {
  UNAUTHORIZED_CODE,
  authHeaders,
  jsonBody,
  redirectToLogin,
  request,
  toApiError,
} from './request'

export interface ChatCallbacks {
  /** 收到一段增量文本 */
  onDelta: (text: string) => void
  /** 收到结构化事件（文档列表 / 需要选择知识库 / 引用来源） */
  onEvent?: (event: string, payload: unknown) => void
  /** 流结束 */
  onDone: () => void
  /** 出错（含用户主动中断） */
  onError: (err: Error) => void
}

export interface ChatSession {
  id: number
  user_id: number
  kb_id: number | null
  title: string | null
  created_at: string
}

/** 引用来源片段，对应后端 services/prompt.py 的 citations_from_hits */
export interface Citation {
  /** 与回答正文里的 [n] 标号对应 */
  index: number
  chunk_id: number
  doc_id: number
  /** 所属知识库：全库检索时同名文件可能来自不同库，需要标出来 */
  kb_id?: number
  kb_name?: string
  filename: string
  chunk_index: number
  /** 切片起点页号（1-based）。只有 PDF 有，其它格式为 null，前端退回按段定位 */
  page_no?: number | null
  /** 向量相似度，0~1 */
  score: number
  /** 片段内容前 200 字 */
  snippet: string
}

export interface ChatMessage {
  id: number
  session_id: number
  role: string
  content: string
  citations: Citation[] | null
  /** 结构化数据快照，例如 { doc_list: {...} } */
  attachments: Record<string, unknown> | null
  created_at: string
}

// ---------- 会话管理 ----------

export function listChatSessions(): Promise<ChatSession[]> {
  return request<ChatSession[]>('/api/chat/sessions')
}

export function createChatSession(
  data: { kb_id?: number | null; title?: string } = {},
): Promise<ChatSession> {
  return request<ChatSession>('/api/chat/sessions', {
    method: 'POST',
    ...jsonBody(data),
  })
}

export function listChatMessages(sessionId: number): Promise<ChatMessage[]> {
  return request<ChatMessage[]>(`/api/chat/sessions/${sessionId}/messages`)
}

export function updateChatSession(
  sessionId: number,
  data: { title: string },
): Promise<ChatSession> {
  return request<ChatSession>(`/api/chat/sessions/${sessionId}`, {
    method: 'PATCH',
    ...jsonBody(data),
  })
}

/**
 * 删除会话。
 * 后端返回 { error_code: 0, error_msg: "删除成功", data: null }，
 * request.ts 会自动剥掉外层，这里只关心是否成功。
 */
export function deleteChatSession(sessionId: number): Promise<void> {
  return request<null>(`/api/chat/delete/sessions/${sessionId}`, {
    method: 'POST',
  }).then(() => undefined)
}

// ---------- 流式对话 ----------

/**
 * 发起流式聊天请求
 * @param message 用户输入
 * @param signal AbortController 的 signal，用于中断
 * @param callbacks 回调集合
 * @param ctx 可选的会话 ID、知识库 ID 与来源文档 ID
 *            （带上 sessionId 才会落库；docIds 非空时只在这些文档内检索）
 */
export async function streamChat(
  message: string,
  signal: AbortSignal,
  callbacks: ChatCallbacks,
  ctx: {
    sessionId?: number | null
    kbId?: number | null
    docIds?: number[] | null
  } = {},
): Promise<void> {
  const { onDelta, onEvent, onDone, onError } = callbacks

  const body: Record<string, unknown> = { message }
  if (ctx.sessionId != null) body.session_id = ctx.sessionId
  if (ctx.kbId != null) body.kb_id = ctx.kbId
  // 空数组等价于「全部来源」，不必发给后端
  if (ctx.docIds?.length) body.doc_ids = ctx.docIds

  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(body),
      signal,
    })

    if (!response.ok) {
      // 流式接口同样返回统一错误体 { error_code, error_message }
      let errorBody: unknown = null
      try {
        errorBody = await response.json()
      } catch {
        // 不是 JSON，用默认文案
      }
      const error = toApiError(response.status, errorBody)
      if (response.status === 401 && error.code === UNAUTHORIZED_CODE) {
        // token 失效：回登录页，不再弹「请先登录」这种废话
        redirectToLogin()
      } else {
        ElMessage.error(error.message)
      }
      throw error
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
        const blockLines = block.split('\n')
        const dataLine = blockLines.find((line) => line.startsWith('data:'))
        if (!dataLine) continue

        const data = dataLine.slice(5).trim()
        if (data === '[DONE]') {
          onDone()
          return
        }

        // 带 event: 行的是结构化事件，否则是普通文本增量
        const eventLine = blockLines.find((line) => line.startsWith('event:'))
        if (eventLine) {
          const name = eventLine.slice(6).trim()
          try {
            onEvent?.(name, JSON.parse(data))
          } catch {
            // 事件体不是合法 JSON，忽略该帧
          }
          continue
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
