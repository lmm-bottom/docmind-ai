/**
 * 文档状态事件流（SSE）封装
 *
 * 用 EventSource 订阅后端 /api/knowledge-bases/{kb_id}/events，
 * 文档解析状态一变就收到推送，替代定时轮询。
 */
import type { DocumentInfo } from './knowledgeBase'
import { getToken } from './request'

/** 后端推送的事件体 */
export interface DocumentEvent {
  event: 'document.created' | 'document.updated' | 'document.deleted'
  doc_id: number
  kb_id: number
  /** deleted 事件只带 doc_id / kb_id */
  filename?: string
  status?: DocumentInfo['status']
  chunk_count?: number
  error_msg?: string | null
  created_at?: string | null
}

export interface DocEventCallbacks {
  /** 收到一条业务事件 */
  onEvent: (event: DocumentEvent) => void
  /** 连接建立（含重连成功） */
  onOpen?: () => void
  /** 连接异常：浏览器会自动重连，这里用于触发降级轮询 */
  onError?: () => void
}

export interface DocEventSubscription {
  /** 主动关闭连接，不再重连 */
  close: () => void
}

/**
 * 订阅某个知识库的文档事件。
 * @param kbId 知识库 ID
 * @param callbacks 回调集合
 */
export function subscribeDocEvents(
  kbId: number,
  callbacks: DocEventCallbacks,
): DocEventSubscription {
  // EventSource 不能自定义请求头，token 只能拼在 URL 上；
  // 后端 deps.extract_token 对这条路径做了兼容。
  const token = getToken()
  const query = token ? `?token=${encodeURIComponent(token)}` : ''
  const source = new EventSource(`/api/knowledge-bases/${kbId}/events${query}`)

  source.onopen = () => callbacks.onOpen?.()

  source.onmessage = (e: MessageEvent) => {
    try {
      callbacks.onEvent(JSON.parse(e.data) as DocumentEvent)
    } catch {
      // 心跳注释行不会触发 onmessage；解析失败说明是脏数据，忽略即可
    }
  }

  source.onerror = () => callbacks.onError?.()

  return {
    close: () => source.close(),
  }
}
