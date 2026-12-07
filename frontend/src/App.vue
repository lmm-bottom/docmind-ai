<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand">
        <span class="brand-mark">D</span>
        <span class="brand-name">DocMind AI</span>
      </div>
      <nav>
        <RouterLink to="/">智能问答</RouterLink>
        <RouterLink to="/kb">知识库</RouterLink>
        <RouterLink to="/about">关于</RouterLink>
      </nav>
    </header>

    <main>
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
}

.topbar {
  height: 60px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: #fff;
  border-bottom: 1px solid #e4e7ed;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  background: #409eff;
  color: #fff;
  font-weight: 600;
}

.brand-name {
  font-size: 16px;
  font-weight: 500;
}

nav {
  display: flex;
  gap: 20px;
}

nav a {
  color: #606266;
  text-decoration: none;
  font-size: 14px;
}

nav a.router-link-exact-active {
  color: #409eff;
  font-weight: 500;
}
</style>
