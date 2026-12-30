<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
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

interface BodyScrollLockState {
  count: number
  previousOverflow: string
}

const MOBILE_QUERY = '(max-width: 1024px)'
const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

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

/**
 * 与 Modal.vue 共用同一把引用计数滚动锁（挂在 window 上的同一注册表），
 * 避免抽屉与弹窗互相提前解锁或永久锁住页面滚动。
 */
function lockBodyScroll(): void {
  const host = window as unknown as Record<string, BodyScrollLockState | undefined>
  let state = host.__odBodyScrollLock
  if (!state) {
    state = { count: 0, previousOverflow: document.body.style.overflow }
    host.__odBodyScrollLock = state
  }
  state.count += 1
  document.body.style.overflow = 'hidden'
}

function unlockBodyScroll(): void {
  const host = window as unknown as Record<string, BodyScrollLockState | undefined>
  const state = host.__odBodyScrollLock
  if (!state) return
  state.count = Math.max(0, state.count - 1)
  if (state.count === 0) {
    document.body.style.overflow = state.previousOverflow
    delete host.__odBodyScrollLock
  }
}

const visibleNav = computed(() => navItems.filter((item) => !item.adminOnly || isAdmin()))
const drawerOpen = ref(false)
const passwordOpen = ref(false)
const loggingOut = ref(false)
const sidebarRef = ref<HTMLElement | null>(null)
const hamburgerRef = ref<HTMLButtonElement | null>(null)

const mobileMedia = window.matchMedia(MOBILE_QUERY)
const isMobile = ref(mobileMedia.matches)
let drawerOpener: HTMLElement | null = null
let hasScrollLock = false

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

function isElementVisible(el: HTMLElement): boolean {
  if (!el.isConnected || el.closest('[inert]')) return false
  const style = window.getComputedStyle(el)
  if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse') return false
  return el.getClientRects().length > 0
}

function getSidebarFocusables(): HTMLElement[] {
  const sidebar = sidebarRef.value
  if (!sidebar) return []
  return Array.from(sidebar.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (el) => el.tabIndex >= 0 && isElementVisible(el),
  )
}

/** 是否有打开的 Modal（含退场前的瞬间）接管键盘；此时抽屉让出 Esc/Tab。 */
function isModalLayerActive(): boolean {
  return document.querySelector('.modal-backdrop:not([inert])') !== null
}

function focusDrawerInitial(): void {
  const sidebar = sidebarRef.value
  if (!sidebar || !drawerOpen.value || !isMobile.value) return
  const target =
    sidebar.querySelector<HTMLElement>('.nav-item') ??
    sidebar.querySelector<HTMLElement>('.sidebar-close') ??
    sidebar
  target.focus({ preventScroll: true })
}

/** 抽屉关闭后归还焦点到汉堡按钮，避免焦点遗留在已 inert 的侧栏或丢到 body。 */
function restoreDrawerFocus(): void {
  const opener = drawerOpener
  drawerOpener = null
  if (!isMobile.value) return
  const active = document.activeElement
  const activeInSidebar = active instanceof Node && sidebarRef.value?.contains(active) === true
  const focusLost =
    !(active instanceof HTMLElement) || active === document.body || active === document.documentElement
  if (!activeInSidebar && !focusLost) return
  const hamburger = hamburgerRef.value
  if (hamburger && isElementVisible(hamburger)) {
    hamburger.focus({ preventScroll: true })
    return
  }
  if (opener && isElementVisible(opener)) opener.focus({ preventScroll: true })
}

function openDrawer(): void {
  if (!isMobile.value || drawerOpen.value) return
  const active = document.activeElement
  drawerOpener = active instanceof HTMLElement ? active : null
  drawerOpen.value = true
}

function closeDrawer(): void {
  if (!drawerOpen.value) return
  drawerOpen.value = false
}

function handleMediaChange(event: MediaQueryListEvent): void {
  isMobile.value = event.matches
  if (!event.matches && drawerOpen.value) {
    // 切回桌面布局时强制收起抽屉，恢复 app-body 的滚动与可交互状态。
    drawerOpen.value = false
  }
}

function onWindowKeydown(event: KeyboardEvent): void {
  if (!isMobile.value || !drawerOpen.value) return
  if (event.defaultPrevented || event.isComposing) return
  const target = event.target
  if (target instanceof Element && target.closest('.modal-backdrop')) return
  if (isModalLayerActive()) return
  if (event.key === 'Escape') {
    event.preventDefault()
    closeDrawer()
    return
  }
  if (event.key !== 'Tab' || event.altKey || event.ctrlKey || event.metaKey) return
  const sidebar = sidebarRef.value
  if (!sidebar) return
  const focusables = getSidebarFocusables()
  if (focusables.length === 0) {
    event.preventDefault()
    sidebar.focus({ preventScroll: true })
    return
  }
  const active = document.activeElement
  const index = active instanceof HTMLElement ? focusables.indexOf(active) : -1
  if (index === -1) {
    event.preventDefault()
    focusables[event.shiftKey ? focusables.length - 1 : 0].focus({ preventScroll: true })
    return
  }
  if (event.shiftKey && index === 0) {
    event.preventDefault()
    focusables[focusables.length - 1].focus({ preventScroll: true })
  } else if (!event.shiftKey && index === focusables.length - 1) {
    event.preventDefault()
    focusables[0].focus({ preventScroll: true })
  }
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

watch(
  drawerOpen,
  (open, wasOpen) => {
    if (open) {
      if (!hasScrollLock) {
        lockBodyScroll()
        hasScrollLock = true
      }
      focusDrawerInitial()
    } else if (wasOpen) {
      if (hasScrollLock) {
        unlockBodyScroll()
        hasScrollLock = false
      }
      restoreDrawerFocus()
    }
  },
  { flush: 'post' },
)

onMounted(() => {
  mobileMedia.addEventListener('change', handleMediaChange)
  window.addEventListener('keydown', onWindowKeydown)
})

onBeforeUnmount(() => {
  mobileMedia.removeEventListener('change', handleMediaChange)
  window.removeEventListener('keydown', onWindowKeydown)
  if (hasScrollLock) {
    unlockBodyScroll()
    hasScrollLock = false
  }
})
</script>

<template>
  <div class="app-frame">
    <div v-if="drawerOpen" class="drawer-scrim" aria-hidden="true" @click="closeDrawer"></div>
    <aside
      id="app-sidebar"
      ref="sidebarRef"
      class="sidebar"
      :class="{ 'is-open': drawerOpen }"
      :inert="isMobile && !drawerOpen"
      aria-label="侧栏"
      tabindex="-1"
    >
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
        <button
          class="icon-btn sidebar-close"
          type="button"
          aria-label="关闭菜单"
          title="关闭菜单"
          @click="closeDrawer"
        >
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

    <div class="app-body" :inert="isMobile && drawerOpen">
      <header class="mobile-topbar">
        <button
          ref="hamburgerRef"
          class="icon-btn"
          type="button"
          aria-label="打开菜单"
          title="打开菜单"
          aria-controls="app-sidebar"
          :aria-expanded="drawerOpen ? 'true' : 'false'"
          @click="openDrawer"
        >
          <AppIcon name="menu" :size="22" />
        </button>
        <span class="mobile-title" aria-live="polite">{{ pageTitle() }}</span>
        <span class="avatar avatar-sm" aria-hidden="true">{{ initialOf(auth.user?.display_name ?? '') }}</span>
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
