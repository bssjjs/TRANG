import { reactive } from 'vue'

export type QueryValue = string | number | boolean | null | undefined

export interface AppRoute {
  path: string
  query: Record<string, string>
}

export const route = reactive<AppRoute>({
  path: '/',
  query: {},
})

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

function syncRoute(): void {
  const parsed = parseHash(window.location.hash)
  route.path = parsed.path
  route.query = parsed.query
}

export function navigate(path: string, query: Record<string, QueryValue> = {}, options: { replace?: boolean } = {}): void {
  const next = buildHash(path, query)
  if (window.location.hash === next) {
    syncRoute()
    return
  }
  if (options.replace) {
    const url = `${window.location.pathname}${window.location.search}${next}`
    window.history.replaceState(null, '', url)
    syncRoute()
  } else {
    window.location.hash = next
  }
}

export function initRouter(): () => void {
  syncRoute()
  window.addEventListener('hashchange', syncRoute)
  return () => window.removeEventListener('hashchange', syncRoute)
}

export function recognitionPath(id: number | string): string {
  return `/recognitions/${id}`
}

export function assignmentPath(id: number | string): string {
  return `/assignments/${id}`
}
