import { createRouter, createWebHistory } from 'vue-router'
import ChatView from '../views/ChatView.vue'
import { getToken } from '@/api/request'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/LoginView.vue'),
      // public：唯一不需要登录就能访问的页面
      meta: { title: '登录', public: true },
    },
    {
      path: '/',
      name: 'dashboard',
      component: () => import('../views/DashboardView.vue'),
      meta: { title: '首页' },
    },
    {
      path: '/chat',
      name: 'chat',
      component: ChatView,
      meta: { title: '智能问答' },
    },
    {
      path: '/workspace',
      name: 'workspace',
      component: () => import('../views/WorkspaceView.vue'),
      meta: { title: '工作台' },
    },
    {
      path: '/kb',
      name: 'kb-list',
      component: () => import('../views/KnowledgeBaseView.vue'),
      meta: { title: '知识库' },
    },
    {
      path: '/kb/:id',
      name: 'kb-documents',
      component: () => import('../views/DocumentView.vue'),
      meta: { title: '文档管理' },
    },
    {
      path: '/about',
      name: 'about',
      component: () => import('../views/AboutView.vue'),
      meta: { title: '关于' },
    },
  ],
})

/**
 * 登录守卫
 *
 * 判断只依赖 localStorage 里的 token（同步、无请求）；
 * token 是否真的有效交给后端 401 处理，避免每次跳页都请求一次 /me。
 */
router.beforeEach((to) => {
  const loggedIn = getToken().length > 0

  if (to.meta.public === true) {
    // 已登录还去登录页，直接送回首页
    return loggedIn && to.name === 'login' ? { path: '/' } : true
  }

  if (!loggedIn) {
    return {
      path: '/login',
      // 回跳地址：首页不用带，否则登录后地址栏会多一个 ?redirect=%2F
      query: to.fullPath === '/' ? {} : { redirect: to.fullPath },
    }
  }

  return true
})

export default router
