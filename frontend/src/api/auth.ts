/** 鉴权接口：注册 / 登录 / 当前用户 */
import { request, jsonBody } from './request'

export interface AuthUser {
  id: number
  email: string
  role: string
  daily_quota: number
  created_at: string
}

export interface TokenPayload {
  access_token: string
  token_type: string
  /** 有效期（秒） */
  expires_in: number
  user: AuthUser
}

/** 注册成功即登录，直接拿到 token */
export function register(email: string, password: string): Promise<TokenPayload> {
  return request<TokenPayload>('/api/auth/register', {
    method: 'POST',
    ...jsonBody({ email, password }),
  })
}

export function login(email: string, password: string): Promise<TokenPayload> {
  return request<TokenPayload>('/api/auth/login', {
    method: 'POST',
    ...jsonBody({ email, password }),
  })
}

/** 用本地 token 换取当前用户，用于启动时校验登录态是否还有效 */
export function fetchMe(): Promise<AuthUser> {
  return request<AuthUser>('/api/auth/me')
}
