<script lang="ts">
interface ModalStackEntry {
  id: number
  backdrop: HTMLElement | null
  panel: HTMLElement | null
  opener: HTMLElement | null
}

interface BodyScrollLockState {
  count: number
  previousOverflow: string
}

// 所有 Modal 实例共享同一份栈：只有栈顶对话框响应 Esc/Tab 并保持可交互。
const modalStack: ModalStackEntry[] = []
let nextModalId = 0
let appBackgroundSnapshot: { element: HTMLElement; inert: boolean }[] | null = null
let recentTopClose: { opener: HTMLElement | null } | null = null
let recentTopCloseToken = 0

/** 记住刚关闭的栈顶弹窗的页面级触发元素，供同一轮更新里接替打开的新弹窗继承。 */
function rememberTopClose(opener: HTMLElement | null): void {
  const pageOpener = opener && opener.isConnected && !opener.closest('.modal-backdrop') ? opener : null
  recentTopClose = { opener: pageOpener }
  const token = ++recentTopCloseToken
  queueMicrotask(() => {
    if (token === recentTopCloseToken) recentTopClose = null
  })
}

function getTopModalEntry(): ModalStackEntry | undefined {
  return modalStack[modalStack.length - 1]
}

/**
 * 与 AppShell.vue 共用同一把引用计数滚动锁（挂在 window 上的同一注册表），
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

/**
 * 同步叠层状态：只有栈顶对话框可交互，其余已打开的对话框遮罩设为 inert；
 * 只要还有对话框打开，就把 #app 下除 Toast 通知外的内容设为 inert，
 * 既防止焦点和辅助技术进入背景页面，也让弹窗打开期间的消息通知仍可被朗读和点击。
 */
function syncModalLayerState(): void {
  const top = getTopModalEntry()
  for (const entry of modalStack) {
    if (entry.backdrop) entry.backdrop.inert = entry !== top
  }
  if (modalStack.length > 0) {
    if (!appBackgroundSnapshot) {
      const app = document.getElementById('app')
      if (app) {
        appBackgroundSnapshot = []
        for (const child of Array.from(app.children)) {
          if (!(child instanceof HTMLElement) || child.classList.contains('toast-host')) continue
          appBackgroundSnapshot.push({ element: child, inert: child.inert })
          child.inert = true
        }
      }
    }
  } else if (appBackgroundSnapshot) {
    for (const snapshot of appBackgroundSnapshot) snapshot.element.inert = snapshot.inert
    appBackgroundSnapshot = null
  }
}
</script>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import AppIcon from './AppIcon.vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    eyebrow?: string
    width?: string
    closeOnBackdrop?: boolean
  }>(),
  { eyebrow: '', width: '580px', closeOnBackdrop: true },
)

const emit = defineEmits<{ close: [] }>()

const titleId = useId()
const modalId = ++nextModalId
const backdropRef = ref<HTMLElement | null>(null)
const panelRef = ref<HTMLElement | null>(null)
let isActive = false
let hasScrollLock = false
let pendingOpener: HTMLElement | null = null

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'area[href]',
  'button',
  'input:not([type="hidden"])',
  'select',
  'textarea',
  'iframe',
  'object',
  'embed',
  'summary',
  'audio[controls]',
  'video[controls]',
  '[contenteditable]:not([contenteditable="false"])',
  '[tabindex]',
].join(',')

function isFocusable(el: HTMLElement): boolean {
  if (!el.isConnected || el.tabIndex < 0) return false
  if (el.matches(':disabled')) return false
  if (el.closest('[inert]')) return false
  if (el.closest('[aria-hidden="true"]')) return false
  const style = window.getComputedStyle(el)
  if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse') return false
  return el.getClientRects().length > 0
}

function getFocusable(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(isFocusable)
}

function isRestorable(el: HTMLElement | null): el is HTMLElement {
  if (!el || !el.isConnected) return false
  if (el.closest('[inert]')) return false
  const style = window.getComputedStyle(el)
  if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse') return false
  return true
}

function captureOpener(): HTMLElement | null {
  const active = document.activeElement
  if (!(active instanceof HTMLElement)) return null
  if (active === document.body || active === document.documentElement) return null
  if (panelRef.value?.contains(active)) return null
  return active
}

/** 打开时优先聚焦 autofocus 元素，其次对话框内首个可聚焦控件，最后回退到对话框容器。 */
function focusInitial(): void {
  const panel = panelRef.value
  if (!panel) return
  const preferred = panel.querySelector<HTMLElement>('[autofocus], [data-autofocus]')
  if (preferred && isFocusable(preferred)) {
    preferred.focus({ preventScroll: true })
    return
  }
  const target = getFocusable(panel)[0] ?? panel
  target.focus({ preventScroll: true })
}

/** 关闭时归还焦点；若原触发元素已不可聚焦（被移除、禁用或仍处于 inert 中），退回到外层对话框。 */
function restoreFocus(preferred: HTMLElement | null): void {
  if (isRestorable(preferred)) {
    preferred.focus({ preventScroll: true })
    if (document.activeElement === preferred) return
  }
  const topPanel = getTopModalEntry()?.panel
  if (!topPanel) return
  const target = getFocusable(topPanel)[0] ?? topPanel
  target.focus({ preventScroll: true })
}

function activate(): void {
  if (isActive) return
  isActive = true
  let entryOpener = pendingOpener ?? captureOpener()
  pendingOpener = null
  const openerBackdrop = entryOpener?.closest<HTMLElement>('.modal-backdrop') ?? null
  const openerFromClosingModal =
    openerBackdrop !== null && !modalStack.some((entry) => entry.backdrop === openerBackdrop)
  if (openerFromClosingModal || (entryOpener === null && recentTopClose)) {
    // 同一轮更新里旧弹窗关闭、新弹窗立刻打开（例如创建账号成功后切到初始密码卡片）：
    // 触发元素位于正在退场的旧弹窗里或已丢失，继承旧弹窗打开前的页面触发元素。
    const fallback = recentTopClose?.opener ?? null
    entryOpener = fallback && fallback.isConnected ? fallback : null
    recentTopClose = null
  }
  if (!hasScrollLock) {
    lockBodyScroll()
    hasScrollLock = true
  }
  modalStack.push({
    id: modalId,
    backdrop: backdropRef.value,
    panel: panelRef.value,
    opener: entryOpener,
  })
  syncModalLayerState()
  focusInitial()
}

function deactivate(): void {
  if (!isActive) return
  isActive = false
  pendingOpener = null
  const index = modalStack.findIndex((entry) => entry.id === modalId)
  const entry = index >= 0 ? modalStack[index] : null
  if (index >= 0) modalStack.splice(index, 1)
  const wasTop = entry === null || index === modalStack.length
  // 关闭动画期间元素仍留在 DOM：禁用它，避免焦点或点击落回正在退场的对话框。
  const leavingBackdrop = entry?.backdrop ?? backdropRef.value
  if (leavingBackdrop) leavingBackdrop.inert = true
  if (hasScrollLock) {
    unlockBodyScroll()
    hasScrollLock = false
  }
  syncModalLayerState()
  const previousOpener = entry?.opener ?? null
  if (!wasTop) {
    // 非栈顶弹窗退场时不动当前焦点；若栈顶弹窗的触发元素位于本弹窗内，把焦点归还目标转交给栈顶弹窗。
    const top = getTopModalEntry()
    if (top && entry?.backdrop && (top.opener === null || entry.backdrop.contains(top.opener))) {
      top.opener = previousOpener
    }
    return
  }
  restoreFocus(previousOpener)
  rememberTopClose(previousOpener)
}

function onKeydown(event: KeyboardEvent): void {
  if (!props.open || !isActive) return
  if (getTopModalEntry()?.id !== modalId) return
  if (event.defaultPrevented || event.isComposing) return
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('close')
    return
  }
  if (event.key !== 'Tab' || event.altKey || event.ctrlKey || event.metaKey) return
  const panel = panelRef.value
  if (!panel) return
  const focusables = getFocusable(panel)
  if (focusables.length === 0) {
    event.preventDefault()
    panel.focus({ preventScroll: true })
    return
  }
  const activeEl = document.activeElement
  const index = activeEl instanceof HTMLElement ? focusables.indexOf(activeEl) : -1
  if (index === -1) {
    event.preventDefault()
    const target = focusables[event.shiftKey ? focusables.length - 1 : 0]
    target.focus({ preventScroll: true })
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

function onBackdrop(event: MouseEvent): void {
  if (getTopModalEntry()?.id !== modalId) return
  if (!props.closeOnBackdrop) {
    // 不允许遮罩关闭时，避免点遮罩把对话框内的焦点丢到 body。
    event.preventDefault()
    return
  }
  emit('close')
}

// 渲染前记录触发元素，避免对话框内 autofocus 抢先改变 activeElement。
watch(
  () => props.open,
  (open, wasOpen) => {
    if (open && !wasOpen) pendingOpener = captureOpener()
  },
  { flush: 'pre' },
)

watch(
  () => props.open,
  (open, wasOpen) => {
    if (open) activate()
    else if (wasOpen) deactivate()
  },
  { flush: 'post' },
)

if (props.open) pendingOpener = captureOpener()

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  if (props.open) activate()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  deactivate()
})
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="open" ref="backdropRef" class="modal-backdrop" role="presentation" @mousedown.self="onBackdrop">
        <section
          ref="panelRef"
          class="modal-panel"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          :aria-labelledby="titleId"
          tabindex="-1"
          :style="{ maxWidth: width }"
        >
          <header class="modal-head">
            <div>
              <p v-if="eyebrow" class="eyebrow">{{ eyebrow }}</p>
              <h2 :id="titleId">{{ title }}</h2>
            </div>
            <button class="icon-btn" type="button" aria-label="关闭" @click="emit('close')">
              <AppIcon name="close" :size="19" />
            </button>
          </header>
          <div class="modal-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="modal-foot">
            <slot name="footer" />
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal-panel:focus {
  outline: none;
}

.modal-panel:focus-visible {
  outline: 2px solid var(--green, #1b4d3d);
  outline-offset: 3px;
}
</style>
