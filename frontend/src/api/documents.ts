/** 文档接口封装：列表（跨库）、正文（分块还原）与原始文件 */
import {
  UNAUTHORIZED_CODE,
  authHeaders,
  redirectToLogin,
  request,
  toApiError,
} from './request'

/** 文档列表项：带上所属知识库名，跨库列表时要标出来 */
export interface DocumentItem {
  id: number
  kb_id: number
  kb_name: string
  filename: string
  status: 'processing' | 'completed' | 'failed'
  error_msg: string | null
  chunk_count: number
  /** 是否留着原始文件：有就能原版预览，没有只能按分块拼文本 */
  source_available: boolean
  created_at: string
}

/** 一个检索分块：引用里的 chunk_index 可直接定位到对应段落 */
export interface DocChunk {
  chunk_index: number
  /** 切片起点页号（1-based）。只有 PDF 有，其它格式为 null */
  page_no?: number | null
  content: string
}

/** 文档正文：由分块按序拼回，用于无原始文件时的文本预览与引用定位 */
export interface DocumentContent extends DocumentItem {
  chunks: DocChunk[]
  char_count: number
}

/**
 * 文档列表。
 * @param kbId 传了就只列该库；不传则跨全部可见知识库（自己的 + 公开的）
 */
export function listDocuments(kbId?: number | null): Promise<DocumentItem[]> {
  const query = kbId != null ? `?kb_id=${kbId}` : ''
  return request<DocumentItem[]>(`/api/documents${query}`)
}

/** 文档正文，供文本预览与引用定位；silent 用于切换文档时避免连弹错误 */
export function getDocumentContent(
  docId: number,
  silent = false,
): Promise<DocumentContent> {
  return request<DocumentContent>(`/api/documents/${docId}/content`, undefined, {
    silent,
  })
}

/**
 * 取原始文件二进制。
 *
 * 不走 request()：那个封装假定响应是 JSON，而这里是文件流。
 * 也不用 <iframe src> 直接指向接口：那样必须把 token 拼在 URL 上，
 * 会留在浏览器历史与访问日志里。这里带 Authorization 取 blob，
 * 交给 pdf.js / docx-preview 在内存里渲染。
 */
export async function fetchDocumentBlob(docId: number): Promise<Blob> {
  const response = await fetch(`/api/documents/${docId}/raw`, {
    headers: authHeaders(),
  })

  if (!response.ok) {
    let body: unknown = null
    try {
      body = await response.json()
    } catch {
      // 响应体不是 JSON，用默认文案
    }
    const error = toApiError(response.status, body)
    if (response.status === 401 && error.code === UNAUTHORIZED_CODE) {
      redirectToLogin()
    }
    throw error
  }

  return response.blob()
}
