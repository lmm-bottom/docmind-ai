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

// ---------- 知识库 ----------

export function listKnowledgeBases(): Promise<KnowledgeBase[]> {
  return request<KnowledgeBase[]>('/api/knowledge-bases')
}

export function getKnowledgeBase(id: number): Promise<KnowledgeBase> {
  return request<KnowledgeBase>(`/api/knowledge-bases/${id}`)
}

export function createKnowledgeBase(data: {
  name: string
  description?: string
  owner_id?: number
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
  return request<void>(`/api/knowledge-bases/${id}`, { method: 'DELETE' })
}

// ---------- 文档 ----------

export function listDocuments(kbId: number): Promise<DocumentInfo[]> {
  return request<DocumentInfo[]>(`/api/knowledge-bases/${kbId}/documents`)
}

export function getDocument(docId: number): Promise<DocumentInfo> {
  return request<DocumentInfo>(`/api/documents/${docId}`)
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

export function deleteDocument(docId: number): Promise<void> {
  return request<void>(`/api/documents/${docId}`, { method: 'DELETE' })
}
