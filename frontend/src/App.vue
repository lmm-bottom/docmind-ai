<script setup lang="ts">
import { ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { pushRecentSearch } from '@/utils/recentSearches'

const route = useRoute()
const router = useRouter()

const keyword = ref('')

/** 顶部标签：首页为看板，其余为现有功能页 */
const tabs = [
  { to: '/', label: '首页' },
  { to: '/chat', label: '智能问答' },
  { to: '/kb', label: '知识库' },
  { to: '/about', label: '关于' },
]

/** 手写高亮：'/' 用精确匹配，否则 '/kb/:id' 也会点亮「首页」 */
function isActive(to: string): boolean {
  if (to === '/') return route.path === '/'
  return route.path === to || route.path.startsWith(`${to}/`)
}

/** 搜索落到知识库页：后端 /api/search 同时匹配知识库与文档文件名 */
function submitSearch() {
  const q = keyword.value.trim()
  if (q) pushRecentSearch(q)
  router.push({ path: '/kb', query: q ? { q } : {} })
}

// 从看板「最近搜索」等处跳进来时，把 ?q= 回填到输入框，避免搜索框和结果不一致
watch(
  () => route.query.q,
  (q) => {
    if (typeof q === 'string' && q !== keyword.value) keyword.value = q
  },
)
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <button class="icon-btn" type="button" aria-label="收起导航">
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
          <path
            d="M4 6h16M4 12h16M4 18h16"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
          />
        </svg>
      </button>

      <div class="brand">
        <span class="brand-mark">D</span>
        <span class="brand-text">DocMind</span>
      </div>

      <form class="search" role="search" @submit.prevent="submitSearch">
        <svg class="search-icon" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
          <circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" stroke-width="1.8" />
          <path d="M16 16l4 4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
        </svg>
        <input
          v-model="keyword"
          type="search"
          placeholder="搜索知识库、文档"
          aria-label="搜索知识库、文档"
        />
        <button class="search-filter" type="button" aria-label="筛选" title="筛选（待接入）">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
            <path
              d="M4 7h10M18 7h2M4 17h2M10 17h10"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
            />
            <circle cx="16" cy="7" r="2" fill="none" stroke="currentColor" stroke-width="1.8" />
            <circle cx="8" cy="17" r="2" fill="none" stroke="currentColor" stroke-width="1.8" />
          </svg>
        </button>
      </form>

      <div class="top-actions">
        <button class="icon-btn" type="button" aria-label="帮助" title="帮助">
          <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true">
            <circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="1.6" />
            <path
              d="M9.6 9.4a2.5 2.5 0 1 1 3.3 2.4c-.6.2-.9.8-.9 1.4v.4"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
            />
            <circle cx="12" cy="16.6" r="1" fill="currentColor" />
          </svg>
        </button>
        <button class="icon-btn" type="button" aria-label="通知" title="通知">
          <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true">
            <path
              d="M6.5 10a5.5 5.5 0 0 1 11 0c0 3.2.7 4.6 1.4 5.5H5.1c.7-.9 1.4-2.3 1.4-5.5Z"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linejoin="round"
            />
            <path d="M10 18.2a2 2 0 0 0 4 0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
          </svg>
        </button>

        <div class="user" title="未登录">
          <span class="avatar" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18">
              <circle cx="12" cy="9" r="3.4" fill="none" stroke="currentColor" stroke-width="1.7" />
              <path
                d="M5.5 19c.7-3 3.3-4.6 6.5-4.6s5.8 1.6 6.5 4.6"
                fill="none"
                stroke="currentColor"
                stroke-width="1.7"
                stroke-linecap="round"
              />
            </svg>
          </span>
          <span class="user-name">未登录</span>
        </div>
      </div>
    </header>

    <div class="subnav">
      <button class="fab" type="button" aria-label="新建" @click="router.push('/kb')">+</button>
      <nav class="tabs">
        <RouterLink
          v-for="tab in tabs"
          :key="tab.to"
          :to="tab.to"
          class="tab"
          :class="{ active: isActive(tab.to) }"
        >
          {{ tab.label }}
        </RouterLink>
      </nav>
    </div>

    <main class="content">
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  background: var(--page-bg);
}

/* ---------- 顶部栏 ---------- */
.topbar {
  height: var(--shell-topbar-h);
  flex: none;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 0 20px;
  background: linear-gradient(90deg, #12306a 0%, #1d4d94 58%, #1a3f7d 100%);
  color: #fff;
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: rgba(255, 255, 255, 0.86);
  cursor: pointer;
  transition: background-color 0.15s;
}

.icon-btn:hover {
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
  margin-right: 6px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.16);
  font-size: 14px;
  font-weight: 600;
}

.brand-text {
  font-size: 15px;
  font-weight: 500;
  letter-spacing: 0.2px;
}

.search {
  flex: 1;
  max-width: 720px;
  height: 38px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 8px 0 12px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.16);
  transition: background-color 0.15s;
}

.search:focus-within {
  background: rgba(255, 255, 255, 0.24);
}

.search-icon {
  flex: none;
  color: rgba(255, 255, 255, 0.85);
}

.search input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: #fff;
  font-size: 14px;
}

.search input::placeholder {
  color: rgba(255, 255, 255, 0.7);
}

.search input::-webkit-search-cancel-button {
  filter: invert(1);
  opacity: 0.6;
}

.search-filter {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: rgba(255, 255, 255, 0.85);
  cursor: pointer;
}

.search-filter:hover {
  background: rgba(255, 255, 255, 0.16);
}

.top-actions {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
}

.user {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: 6px;
  padding: 4px 10px 4px 4px;
  border-radius: 999px;
  cursor: default;
}

.user:hover {
  background: rgba(255, 255, 255, 0.1);
}

.avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: #e9eef7;
  color: #7c8aa3;
  border: 1px solid rgba(255, 255, 255, 0.5);
}

.user-name {
  font-size: 13px;
  color: rgba(255, 255, 255, 0.88);
}

/* ---------- 标签行 ---------- */
.subnav {
  height: var(--shell-subnav-h);
  flex: none;
  display: flex;
  align-items: center;
  gap: 26px;
  padding: 0 32px;
  background: var(--page-bg);
}

.fab {
  flex: none;
  width: 40px;
  height: 40px;
  border: 0;
  border-radius: 50%;
  background: linear-gradient(180deg, #3b7bee 0%, #2558bd 100%);
  color: #fff;
  font-size: 22px;
  line-height: 1;
  cursor: pointer;
  box-shadow: 0 2px 6px rgba(37, 88, 189, 0.28);
  transition: transform 0.15s;
}

.fab:hover {
  transform: translateY(-1px);
}

.tabs {
  display: flex;
  align-items: center;
  gap: 30px;
  height: 100%;
}

.tab {
  position: relative;
  display: flex;
  align-items: center;
  height: 100%;
  font-size: 15px;
  color: #5d6b85;
  transition: color 0.15s;
}

.tab:hover {
  color: var(--text-strong);
}

.tab.active {
  color: var(--text-strong);
  font-weight: 600;
}

.tab.active::after {
  content: '';
  position: absolute;
  left: 50%;
  bottom: 8px;
  width: 26px;
  height: 3px;
  border-radius: 2px;
  background: var(--accent);
  transform: translateX(-50%);
}

/* ---------- 内容区 ---------- */
.content {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

@media (max-width: 900px) {
  .brand-text,
  .user-name {
    display: none;
  }

  .subnav {
    padding: 0 16px;
    gap: 16px;
  }

  .tabs {
    gap: 18px;
  }
}
</style>
