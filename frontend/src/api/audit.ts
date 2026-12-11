/**
 * 调用审计与配额
 *
 * 当前阶段后端只记录、不拦截：配额超限不会拒绝请求，
 * 这里的接口仅用于展示今日用量与排查调用失败。
 */
import { request } from './request'

export interface AiCallLog {
  id: number
  trace_id: string
  user_id: number | null
  model_used: string | null
  is_fallback: boolean
  latency_ms: number | null
  status: string
  error_detail: Record<string, unknown> | null
  created_at: string
}

export interface Quota {
  user_id: number
  daily_quota: number
  used_today: number
  remaining: number
  /** 后端是否真的拦截超限；当前恒为 false */
  enforced: boolean
}

/**
 * 当前登录用户的配额。
 * 后端按 token 判断归属，不再接受 user_id 参数。
 */
export function getQuota(): Promise<Quota> {
  return request<Quota>('/api/quota')
}

export function listAuditLogs(params: {
  userId?: number
  status?: 'success' | 'failed'
  limit?: number
  offset?: number
} = {}): Promise<AiCallLog[]> {
  const query = new URLSearchParams()
  if (params.userId != null) query.set('user_id', String(params.userId))
  if (params.status) query.set('status', params.status)
  if (params.limit != null) query.set('limit', String(params.limit))
  if (params.offset != null) query.set('offset', String(params.offset))
  const qs = query.toString()
  return request<AiCallLog[]>(`/api/audit/logs${qs ? `?${qs}` : ''}`)
}
