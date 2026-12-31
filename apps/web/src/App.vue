<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { auth, bootstrapAuth, isAdmin } from './auth'
import { initRouter, navigate, route } from './router'
import AppIcon from './components/AppIcon.vue'
import AppShell from './components/AppShell.vue'
import ToastHost from './components/ToastHost.vue'
import ForcePasswordView from './views/ForcePasswordView.vue'
import HistoryView from './views/HistoryView.vue'
import LoginView from './views/LoginView.vue'
import RecognitionDetailView from './views/RecognitionDetailView.vue'
import RecognizeView from './views/RecognizeView.vue'
import SettingsView from './views/SettingsView.vue'
import UsersView from './views/UsersView.vue'

type ViewName =
  | 'recognize'
  | 'recognition-detail'
  | 'history'
  | 'users'
  | 'settings'
  | 'forbidden'
  | 'not-found'

interface ResolvedView {
  name: ViewName
  id?: string
}

let stopRouter: (() => void) | null = null
const booting = ref(true)

function resolveView(path: string): ResolvedView {
  if (path === '/' || path === '/recognize') return { name: 'recognize' }
  if (path === '/history' || path === '/recognitions') return { name: 'history' }
  const recognition = path.match(/^\/recognitions\/(\d+)$/)
  if (recognition) return { name: 'recognition-detail', id: recognition[1] }
  if (path === '/users' || path === '/settings') {
    return isAdmin() ? { name: path === '/users' ? 'users' : 'settings' } : { name: 'forbidden' }
  }
  return { name: 'not-found' }
}

const resolved = computed<ResolvedView>(() => resolveView(route.path))

const viewComponent = computed(() => {
  switch (resolved.value.name) {
    case 'recognize':
      return RecognizeView
    case 'recognition-detail':
      return RecognitionDetailView
    case 'history':
      return HistoryView
    case 'users':
      return UsersView
    case 'settings':
      return SettingsView
    default:
      return null
  }
})

const bareScreen = computed<'loading' | 'login' | 'force-password' | null>(() => {
  if (booting.value || !auth.ready) return 'loading'
  if (!auth.user) return 'login'
  if (auth.user.must_change_password) return 'force-password'
  return null
})

watch(
  () => [auth.ready, auth.user?.id, auth.user?.must_change_password, route.path] as const,
  () => {
    if (!auth.ready) return
    if (auth.user && !auth.user.must_change_password) {
      if (route.path === '/login' || route.path === '/change-password') {
        navigate('/', {}, { replace: true })
      }
    }
  },
  { immediate: true },
)

onMounted(async () => {
  stopRouter = initRouter()
  try {
    await bootstrapAuth()
  } finally {
    booting.value = false
  }
})

onBeforeUnmount(() => {
  stopRouter?.()
  stopRouter = null
})

function goHome() {
  navigate('/')
}

function goHistory() {
  navigate('/history')
}
</script>

<template>
  <div v-if="bareScreen === 'loading'" class="boot-screen" role="status" aria-live="polite">
    <span class="brand-mark" aria-hidden="true">
      <span class="dot on d1"></span>
      <span class="dot d2"></span>
      <span class="dot on d3"></span>
      <span class="dot d4"></span>
      <span class="dot on d5"></span>
      <span class="dot on d6"></span>
    </span>
    <span class="spinner"></span>
    <p>正在进入 BRAP 工作台…</p>
  </div>

  <LoginView v-else-if="bareScreen === 'login'" />

  <ForcePasswordView v-else-if="bareScreen === 'force-password'" />

  <AppShell v-else>
    <component :is="viewComponent" v-if="viewComponent" :id="resolved.id" />

    <section v-else-if="resolved.name === 'forbidden'" class="state-page">
      <div class="state-card">
        <span class="state-icon"><AppIcon name="shield" :size="30" /></span>
        <p class="eyebrow">ACCESS DENIED</p>
        <h1>该页面仅管理员可用</h1>
        <p>账号管理与系统设置仅管理员可以访问。当前登录的是教师账号，仍可使用上传识别、结果校对与历史记录功能。</p>
        <div class="state-actions">
          <button class="btn btn-primary" type="button" @click="goHome">返回上传识别</button>
          <button class="btn btn-ghost" type="button" @click="goHistory">查看历史记录</button>
        </div>
      </div>
    </section>

    <section v-else class="state-page">
      <div class="state-card">
        <span class="state-icon"><AppIcon name="search" :size="30" /></span>
        <p class="eyebrow">PAGE NOT FOUND</p>
        <h1>没有找到这个页面</h1>
        <p>地址可能已经调整，或者链接输入有误。可以回到上传识别页，或查看历史识别记录。</p>
        <div class="state-actions">
          <button class="btn btn-primary" type="button" @click="goHome">返回上传识别</button>
          <button class="btn btn-ghost" type="button" @click="goHistory">查看历史记录</button>
        </div>
      </div>
    </section>
  </AppShell>

  <ToastHost />
</template>

<style scoped>
.boot-screen {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  background: var(--paper, #f6f1e7);
  color: var(--ink-muted, #6b6558);
}

.boot-screen p {
  margin: 0;
  font-size: 14px;
  letter-spacing: 0.02em;
}

.state-page {
  min-height: 60vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px 0;
}

.state-card {
  width: min(560px, 100%);
  background: #fffdf8;
  border: 1px solid #e9e1d2;
  border-radius: 24px;
  padding: 40px 32px;
  text-align: center;
  box-shadow: 0 18px 45px rgba(63, 54, 32, 0.08);
}

.state-icon {
  width: 64px;
  height: 64px;
  margin: 0 auto 18px;
  border-radius: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #2f5d46;
  background: #e6f0e8;
}

.state-card h1 {
  margin: 8px 0 12px;
  font-size: clamp(22px, 3vw, 28px);
}

.state-card > p:not(.eyebrow) {
  margin: 0 auto;
  max-width: 430px;
  line-height: 1.75;
  color: #6d6759;
}

.state-actions {
  display: flex;
  justify-content: center;
  gap: 12px;
  margin-top: 24px;
  flex-wrap: wrap;
}
</style>
