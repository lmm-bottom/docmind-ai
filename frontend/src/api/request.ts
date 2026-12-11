/**
 * 统一请求封装
 * - 后端错误响应体统一为 { error_code, error_message }，这里统一弹顶部轻提示
 * - 业务页面不要再自己 ElMessage.error，避免重复弹窗
 * - 自动带上 Bearer token；token 失效时清登录态并回登录页
 */
import { ElMessage } from 'element-plus'

/** 后端 deps.UNAUTHORIZED_CODE：token 缺失/过期/伪造 */
export const UNAUTHORIZED_CODE = 40100

const TOKEN_KEY = 'docmind.token'

/**
 * token 只存 localStorage 一处，store 与请求层都从这里读，
 * 避免「store 里有 token 但请求没带上」这种双份状态不同步的问题。
 */
export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? ''
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY)
}

/** 需要鉴权的请求头；未登录时返回空对象，让后端统一回 401 */
export function authHeaders(): Record<string, string> {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

/**
 * token 失效：清掉本地登录态并回登录页，带上原地址以便登录后跳回。
 * 用 location.replace 而不是 router.push：请求层不应该依赖 router 实例，
 * 也避免在路由守卫里再触发一次请求形成循环。
 */
export function redirectToLogin(): void {
  clearToken()
  const { pathname, search } = window.location
  if (pathname === '/login') return
  const current = `${pathname}${search}`
  const redirect = current === '/' ? '' : `?redirect=${encodeURIComponent(current)}`
  window.location.replace(`/login${redirect}`)
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code = 1,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

/** 从后端响应体里取出可读错误文案 */
function pickErrorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object') {
    const data = body as Record<string, unknown>
    if (typeof data.error_message === 'string' && data.error_message) return data.error_message
    if (typeof data.detail === 'string' && data.detail) return data.detail
  }
  return fallback
}

/** 把后端错误响应体转成 ApiError（不弹窗，弹窗由调用方决定） */
export function toApiError(status: number, body: unknown): ApiError {
  const code =
    body && typeof body === 'object' && typeof (body as Record<string, unknown>).error_code === 'number'
      ? ((body as Record<string, unknown>).error_code as number)
      : 1
  return new ApiError(status, pickErrorMessage(body, `请求失败（HTTP ${status}）`), code)
}

export interface RequestConfig {
  /**
   * 静默模式：出错时不弹统一提示，只抛 ApiError。
   * 用于轮询等「失败属于预期内」的场景，避免每秒弹一次错误。
   */
  silent?: boolean
}

/**
 * 后端统一成功响应体：{ error_code: 0, error_msg: "", data: ... }
 * 这里自动剥掉外层，业务代码拿到的仍是裸数据（数组 / 对象 / null）。
 */
interface SuccessEnvelope {
  error_code: number
  error_msg: string
  data: unknown
}

/** 判断响应体是否是统一包装格式 */
function isEnvelope(body: unknown): body is SuccessEnvelope {
  return (
    body !== null &&
    typeof body === 'object' &&
    !Array.isArray(body) &&
    'error_code' in body &&
    'data' in body
  )
}

/** 按配置决定是否弹窗 / 跳登录，然后抛出 ApiError */
function fail(status: number, body: unknown, silent = false): never {
  const error = toApiError(status, body)
  if (status === 401 && error.code === UNAUTHORIZED_CODE) {
    // 只有「token 失效」才跳登录；登录密码错误同样是 401，但 code 是 1，
    // 那种情况应该留在登录页看提示，不能被踢走。
    redirectToLogin()
  } else if (!silent) {
    ElMessage.error(error.message)
  }
  throw error
}

export async function request<T>(
  url: string,
  options?: RequestInit,
  config?: RequestConfig,
): Promise<T> {
  const silent = config?.silent === true
  let response: Response
  try {
    response = await fetch(url, {
      ...options,
      // 业务方传的 headers 优先（例如上传时不要设 Content-Type）
      headers: {
        ...authHeaders(),
        ...((options?.headers as Record<string, string> | undefined) ?? {}),
      },
    })
  } catch (err) {
    // 网络断开、后端未启动等，fetch 本身抛错
    if (!silent) ElMessage.error('网络异常，请检查后端服务是否已启动')
    throw err instanceof Error ? err : new Error(String(err))
  }

  if (!response.ok) {
    let body: unknown = null
    try {
      body = await response.json()
    } catch {
      // 响应体不是 JSON，用默认文案
    }
    fail(response.status, body, silent)
  }

  if (response.status === 204) return undefined as T

  const data = (await response.json()) as unknown
  if (isEnvelope(data)) {
    // 兼容「HTTP 200 + error_code」的历史格式
    if (data.error_code !== 0) fail(response.status, data, silent)
    // 剥掉外层，业务代码只关心 data
    return data.data as T
  }
  // 兜底：后端未包装的旧格式原样返回，避免升级期间前端崩掉
  return data as T
}

/** 生成 JSON 请求头与序列化 body，供各 API 复用 */
export function jsonBody(data: unknown): Pick<RequestInit, 'headers' | 'body'> {
  return {
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  }
}
