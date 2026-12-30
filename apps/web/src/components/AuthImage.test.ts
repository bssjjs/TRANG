import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import AuthImage from './AuthImage.vue'

const mocks = vi.hoisted(() => ({
  blob: vi.fn(),
}))

vi.mock('../api', () => ({
  api: { blob: mocks.blob },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
}))

function makeBlob() {
  return new Blob(['image-bytes'], { type: 'image/png' })
}

describe('AuthImage', () => {
  let wrapper: VueWrapper | null = null
  let seq = 0
  const createObjectURL = vi.fn(() => `blob:mock-${++seq}`)
  const revokeObjectURL = vi.fn()

  beforeEach(() => {
    mocks.blob.mockReset()
    createObjectURL.mockClear()
    revokeObjectURL.mockClear()
    seq = 0
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      writable: true,
      value: createObjectURL,
    })
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      writable: true,
      value: revokeObjectURL,
    })
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    localStorage.clear()
  })

  it('加载成功后展示图片并上报尺寸', async () => {
    let resolveBlob!: (blob: Blob) => void
    mocks.blob.mockReturnValueOnce(
      new Promise<Blob>((resolve) => {
        resolveBlob = resolve
      }),
    )
    wrapper = mount(AuthImage, {
      props: { src: '/api/recognitions/1/media/original', alt: '识别原图' },
    })

    expect(wrapper.text()).toContain('正在加载图片')
    expect(mocks.blob).toHaveBeenCalledWith('/api/recognitions/1/media/original')

    resolveBlob(makeBlob())
    await flushPromises()

    const image = wrapper.find('img')
    expect(image.exists()).toBe(true)
    expect(image.attributes('src')).toBe('blob:mock-1')
    expect(image.attributes('alt')).toBe('识别原图')

    Object.defineProperty(image.element, 'naturalWidth', { configurable: true, value: 1000 })
    Object.defineProperty(image.element, 'naturalHeight', { configurable: true, value: 2000 })
    await image.trigger('load')
    expect(wrapper.emitted('load')?.[0]).toEqual([{ naturalWidth: 1000, naturalHeight: 2000 }])
  })

  it('请求失败时显示错误与重试按钮，重试会真正重新请求并恢复', async () => {
    localStorage.setItem('odp.token', 'secret-token-value')
    mocks.blob
      .mockRejectedValueOnce(new Error('网络错误'))
      .mockResolvedValueOnce(makeBlob())
    wrapper = mount(AuthImage, {
      props: { src: '/api/recognitions/1/media/original' },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('图片加载失败')
    expect(wrapper.text()).toContain('网络错误')
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    const button = wrapper.find('button.auth-image-retry')
    expect(button.exists()).toBe(true)
    expect(button.text()).toContain('重试')

    await button.trigger('click')
    await flushPromises()

    expect(mocks.blob).toHaveBeenCalledTimes(2)
    const firstPath = mocks.blob.mock.calls[0][0] as string
    const retryPath = mocks.blob.mock.calls[1][0] as string
    expect(firstPath).toBe('/api/recognitions/1/media/original')
    expect(retryPath).toBe('/api/recognitions/1/media/original?_retry=1')
    expect(retryPath).not.toBe(firstPath)
    expect(retryPath).not.toContain('secret-token-value')
    expect(retryPath).not.toContain('Bearer')
    expect(JSON.stringify(mocks.blob.mock.calls)).not.toContain('secret-token-value')

    expect(wrapper.text()).not.toContain('图片加载失败')
    expect(wrapper.find('img').attributes('src')).toBe('blob:mock-1')
  })

  it('已有查询参数时重试使用 & 追加参数', async () => {
    mocks.blob
      .mockRejectedValueOnce(new Error('超时'))
      .mockResolvedValueOnce(makeBlob())
    wrapper = mount(AuthImage, { props: { src: '/api/recognitions/1/media/original?v=2' } })
    await flushPromises()

    await wrapper.find('button.auth-image-retry').trigger('click')
    await flushPromises()

    expect(mocks.blob.mock.calls[1][0]).toBe('/api/recognitions/1/media/original?v=2&_retry=1')
  })

  it('图片解码失败时进入错误态，重试重新拉取', async () => {
    mocks.blob.mockResolvedValueOnce(makeBlob()).mockResolvedValueOnce(makeBlob())
    wrapper = mount(AuthImage, {
      props: { src: '/api/recognitions/1/media/original' },
    })
    await flushPromises()

    await wrapper.find('img').trigger('error')

    expect(wrapper.text()).toContain('图片加载失败')
    expect(wrapper.text()).toContain('图片数据无法显示，请重试')
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-1')
    expect(wrapper.find('img').exists()).toBe(false)

    await wrapper.find('button.auth-image-retry').trigger('click')
    await flushPromises()

    expect(mocks.blob).toHaveBeenCalledTimes(2)
    expect(mocks.blob.mock.calls[1][0]).toBe('/api/recognitions/1/media/original?_retry=1')
    expect(wrapper.find('img').attributes('src')).toBe('blob:mock-2')
  })

  it('连续重试使用不同的参数，切换图片后重置重试参数', async () => {
    mocks.blob
      .mockRejectedValueOnce(new Error('失败'))
      .mockRejectedValueOnce(new Error('失败'))
      .mockResolvedValueOnce(makeBlob())
    wrapper = mount(AuthImage, { props: { src: '/api/recognitions/1/media/original' } })
    await flushPromises()

    await wrapper.find('button.auth-image-retry').trigger('click')
    await flushPromises()
    await wrapper.find('button.auth-image-retry').trigger('click')
    await flushPromises()

    expect(mocks.blob.mock.calls[1][0]).toBe('/api/recognitions/1/media/original?_retry=1')
    expect(mocks.blob.mock.calls[2][0]).toBe('/api/recognitions/1/media/original?_retry=2')

    mocks.blob.mockResolvedValueOnce(makeBlob())
    await wrapper.setProps({ src: '/api/recognitions/2/media/original' })
    await flushPromises()

    expect(mocks.blob.mock.calls[3][0]).toBe('/api/recognitions/2/media/original')
    expect(wrapper.find('img').exists()).toBe(true)
  })

  it('没有图片地址时不发请求并显示占位', async () => {
    wrapper = mount(AuthImage, { props: { src: null } })
    await flushPromises()

    expect(mocks.blob).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('暂无图片')
    expect(wrapper.find('button').exists()).toBe(false)
  })

  it('卸载时释放对象地址', async () => {
    mocks.blob.mockResolvedValueOnce(makeBlob())
    wrapper = mount(AuthImage, { props: { src: '/api/recognitions/1/media/original' } })
    await flushPromises()

    wrapper.unmount()
    wrapper = null

    expect(revokeObjectURL).toHaveBeenCalledWith('blob:mock-1')
  })
})
