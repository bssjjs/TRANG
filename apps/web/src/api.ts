export class ApiError extends Error {
  status: number
  code: string
  hint: string
  details: unknown

  constructor(message: string, options: { status?: number; code?: string; hint?: string; details?: unknown } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = options.status ?? 0
    this.code = options.code ?? ''
    this.hint = options.hint ?? ''
    this.details = options.details
  }
}

const TOKEN_KEY = 'odp.token'

export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

export function setToken(token: string): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* 浏览器禁用存储时仅保留内存态，由调用方处理 */
  }
}

interface RequestOptions {
  auth?: boolean
  skipAuthExpired?: boolean
  signal?: AbortSignal | null
  headers?: HeadersInit
}

let expiredEventPending = false

function notifyExpired(): void {
  if (expiredEventPending) return
  expiredEventPending = true
  window.dispatchEvent(new CustomEvent('auth-expired'))
  window.setTimeout(() => {
    expiredEventPending = false
  }, 800)
}

function normalizePath(path: string): string {
  if (path.startsWith('/api/') || path === '/api') return path
  return `/api${path.startsWith('/') ? '' : '/'}${path}`
}

async function parseError(response: Response): Promise<ApiError> {
  let message = `请求失败（${response.status}）`
  let code = ''
  let hint = ''
  let details: unknown = undefined
  const contentType = response.headers.get('Content-Type') || ''
  try {
    if (contentType.includes('application/json')) {
      const body = (await response.json()) as Record<string, unknown>
      const detail = body.detail
      if (typeof detail === 'string') {
        message = detail
      } else if (Array.isArray(detail)) {
        const first = detail[0] as Record<string, unknown> | undefined
        const field = Array.isArray(first?.loc) ? first.loc.filter((part) => part !== 'body').join('.') : ''
        const reason = typeof first?.msg === 'string' ? first.msg : ''
        if (reason) message = `提交内容格式不正确${field ? `（${field}）` : ''}：${reason}`
        details = detail
      } else if (detail && typeof detail === 'object') {
        const record = detail as Record<string, unknown>
        message = String(record.message || record.detail || message)
        hint = String(record.hint || '')
        code = String(record.code || body.code || '')
        details = record.details ?? body.details
      } else {
        message = String(body.message || body.hint || message)
      }
      code = code || String(body.code || '')
      hint = hint || String(body.hint || '')
      if (details === undefined) details = body.details
    } else {
      const text = await response.text()
      if (text && text.length < 300 && !text.startsWith('<')) message = text
    }
  } catch {
    /* 保留默认提示 */
  }
  if (!hint && response.status === 401) hint = '登录状态可能已失效，请重新登录'
  return new ApiError(message, { status: response.status, code, hint, details })
}

async function rawRequest(path: string, init: RequestInit & RequestOptions = {}): Promise<Response> {
  const { auth = true, skipAuthExpired = false, headers, ...rest } = init
  const requestHeaders = new Headers(headers)
  if (auth) {
    const token = getToken()
    if (token) requestHeaders.set('Authorization', `Bearer ${token}`)
  }
  let response: Response
  try {
    response = await fetch(normalizePath(path), { ...rest, headers: requestHeaders })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('无法连接到后端服务', {
      status: 0,
      hint: '请确认后端服务已启动，并检查网络连接',
    })
  }
  if (response.status === 401 && auth && !skipAuthExpired) {
    notifyExpired()
  }
  return response
}

async function request<T>(path: string, init: RequestInit & RequestOptions = {}): Promise<T> {
  const response = await rawRequest(path, init)
  if (!response.ok) throw await parseError(response)
  if (response.status === 204) return undefined as T
  const contentType = response.headers.get('Content-Type') || ''
  const mediaType = contentType.split(';')[0]?.trim().toLowerCase() || ''
  if (mediaType !== 'application/json' && !mediaType.endsWith('+json')) {
    throw new ApiError('服务返回了非 JSON 响应', {
      status: response.status,
      code: 'invalid_response',
      hint: contentType
        ? `响应 Content-Type 为 ${contentType}，不是 application/json；请确认后端服务已启动且接口地址正确`
        : '响应缺少 application/json 类型的 Content-Type；请确认后端服务已启动且接口地址正确',
    })
  }
  try {
    return (await response.json()) as T
  } catch {
    throw new ApiError('服务返回的 JSON 响应无法解析', {
      status: response.status,
      code: 'invalid_json',
      hint: '响应内容可能为空、被截断或不是合法 JSON；请稍后重试或检查后端日志',
    })
  }
}

function isFormData(body: unknown): body is FormData {
  return typeof FormData !== 'undefined' && body instanceof FormData
}

function bodyInit(body: unknown): RequestInit {
  if (body === undefined) return {}
  if (isFormData(body) || body instanceof Blob) return { body }
  return {
    body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json' },
  }
}

export const api = {
  get<T>(path: string, options: RequestOptions = {}): Promise<T> {
    return request<T>(path, { ...options, method: 'GET' })
  },
  post<T>(path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return request<T>(path, { ...options, method: 'POST', ...bodyInit(body) })
  },
  patch<T>(path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return request<T>(path, { ...options, method: 'PATCH', ...bodyInit(body) })
  },
  put<T>(path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return request<T>(path, { ...options, method: 'PUT', ...bodyInit(body) })
  },
  delete<T>(path: string, options: RequestOptions = {}): Promise<T> {
    return request<T>(path, { ...options, method: 'DELETE' })
  },
  async blob(path: string, options: RequestOptions = {}): Promise<Blob> {
    const response = await rawRequest(path, { ...options, method: 'GET' })
    if (!response.ok) throw await parseError(response)
    return response.blob()
  },
  async download(path: string, fallbackName = 'download', options: RequestOptions = {}): Promise<void> {
    const response = await rawRequest(path, { ...options, method: 'GET' })
    if (!response.ok) throw await parseError(response)
    const blob = await response.blob()
    let filename = fallbackName
    const disposition = response.headers.get('Content-Disposition') || ''
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i)
    const plainMatch = disposition.match(/filename="?([^";]+)"?/i)
    if (utf8Match && utf8Match[1]) {
      try {
        filename = decodeURIComponent(utf8Match[1])
      } catch {
        filename = utf8Match[1]
      }
    } else if (plainMatch && plainMatch[1]) {
      filename = plainMatch[1]
    }
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.rel = 'noopener'
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 4000)
  },
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message
  }
  if (error instanceof Error) return error.message
  if (typeof error === 'string') return error
  return '操作失败，请稍后重试'
}

export function errorHint(error: unknown): string {
  if (error instanceof ApiError && error.hint && error.hint !== error.message) return error.hint
  return ''
}

export function errorDetails<T>(error: unknown): T | null {
  return error instanceof ApiError ? (error.details as T | null) : null
}
