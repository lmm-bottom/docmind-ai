/**
 * 登录态
 *
 * token 的唯一真相源是 localStorage（见 api/request.ts 的 getToken），
 * 这里的 token / user 只是它的响应式镜像，供顶栏等 UI 使用。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import {
  fetchMe,
  login as loginApi,
  register as registerApi,
  type AuthUser,
} from '@/api/auth'
import { clearToken, getToken, setToken } from '@/api/request'

export const useUserStore = defineStore('user', () => {
  const token = ref(getToken())
  const user = ref<AuthUser | null>(null)

  const isLoggedIn = computed(() => token.value.length > 0)
  // 有 token 但 /me 还没回来时给个过渡文案，避免顶栏闪一下「未登录」
  const displayName = computed(
    () => user.value?.email ?? (token.value ? '加载中…' : '未登录'),
  )

  function apply(payload: { access_token: string; user: AuthUser }) {
    setToken(payload.access_token)
    token.value = payload.access_token
    user.value = payload.user
  }

  function reset() {
    clearToken()
    token.value = ''
    user.value = null
  }

  async function login(email: string, password: string) {
    apply(await loginApi(email, password))
  }

  async function register(email: string, password: string) {
    apply(await registerApi(email, password))
  }

  /**
   * 启动时用本地 token 换一次用户信息，确认它还没过期。
   * token 失效时 request 层会清 token 并跳登录，这里只需同步本地状态。
   */
  async function loadMe() {
    if (!token.value) return
    try {
      user.value = await fetchMe()
    } catch {
      reset()
    }
  }

  function logout() {
    reset()
  }

  return {
    token,
    user,
    isLoggedIn,
    displayName,
    login,
    register,
    loadMe,
    logout,
    reset,
  }
})
