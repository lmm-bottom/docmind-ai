/** 全局搜索接口（对应后端 routers/search.py） */
import { request } from './request'
import type { KnowledgeBase } from './knowledgeBase'

/** 命中的文档，带所属知识库名称，可直接跳转 */
export interface DocumentHit {
  id: number
  kb_id: number
  kb_name: string
  filename: string
  status: 'processing' | 'completed' | 'failed'
  chunk_count: number
  created_at: string
}

export interface SearchResult {
  knowledge_bases: KnowledgeBase[]
  documents: DocumentHit[]
}

/**
 * 按关键词搜知识库（名称/描述）与文档（文件名）。
 * 搜不到返回空数组，不抛错。
 */
export function searchAll(q: string, limit = 20): Promise<SearchResult> {
  const params = new URLSearchParams({ q, limit: String(limit) })
  return request<SearchResult>(`/api/search?${params.toString()}`)
}
