/** 知识库与文档接口封装（对应后端 knowledge_bases.py / documents.py） */
import { request, jsonBody } from './request'

export interface KnowledgeBase {
  id: number
  owner_id: number
  name: string
  description: string | null
  is_public: boolean
  created_at: string
}

export interface DocumentInfo {
  id: number
  kb_id: number
  filename: string
  status: 'processing' | 'completed' | 'failed'
  error_msg: string | null
  chunk_count: number
  created_at: string
}

/** 知识库详情：一次返回知识库信息和文档列表 */
export interface KnowledgeBaseDetail extends KnowledgeBase {
  documents: DocumentInfo[]
}

// ---------- 知识库 ----------

export function listKnowledgeBases(): Promise<KnowledgeBase[]> {
  return request<KnowledgeBase[]>('/api/knowledge-bases')
}

/**
 * 查询知识库详情（含文档列表 documents）。
 * 后端接口：GET /api/knowledge-bases/getDocs?id=5
 * @param silent 静默模式：出错不弹窗，用于后台轮询
 */
export function getKnowledgeBase(
  id: number,
  silent = false,
): Promise<KnowledgeBaseDetail> {
  return request<KnowledgeBaseDetail>(
    `/api/knowledge-bases/getDocs?id=${id}`,
    undefined,
    { silent },
  )
}

/** 创建知识库：owner 由后端从 token 取，不作为入参 */
export function createKnowledgeBase(data: {
  name: string
  description?: string
  is_public?: boolean
}): Promise<KnowledgeBase> {
  return request<KnowledgeBase>('/api/knowledge-bases', {
    method: 'POST',
    ...jsonBody(data),
  })
}

export function updateKnowledgeBase(
  id: number,
  data: { name?: string; description?: string; is_public?: boolean },
): Promise<KnowledgeBase> {
  return request<KnowledgeBase>(`/api/knowledge-bases/${id}`, {
    method: 'PATCH',
    ...jsonBody(data),
  })
}

export function deleteKnowledgeBase(id: number): Promise<void> {
  // 后端返回 { error_code: 0, error_msg: "删除成功", data: null }，解包后为 null
  return request<null>(`/api/knowledge-bases/${id}`, { method: 'DELETE' }).then(
    () => undefined,
  )
}

// ---------- 文档 ----------

/**
 * 查询单篇文档状态。
 * @param silent 静默模式：出错不弹窗，用于轮询（文档可能已被删除）
 */
export function getDocument(docId: number, silent = false): Promise<DocumentInfo> {
  return request<DocumentInfo>(`/api/documents/${docId}`, undefined, { silent })
}

/** 上传文档：FormData 由浏览器自动设置 multipart boundary，不要手动写 Content-Type */
export function uploadDocument(kbId: number, file: File): Promise<DocumentInfo> {
  const form = new FormData()
  form.append('file', file)
  return request<DocumentInfo>(`/api/knowledge-bases/${kbId}/documents`, {
    method: 'POST',
    body: form,
  })
}

export function deleteDocument(id: number): Promise<void> {
  // 后端：POST /api/documents/delete，body { id }，返回 { error_code: 0, error_msg: "删除成功", data: null }
  return request<null>('/api/documents/delete', {
    method: 'POST',
    ...jsonBody({ id }),
  }).then(() => undefined)
}
