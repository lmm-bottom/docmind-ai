<script setup lang="ts">
/**
 * 登录 / 注册页
 *
 * 两种模式共用一套表单，靠 mode 切换：
 * 登录只要邮箱+密码，注册多一个确认密码。
 * 提交成功后按 ?redirect= 跳回原来想去的页面。
 */
import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'

import { useUserStore } from '@/stores/user'

type Mode = 'login' | 'register'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()

const mode = ref<Mode>('login')
const formRef = ref<FormInstance>()
const submitting = ref(false)

const form = reactive({ email: '', password: '', confirm: '' })

const isRegister = computed(() => mode.value === 'register')

const confirmValidator = (_rule: unknown, value: string, callback: (e?: Error) => void) => {
  if (value !== form.password) callback(new Error('两次输入的密码不一致'))
  else callback()
}

const rules = computed<FormRules>(() => ({
  email: [
    { required: true, message: '请输入邮箱', trigger: 'blur' },
    { type: 'email', message: '邮箱格式不正确', trigger: 'blur' },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 8, message: '密码至少 8 位', trigger: 'blur' },
  ],
  ...(isRegister.value
    ? {
        confirm: [
          { required: true, message: '请再次输入密码', trigger: 'blur' },
          { validator: confirmValidator, trigger: 'blur' },
        ],
      }
    : {}),
}))

function switchMode(next: Mode): void {
  if (mode.value === next) return
  mode.value = next
  form.confirm = ''
  formRef.value?.clearValidate()
}

async function submit(): Promise<void> {
  const formEl = formRef.value
  if (!formEl) return
  const valid = await formEl.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const email = form.email.trim()
    if (isRegister.value) await userStore.register(email, form.password)
    else await userStore.login(email, form.password)

    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    await router.replace(redirect)
  } catch {
    // 具体错误提示由 request 层统一弹出，这里只负责恢复按钮状态
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-card">
      <div class="auth-brand">
        <span class="brand-mark">D</span>
        <div class="brand-copy">
          <h1>DocMind</h1>
          <p>让文档自己回答问题</p>
        </div>
      </div>

      <div class="mode-switch" role="tablist">
        <button
          type="button"
          role="tab"
          :class="{ active: !isRegister }"
          :aria-selected="!isRegister"
          @click="switchMode('login')"
        >
          登录
        </button>
        <button
          type="button"
          role="tab"
          :class="{ active: isRegister }"
          :aria-selected="isRegister"
          @click="switchMode('register')"
        >
          注册
        </button>
      </div>

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        class="auth-form"
        @submit.prevent="submit"
      >
        <el-form-item label="邮箱" prop="email">
          <el-input
            v-model="form.email"
            type="email"
            placeholder="you@example.com"
            autocomplete="username"
            size="large"
          />
        </el-form-item>

        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="至少 8 位"
            :autocomplete="isRegister ? 'new-password' : 'current-password'"
            size="large"
            @keyup.enter="submit"
          />
        </el-form-item>

        <el-form-item v-if="isRegister" label="确认密码" prop="confirm">
          <el-input
            v-model="form.confirm"
            type="password"
            show-password
            placeholder="再输入一次"
            autocomplete="new-password"
            size="large"
            @keyup.enter="submit"
          />
        </el-form-item>

        <el-button
          class="submit-btn"
          type="primary"
          size="large"
          :loading="submitting"
          @click="submit"
        >
          {{ isRegister ? '注册并登录' : '登录' }}
        </el-button>
      </el-form>

      <p class="demo-tip">
        演示账号 <code>demo@docmind.ai</code> / <code>demo123456</code>
      </p>
    </div>
  </div>
</template>

<style scoped>
.auth-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background:
    radial-gradient(1100px 520px at 18% 8%, rgba(63, 122, 229, 0.34), transparent 62%),
    linear-gradient(135deg, #102a5c 0%, #1d4d94 52%, #163a7d 100%);
}

.auth-card {
  width: 100%;
  max-width: 404px;
  padding: 30px 32px 24px;
  border-radius: 16px;
  background: #fff;
  box-shadow: 0 24px 60px rgba(9, 25, 60, 0.28);
}

.auth-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 22px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background: linear-gradient(180deg, #3b7bee 0%, #2558bd 100%);
  color: #fff;
  font-size: 20px;
  font-weight: 600;
}

.brand-copy h1 {
  margin: 0;
  font-size: 19px;
  font-weight: 600;
  color: var(--text-strong);
  line-height: 1.2;
}

.brand-copy p {
  margin: 3px 0 0;
  font-size: 12.5px;
  color: var(--text-muted);
}

.mode-switch {
  display: flex;
  gap: 4px;
  padding: 4px;
  margin-bottom: 18px;
  border-radius: 10px;
  background: #f1f4fa;
}

.mode-switch button {
  flex: 1;
  height: 34px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #5d6b85;
  font-size: 14px;
  cursor: pointer;
  transition: background-color 0.15s, color 0.15s;
}

.mode-switch button.active {
  background: #fff;
  color: var(--text-strong);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(22, 50, 107, 0.12);
}

.auth-form :deep(.el-form-item) {
  margin-bottom: 16px;
}

.auth-form :deep(.el-form-item__label) {
  padding-bottom: 4px;
  color: var(--text-body);
  font-size: 13px;
}

.submit-btn {
  width: 100%;
  margin-top: 4px;
  font-weight: 500;
}

.demo-tip {
  margin: 18px 0 0;
  padding-top: 14px;
  border-top: 1px solid var(--line);
  font-size: 12.5px;
  color: var(--text-muted);
  text-align: center;
}

.demo-tip code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f4fa;
  color: var(--text-strong);
  font-size: 12px;
}
</style>
