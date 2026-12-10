import { createRouter, createWebHistory } from 'vue-router'
import ChatView from '../views/ChatView.vue'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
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

export default router
