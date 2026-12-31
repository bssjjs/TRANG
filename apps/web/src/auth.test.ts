import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api, getToken, setToken } from './api'
import { auth, bootstrapAuth, changePassword, isAdmin, login, logout } from './auth'
import type { User } from './types'

const fetchMock = vi.fn()

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const admin: User = {
  id: 1,
  username: 'admin',
  display_name: '管理员',
  role: 'admin',
  must_change_password: false,
  is_active: true,
  created_at: '2026-01-01T00:00:00',
  last_login_at: null,
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  localStorage.clear()
  auth.user = null
  auth.ready = false
  auth.loginNotice = ''
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
})

describe('认证状态', () => {
  it('login 调用 POST /api/auth/login {username,password}，兼容 access_token 并保存到 localStorage', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ access_token: 'jwt-1', token_type: 'bearer', user: admin }))

    const user = await login('admin', 'secret')

    expect(user.username).toBe('admin')
    expect(auth.user?.username).toBe('admin')
    expect(getToken()).toBe('jwt-1')
    expect(localStorage.getItem('odp.token')).toBe('jwt-1')
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/auth/login')
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body as string)).toEqual({ username: 'admin', password: 'secret' })
    expect((init.headers as Headers).get('Authorization')).toBeNull()
  })

  it('login 兼容只返回 token 字段的响应', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ token: 'jwt-2', user: admin }))
    await login('admin', 'secret')
    expect(getToken()).toBe('jwt-2')
  })

  it('bootstrapAuth 用 Bearer 调用 /api/auth/me 恢复用户', async () => {
    setToken('jwt-restore')
    fetchMock.mockResolvedValueOnce(jsonResponse({ user: admin }))

    await bootstrapAuth()

    expect(auth.ready).toBe(true)
    expect(auth.user?.username).toBe('admin')
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/auth/me')
    expect((init.headers as Headers).get('Authorization')).toBe('Bearer jwt-restore')
  })

  it('bootstrapAuth 在 me 失败时清理本地 token', async () => {
    setToken('expired-token')
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: '未登录' }, 401))

    await bootstrapAuth()

    expect(auth.ready).toBe(true)
    expect(auth.user).toBeNull()
    expect(getToken()).toBe('')
  })

  it('changePassword 调用 /api/auth/change-password 并更新 token 与用户', async () => {
    setToken('old-token')
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        access_token: 'new-token',
        user: { ...admin, must_change_password: false },
      }),
    )

    const user = await changePassword('old-pass', 'new-pass')

    expect(user.must_change_password).toBe(false)
    expect(getToken()).toBe('new-token')
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/auth/change-password')
    expect(JSON.parse(init.body as string)).toEqual({ old_password: 'old-pass', new_password: 'new-pass' })
    expect((init.headers as Headers).get('Authorization')).toBe('Bearer old-token')
  })

  it('logout 无论后端是否失败都会清理本地登录态', async () => {
    setToken('jwt-logout')
    auth.user = admin
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: '会话已过期' }, 401))

    await logout()

    expect(getToken()).toBe('')
    expect(auth.user).toBeNull()
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/auth/logout')
  })

  it('isAdmin 仅管理员返回 true', () => {
    auth.user = admin
    expect(isAdmin()).toBe(true)
    auth.user = { ...admin, role: 'teacher' }
    expect(isAdmin()).toBe(false)
    auth.user = null
    expect(isAdmin()).toBe(false)
  })

  it('收到 auth-expired 事件时清空登录态并给出重新登录提示', () => {
    setToken('jwt-expired')
    auth.user = admin
    auth.loginNotice = ''

    window.dispatchEvent(new CustomEvent('auth-expired'))

    expect(getToken()).toBe('')
    expect(auth.user).toBeNull()
    expect(auth.loginNotice).toContain('登录已失效')
    // 避免导入未使用的 api 被裁剪
    expect(typeof api.get).toBe('function')
  })
})
