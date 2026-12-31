import { reactive } from 'vue'
import { api, getToken, setToken } from './api'
import type { User } from './types'

interface AuthPayload {
  access_token?: string
  token?: string
  token_type?: string
  expires_in?: number
  user: User
}

interface MePayload {
  user: User
}

export const auth = reactive({
  user: null as User | null,
  ready: false,
  loginNotice: '',
})

export async function bootstrapAuth(): Promise<void> {
  if (!getToken()) {
    auth.ready = true
    return
  }
  try {
    const payload = await api.get<MePayload>('/auth/me')
    auth.user = payload.user
  } catch {
    setToken('')
    auth.user = null
  } finally {
    auth.ready = true
  }
}

export async function login(username: string, password: string): Promise<User> {
  const payload = await api.post<AuthPayload>(
    '/auth/login',
    { username, password },
    { auth: false, skipAuthExpired: true },
  )
  setToken(payload.access_token || payload.token || '')
  auth.user = payload.user
  auth.loginNotice = ''
  return payload.user
}

export async function changePassword(oldPassword: string, newPassword: string): Promise<User> {
  const payload = await api.post<AuthPayload>('/auth/change-password', {
    old_password: oldPassword,
    new_password: newPassword,
  })
  setToken(payload.access_token || payload.token || '')
  auth.user = payload.user
  return payload.user
}

export async function refreshMe(): Promise<User | null> {
  if (!getToken()) {
    auth.user = null
    return null
  }
  try {
    const payload = await api.get<MePayload>('/auth/me')
    auth.user = payload.user
    return auth.user
  } catch {
    setToken('')
    auth.user = null
    return null
  }
}

export async function logout(): Promise<void> {
  try {
    await api.post('/auth/logout', undefined, { skipAuthExpired: true })
  } catch {
    /* 即使服务端会话已过期也清理本地登录态 */
  } finally {
    setToken('')
    auth.user = null
  }
}

export function isAdmin(): boolean {
  return auth.user?.role === 'admin'
}

if (typeof window !== 'undefined') {
  window.addEventListener('auth-expired', () => {
    if (!auth.user && !getToken()) return
    setToken('')
    auth.user = null
    auth.loginNotice = '登录已失效，请重新登录后继续。'
  })
}
