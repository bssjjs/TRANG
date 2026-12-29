<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { auth, isAdmin, logout } from '../auth'
import { navigate, route } from '../router'
import { initialOf, roleLabel } from '../util'
import AppIcon from './AppIcon.vue'
import ChangePasswordModal from './ChangePasswordModal.vue'

interface NavItem {
  to: string
  label: string
  icon: string
  adminOnly?: boolean
}

const navItems: NavItem[] = [
  { to: '/', label: '工作台', icon: 'dashboard' },
  { to: '/recognize', label: '盲文识别', icon: 'scan' },
  { to: '/assignments', label: '批改记录', icon: 'assignments' },
  { to: '/textbooks', label: '教材与对照', icon: 'textbook' },
  { to: '/students', label: '学生管理', icon: 'students' },
  { to: '/statistics', label: '批改统计', icon: 'chart' },
  { to: '/users', label: '账号管理', icon: 'users', adminOnly: true },
  { to: '/settings', label: '模型与设置', icon: 'settings' },
]

const visibleNav = computed(() => navItems.filter((item) => !item.adminOnly || isAdmin()))
const drawerOpen = ref(false)
const passwordOpen = ref(false)
const loggingOut = ref(false)

function isActive(to: string): boolean {
  if (to === '/') return route.path === '/'
  if (to === '/recognize') {
    return route.path === '/recognize' || route.path === '/recognitions'
  }
  return route.path === to || route.path.startsWith(`${to}/`)
}

function pageTitle(): string {
  const path = route.path
  if (path === '/') return '工作台'
  if (path === '/recognize' || path === '/recognitions') return '盲文识别'
  if (path.startsWith('/recognitions/')) return '识别结果与校对'
  if (path === '/assignments') return '批改记录'
  if (path.startsWith('/assignments/')) return '作业批改'
  if (path === '/textbooks') return '教材与对照'
  if (path === '/students') return '学生管理'
  if (path === '/statistics') return '批改统计'
  if (path === '/users') return '账号管理'
  if (path === '/settings') return '模型与设置'
  return '页面未找到'
}

function go(to: string) {
  drawerOpen.value = false
  navigate(to)
}

async function handleLogout() {
  loggingOut.value = true
  try {
    await logout()
  } finally {
    loggingOut.value = false
    navigate('/login', {}, { replace: true })
  }
}

watch(
  () => route.path,
  () => {
    drawerOpen.value = false
    window.scrollTo({ top: 0, behavior: 'instant' })
  },
)

watch(drawerOpen, (open) => {
  document.body.style.overflow = open ? 'hidden' : ''
})
onBeforeUnmount(() => {
  document.body.style.overflow = ''
})
</script>

<template>
  <div class="app-frame">
    <div v-if="drawerOpen" class="drawer-scrim" @click="drawerOpen = false"></div>
    <aside class="sidebar" :class="{ 'is-open': drawerOpen }">
      <div class="sidebar-top">
        <button class="brand" type="button" @click="go('/')">
          <span class="brand-mark" aria-hidden="true">
            <span class="dot on d1"></span>
            <span class="dot d2"></span>
            <span class="dot on d3"></span>
            <span class="dot d4"></span>
            <span class="dot on d5"></span>
            <span class="dot on d6"></span>
          </span>
          <span class="brand-text">
            <strong>点读</strong>
            <small>盲文识别与转写</small>
          </span>
        </button>
        <button class="icon-btn sidebar-close" type="button" aria-label="关闭菜单" @click="drawerOpen = false">
          <AppIcon name="close" :size="20" />
        </button>
      </div>

      <div class="sidebar-scroll">
        <p class="nav-caption">教学与识别</p>
        <nav class="nav-list" aria-label="主导航">
          <button
            v-for="item in visibleNav"
            :key="item.to"
            type="button"
            class="nav-item"
            :class="{ 'is-active': isActive(item.to) }"
            :aria-current="isActive(item.to) ? 'page' : undefined"
            @click="go(item.to)"
          >
            <AppIcon :name="item.icon" :size="19" />
            <span>{{ item.label }}</span>
            <span v-if="isActive(item.to)" class="nav-active-dot"></span>
          </button>
        </nav>

        <div class="sidebar-card">
          <span class="sidebar-card-icon"><AppIcon name="sparkles" :size="17" /></span>
          <p><strong>让机器初读，让老师定稿。</strong></p>
          <p class="sidebar-card-text">自动转写仍可能有同音字与漏检，请结合原图逐行校对后再批改。</p>
        </div>
      </div>

      <div class="sidebar-foot">
        <div class="profile">
          <span class="avatar">{{ initialOf(auth.user?.display_name ?? '') }}</span>
          <div class="profile-meta">
            <strong :title="auth.user?.display_name">{{ auth.user?.display_name }}</strong>
            <span>{{ roleLabel(auth.user?.role ?? 'teacher') }} · {{ auth.user?.username }}</span>
          </div>
          <button class="icon-btn icon-btn-light" type="button" title="修改密码" aria-label="修改密码" @click="passwordOpen = true">
            <AppIcon name="key" :size="18" />
          </button>
          <button
            class="icon-btn icon-btn-light"
            type="button"
            title="退出登录"
            aria-label="退出登录"
            :disabled="loggingOut"
            @click="handleLogout"
          >
            <AppIcon name="logout" :size="18" />
          </button>
        </div>
        <p class="sidebar-note">本地运行 · 数据保存在本机</p>
      </div>
    </aside>

    <div class="app-body">
      <header class="mobile-topbar">
        <button class="icon-btn" type="button" aria-label="打开菜单" @click="drawerOpen = true">
          <AppIcon name="menu" :size="22" />
        </button>
        <span class="mobile-title">{{ pageTitle() }}</span>
        <span class="avatar avatar-sm">{{ initialOf(auth.user?.display_name ?? '') }}</span>
      </header>
      <main class="page-main">
        <slot />
      </main>
      <footer class="app-foot">
        <span>点读 · 基于 YOLO 的盲文图像识别与转写系统</span>
        <span>毕业设计 · 本地教学系统</span>
      </footer>
    </div>
    <ChangePasswordModal :open="passwordOpen" @close="passwordOpen = false" />
  </div>
</template>
