import { getCurrentScope, onScopeDispose, reactive } from 'vue'

export type QueryValue = string | number | boolean | null | undefined

export interface AppRoute {
  path: string
  query: Record<string, string>
}

export type RouteLeaveGuard = (to: AppRoute, from: AppRoute) => boolean | Promise<boolean>

export const route = reactive<AppRoute>({
  path: '/',
  query: {},
})

const HISTORY_INDEX_KEY = '__odpRouteIndex'
const leaveGuards = new Set<RouteLeaveGuard>()

interface PendingLeave {
  mode: 'navigate' | 'traversal'
  targetHash: string
  targetRoute: AppRoute
  targetIndex: number
  fromHash: string
  fromIndex: number
  replace: boolean
}

let currentIndex = 0
let activeHash = ''
let traversalBypass = 0
let pendingLeave: PendingLeave | null = null

function decodePart(value: string): string {
  try {
    return decodeURIComponent(value)
  } catch {
    return value
  }
}

export function parseHash(hash: string): AppRoute {
  let raw = hash || ''
  if (raw.startsWith('#')) raw = raw.slice(1)
  if (raw.startsWith('!')) raw = raw.slice(1)
  if (!raw) return { path: '/', query: {} }
  if (!raw.startsWith('/')) raw = `/${raw}`
  const [pathPart, queryPart = ''] = raw.split('?', 2)
  const query: Record<string, string> = {}
  if (queryPart) {
    for (const pair of queryPart.split('&')) {
      if (!pair) continue
      const [key, value = ''] = pair.split('=', 2)
      query[decodePart(key)] = decodePart(value)
    }
  }
  let path = pathPart.replace(/\/{2,}/g, '/')
  if (path.length > 1 && path.endsWith('/')) path = path.slice(0, -1)
  return { path, query }
}

export function buildHash(path: string, query: Record<string, QueryValue> = {}): string {
  const parts: string[] = []
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue
    parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
  }
  return `#${path}${parts.length ? `?${parts.join('&')}` : ''}`
}

function cloneRoute(source: AppRoute): AppRoute {
  return { path: source.path, query: { ...source.query } }
}

function readHistoryIndex(state: unknown): number | null {
  if (!state || typeof state !== 'object') return null
  const value = (state as Record<string, unknown>)[HISTORY_INDEX_KEY]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function writeHistoryIndex(index: number, hash?: string): void {
  const state = window.history.state
  const base: Record<string, unknown> = state && typeof state === 'object' ? { ...(state as Record<string, unknown>) } : {}
  base[HISTORY_INDEX_KEY] = index
  if (hash === undefined) {
    window.history.replaceState(base, '')
  } else {
    window.history.replaceState(base, '', `${window.location.pathname}${window.location.search}${hash}`)
  }
}

function syncRoute(): void {
  const parsed = parseHash(window.location.hash)
  activeHash = window.location.hash
  route.path = parsed.path
  route.query = parsed.query
}

async function runLeaveGuards(to: AppRoute, from: AppRoute): Promise<boolean> {
  for (const guard of [...leaveGuards]) {
    try {
      const allowed = await guard(cloneRoute(to), cloneRoute(from))
      if (allowed === false) return false
    } catch {
      return false
    }
  }
  return true
}

function commitHash(nextHash: string, replace: boolean): void {
  const url = `${window.location.pathname}${window.location.search}${nextHash}`
  if (replace) {
    window.history.replaceState({ [HISTORY_INDEX_KEY]: currentIndex }, '', url)
  } else {
    currentIndex += 1
    window.history.pushState({ [HISTORY_INDEX_KEY]: currentIndex }, '', url)
  }
  syncRoute()
}

function restoreTraversal(fromIndex: number, fromHash: string, currentHistoryIndex: number | null): void {
  const current = currentHistoryIndex ?? fromIndex
  if (current !== fromIndex) {
    traversalBypass += 1
    window.history.go(fromIndex - current)
    return
  }
  writeHistoryIndex(fromIndex, fromHash)
  currentIndex = fromIndex
  syncRoute()
}

function settleTraversal(pending: PendingLeave, allowed: boolean): void {
  const historyIndex = readHistoryIndex(window.history.state)
  if (!allowed) {
    restoreTraversal(pending.fromIndex, pending.fromHash, historyIndex ?? pending.targetIndex)
    return
  }
  if (window.location.hash === pending.targetHash) {
    currentIndex = historyIndex ?? pending.targetIndex
    if (historyIndex === null) writeHistoryIndex(currentIndex)
    syncRoute()
    return
  }
  // 等待确认期间已回到原地址（例如用户再次操作了历史记录），直接导航到目标。
  currentIndex = pending.fromIndex
  commitHash(pending.targetHash, false)
}

function handleHashChange(): void {
  const historyIndex = readHistoryIndex(window.history.state)
  if (traversalBypass > 0) {
    traversalBypass -= 1
    currentIndex = historyIndex ?? currentIndex
    syncRoute()
    return
  }
  const fromHash = activeHash
  const fromIndex = currentIndex
  const targetHash = window.location.hash
  if (pendingLeave) {
    // 确认框打开期间历史位置又被改动：先退回原位置，保持待确认的导航不丢失。
    const current = historyIndex ?? pendingLeave.targetIndex
    if (current !== pendingLeave.fromIndex) {
      traversalBypass += 1
      window.history.go(pendingLeave.fromIndex - current)
    } else {
      syncRoute()
    }
    return
  }
  if (targetHash === fromHash) {
    currentIndex = historyIndex ?? fromIndex
    if (historyIndex === null) writeHistoryIndex(currentIndex)
    syncRoute()
    return
  }
  const targetRoute = parseHash(targetHash)
  const targetIndex = historyIndex ?? fromIndex + 1
  if (leaveGuards.size === 0) {
    currentIndex = targetIndex
    if (historyIndex === null) writeHistoryIndex(targetIndex)
    syncRoute()
    return
  }
  const pending: PendingLeave = {
    mode: 'traversal',
    targetHash,
    targetRoute,
    targetIndex,
    fromHash,
    fromIndex,
    replace: false,
  }
  pendingLeave = pending
  void runLeaveGuards(targetRoute, route).then((allowed) => {
    if (pendingLeave !== pending) return
    pendingLeave = null
    settleTraversal(pending, allowed)
  })
}

export function onBeforeRouteLeave(guard: RouteLeaveGuard): () => void {
  leaveGuards.add(guard)
  const stop = (): void => {
    leaveGuards.delete(guard)
  }
  if (getCurrentScope()) onScopeDispose(stop)
  return stop
}

export function navigate(path: string, query: Record<string, QueryValue> = {}, options: { replace?: boolean } = {}): void {
  const next = buildHash(path, query)
  if (window.location.hash === next) {
    syncRoute()
    return
  }
  if (pendingLeave) return
  const replace = options.replace === true
  if (leaveGuards.size === 0) {
    commitHash(next, replace)
    return
  }
  const from = cloneRoute(route)
  const targetRoute = parseHash(next)
  const pending: PendingLeave = {
    mode: 'navigate',
    targetHash: next,
    targetRoute,
    targetIndex: replace ? currentIndex : currentIndex + 1,
    fromHash: activeHash,
    fromIndex: currentIndex,
    replace,
  }
  pendingLeave = pending
  void runLeaveGuards(targetRoute, from).then((allowed) => {
    if (pendingLeave !== pending) return
    pendingLeave = null
    if (!allowed) return
    commitHash(pending.targetHash, pending.replace)
  })
}

export function initRouter(): () => void {
  if (readHistoryIndex(window.history.state) === null) writeHistoryIndex(0)
  currentIndex = readHistoryIndex(window.history.state) ?? 0
  syncRoute()
  window.addEventListener('hashchange', handleHashChange)
  let disposed = false
  return () => {
    if (disposed) return
    disposed = true
    window.removeEventListener('hashchange', handleHashChange)
    pendingLeave = null
  }
}

export function recognitionPath(id: number | string): string {
  return `/recognitions/${id}`
}

export function assignmentPath(id: number | string): string {
  return `/assignments/${id}`
}
