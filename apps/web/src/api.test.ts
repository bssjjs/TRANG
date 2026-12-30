import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, errorHint, setToken } from './api'

const fetchMock = vi.fn()

function jsonResponse(body: unknown, status = 200, contentType = 'application/json'): Response {
  return new Response(body === null || body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': contentType },
  })
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  localStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('api JSON 响应解析', () => {
  it('解析 application/json 响应并附带认证头', async () => {
    setToken('token-1')
    fetchMock.mockResolvedValue(jsonResponse({ ok: true, total: 2 }))

    await expect(api.get<{ ok: boolean; total: number }>('/health')).resolves.toEqual({ ok: true, total: 2 })

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/health')
    expect(init.method).toBe('GET')
    expect((init.headers as Headers).get('Authorization')).toBe('Bearer token-1')
  })

  it('接受带 charset 的 JSON 与 +json 媒体类型', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ a: 1 }, 200, 'application/json; charset=utf-8'))
    await expect(api.get<{ a: number }>('/charset')).resolves.toEqual({ a: 1 })

    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: 'ok' }, 200, 'application/problem+json'))
    await expect(api.get<{ detail: string }>('/problem')).resolves.toEqual({ detail: 'ok' })
  })

  it('204 空响应返回 undefined，且不按 JSON 解析', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204, headers: { 'Content-Type': 'text/html' } }))

    await expect(api.delete('/assignments/1')).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('非 JSON 的 2xx 响应抛出明确的 ApiError，而不是原样返回文本', async () => {
    fetchMock.mockResolvedValue(
      new Response('<html><body>登录页</body></html>', {
        status: 200,
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      }),
    )

    let caught: unknown
    try {
      await api.get('/page')
      throw new Error('应当抛出 ApiError')
    } catch (error) {
      caught = error
    }
    expect(caught).toBeInstanceOf(ApiError)
    const apiError = caught as ApiError
    expect(apiError.status).toBe(200)
    expect(apiError.code).toBe('invalid_response')
    expect(apiError.message).toContain('非 JSON')
    expect(errorHint(apiError)).toContain('text/html')
  })

  it('text/plain 包裹 JSON 的 2xx 响应同样视为非 JSON 响应', async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'text/plain; charset=utf-8' },
      }),
    )

    await expect(api.get('/text')).rejects.toMatchObject({
      name: 'ApiError',
      status: 200,
      code: 'invalid_response',
    })
  })

  it('声明为 JSON 但正文不是合法 JSON 时抛出明确的 ApiError', async () => {
    fetchMock.mockResolvedValue(
      new Response('{"items": [', { status: 200, headers: { 'Content-Type': 'application/json' } }),
    )

    let caught: unknown
    try {
      await api.get('/broken')
      throw new Error('应当抛出 ApiError')
    } catch (error) {
      caught = error
    }
    expect(caught).toBeInstanceOf(ApiError)
    const apiError = caught as ApiError
    expect(apiError.status).toBe(200)
    expect(apiError.code).toBe('invalid_json')
    expect(apiError.message).toContain('JSON')
    expect(errorHint(apiError)).not.toBe('')
  })

  it('blob 接口保留二进制响应能力', async () => {
    const bytes = new Uint8Array([137, 80, 78, 71, 1, 2, 3, 4])
    fetchMock.mockResolvedValue(
      new Response(bytes, {
        status: 200,
        headers: { 'Content-Type': 'image/png' },
      }),
    )

    const blob = await api.blob('/recognitions/1/media/original')
    expect(blob).toBeInstanceOf(Blob)
    expect(blob.type).toBe('image/png')
    expect(blob.size).toBe(8)
  })

  it('非 JSON 的错误响应仍按文本提取错误信息', async () => {
    fetchMock.mockResolvedValue(
      new Response('自定义错误文本', { status: 400, headers: { 'Content-Type': 'text/plain' } }),
    )

    await expect(api.get('/bad')).rejects.toMatchObject({
      name: 'ApiError',
      status: 400,
      message: '自定义错误文本',
    })
  })
})
