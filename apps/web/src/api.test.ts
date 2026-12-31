import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, errorHint, setToken } from './api'

const fetchMock = vi.fn()

function jsonResponse(body: unknown, status = 200, contentType = 'application/json'): Response {
  return new Response(body === null || body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': contentType },
  })
}

function lastCall(): { url: string; init: RequestInit; headers: Headers } {
  const [url, init] = fetchMock.mock.calls.at(-1) as [string, RequestInit]
  return { url, init, headers: init.headers as Headers }
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  localStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
  localStorage.clear()
})

describe('api JSON 响应解析', () => {
  it('解析 application/json 响应并附带认证头', async () => {
    setToken('token-1')
    fetchMock.mockResolvedValue(jsonResponse({ ok: true, total: 2 }))

    await expect(api.get<{ ok: boolean; total: number }>('/health')).resolves.toEqual({ ok: true, total: 2 })

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const { url, init, headers } = lastCall()
    expect(url).toBe('/api/health')
    expect(init.method).toBe('GET')
    expect(headers.get('Authorization')).toBe('Bearer token-1')
  })

  it('接受带 charset 的 JSON 与 +json 媒体类型', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ a: 1 }, 200, 'application/json; charset=utf-8'))
    await expect(api.get<{ a: number }>('/charset')).resolves.toEqual({ a: 1 })

    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: 'ok' }, 200, 'application/problem+json'))
    await expect(api.get<{ detail: string }>('/problem')).resolves.toEqual({ detail: 'ok' })
  })

  it('204 空响应返回 undefined，且不按 JSON 解析', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204, headers: { 'Content-Type': 'text/html' } }))

    await expect(api.delete('/recognitions/1')).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(lastCall().init.method).toBe('DELETE')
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

describe('api 上传、校对、设置与重置请求体', () => {
  it('上传识别使用 multipart 表单字段 file/title，带 Bearer 且不手写 Content-Type', async () => {
    setToken('upload-token')
    fetchMock.mockResolvedValue(jsonResponse({ id: 7 }))
    const form = new FormData()
    const file = new File(['fake-image-bytes'], 'lesson.png', { type: 'image/png' })
    form.append('file', file)
    form.append('title', '第一课')

    await api.post('/recognitions', form)

    const { url, init, headers } = lastCall()
    expect(url).toBe('/api/recognitions')
    expect(init.method).toBe('POST')
    expect(init.body).toBe(form)
    expect(init.body).toBeInstanceOf(FormData)
    const sent = init.body as FormData
    expect((sent.get('file') as File).name).toBe('lesson.png')
    expect((sent.get('file') as File).type).toBe('image/png')
    expect(sent.get('title')).toBe('第一课')
    expect(headers.get('Authorization')).toBe('Bearer upload-token')
    expect(headers.get('Content-Type')).toBeNull()
  })

  it('保存校对以 JSON PATCH 发送 token_edits 与标记字段', async () => {
    setToken('patch-token')
    fetchMock.mockResolvedValue(jsonResponse({ id: 7 }))
    const payload = {
      token_edits: [
        { index: 0, pinyin: 'ní', selected_char: '你' },
        { index: 2, text: '3' },
      ],
      title: '第一课',
      mark_proofread: true,
    }

    await api.patch('/recognitions/7', payload)

    const { url, init, headers } = lastCall()
    expect(url).toBe('/api/recognitions/7')
    expect(init.method).toBe('PATCH')
    expect(JSON.parse(init.body as string)).toEqual(payload)
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('Authorization')).toBe('Bearer patch-token')
  })

  it('系统设置 PUT 只发送数字字段，重置 POST 发送 confirm: true', async () => {
    setToken('admin-token')
    fetchMock.mockResolvedValueOnce(jsonResponse({ settings: { conf_threshold: 0.35 } }))
    await api.put('/system/settings', { conf_threshold: 0.35, max_detections: 200 })

    let call = lastCall()
    expect(call.url).toBe('/api/system/settings')
    expect(call.init.method).toBe('PUT')
    const settingsBody = JSON.parse(call.init.body as string) as Record<string, unknown>
    expect(settingsBody).toEqual({ conf_threshold: 0.35, max_detections: 200 })
    expect(typeof settingsBody.conf_threshold).toBe('number')
    expect(typeof settingsBody.max_detections).toBe('number')
    expect(call.headers.get('Content-Type')).toBe('application/json')
    expect(call.headers.get('Authorization')).toBe('Bearer admin-token')

    fetchMock.mockResolvedValueOnce(jsonResponse({ reset: true, cleared_recognitions: 2 }))
    await api.post('/system/reset', { confirm: true })

    call = lastCall()
    expect(call.url).toBe('/api/system/reset')
    expect(call.init.method).toBe('POST')
    expect(JSON.parse(call.init.body as string)).toEqual({ confirm: true })
    expect(call.headers.get('Authorization')).toBe('Bearer admin-token')
  })

  it('登录请求不附带旧 token', async () => {
    setToken('stale-token')
    fetchMock.mockResolvedValue(jsonResponse({ access_token: 'new-token', user: { id: 1, username: 'admin' } }))

    await api.post('/auth/login', { username: 'admin', password: 'pw' }, { auth: false, skipAuthExpired: true })

    const { url, init, headers } = lastCall()
    expect(url).toBe('/api/auth/login')
    expect(headers.get('Authorization')).toBeNull()
    expect(JSON.parse(init.body as string)).toEqual({ username: 'admin', password: 'pw' })
  })
})

describe('api 二进制加载与带 token 的导出下载', () => {
  it('blob 接口带 Authorization 加载受保护图片', async () => {
    setToken('media-token')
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

    const { url, init, headers } = lastCall()
    expect(url).toBe('/api/recognitions/1/media/original')
    expect(init.method).toBe('GET')
    expect(headers.get('Authorization')).toBe('Bearer media-token')
  })

  it('download 通过 fetch Blob 触发下载，使用 Content-Disposition 文件名并携带 Bearer', async () => {
    setToken('export-token')
    vi.useFakeTimers()
    const createObjectURL = vi.fn(() => 'blob:mock-download')
    const revokeObjectURL = vi.fn()
    vi.stubGlobal('URL', { ...URL, createObjectURL, revokeObjectURL })

    const clicked: Array<{ download: string; href: string; rel: string }> = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push({ download: this.download, href: this.href, rel: this.rel })
    })

    const blob = new Blob(['识别结果文本'], { type: 'text/plain;charset=utf-8' })
    fetchMock.mockResolvedValue(
      new Response(blob, {
        status: 200,
        headers: {
          'Content-Type': 'text/plain; charset=utf-8',
          'Content-Disposition': 'attachment; filename="recognition-7.txt"',
        },
      }),
    )

    await api.download('/recognitions/7/export/txt', 'recognition-7.txt')

    const { url, init, headers } = lastCall()
    expect(url).toBe('/api/recognitions/7/export/txt')
    expect(init.method).toBe('GET')
    expect(headers.get('Authorization')).toBe('Bearer export-token')
    expect(createObjectURL).toHaveBeenCalledWith(expect.any(Blob))
    expect(clicked).toEqual([{ download: 'recognition-7.txt', href: 'blob:mock-download', rel: 'noopener' }])
    expect(document.querySelectorAll('a[download]')).toHaveLength(0)

    vi.advanceTimersByTime(4000)
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-download')
  })

  it('download 在缺少 Content-Disposition 时使用默认文件名，并支持 UTF-8 文件名', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: vi.fn(() => 'blob:mock-download'),
      revokeObjectURL: vi.fn(),
    })
    const downloads: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push(this.download)
    })

    const png = new Uint8Array([137, 80, 78, 71])
    fetchMock.mockResolvedValueOnce(new Response(png, { status: 200, headers: { 'Content-Type': 'image/png' } }))
    await api.download('/recognitions/9/export/annotation', 'recognition-9-annotated.png')

    fetchMock.mockResolvedValueOnce(
      new Response(new Blob(['docx']), {
        status: 200,
        headers: { 'Content-Disposition': "attachment; filename*=UTF-8''%E7%9B%B2%E6%96%87%E8%AF%86%E5%88%AB.docx" },
      }),
    )
    await api.download('/recognitions/9/export/docx', 'recognition-9.docx')

    expect(downloads).toEqual(['recognition-9-annotated.png', '盲文识别.docx'])
  })
})
