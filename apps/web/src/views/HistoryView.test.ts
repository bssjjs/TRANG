import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import HistoryView from './HistoryView.vue'
import type { RecognitionListPayload, RecognitionRecord } from '../types'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  navigate: vi.fn(),
  route: { query: {} as Record<string, string> },
}))

vi.mock('../api', () => ({
  api: {
    get: mocks.get,
    post: vi.fn(),
    patch: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
    blob: vi.fn(),
    download: vi.fn(),
  },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: () => '',
}))

vi.mock('../router', () => ({
  route: mocks.route,
  navigate: mocks.navigate,
  recognitionPath: (id: number | string) => `/recognitions/${id}`,
}))

const AuthImageStub = defineComponent({
  name: 'AuthImage',
  props: {
    src: { type: String, default: '' },
    alt: { type: String, default: '' },
  },
  setup(props) {
    return () =>
      h('div', { class: 'auth-image-stub', 'data-src': props.src, 'data-alt': props.alt })
  },
})

function makeItem(overrides: Partial<RecognitionRecord> = {}): RecognitionRecord {
  return {
    id: 11,
    title: '盲文第一课',
    original_filename: 'lesson1.png',
    status: 'completed',
    proofread: true,
    dot_count: 12,
    cell_count: 4,
    suspected_count: 1,
    image_url: '/api/recognitions/11/media/original',
    annotated_url: '/api/recognitions/11/media/annotated',
    pinyin: 'ni hao',
    text: '你好',
    created_at: '2026-12-31T10:00:00',
    ...overrides,
  }
}

function payload(
  items: RecognitionRecord[],
  total = items.length,
  offset = 0,
): RecognitionListPayload {
  return { items, total, limit: 50, offset }
}

function mountView() {
  return mount(HistoryView, {
    global: { stubs: { AuthImage: AuthImageStub } },
  })
}

beforeEach(() => {
  mocks.get.mockReset()
  mocks.navigate.mockReset()
  mocks.route.query = {}
})

describe('HistoryView 历史记录', () => {
  it('加载第一页并展示缩略图、标题、状态、统计、摘要、校对状态与时间', async () => {
    mocks.get.mockResolvedValue(
      payload(
        [
          makeItem(),
          makeItem({
            id: 12,
            title: '',
            status: 'processing',
            proofread: false,
            suspected_count: 0,
            text: '',
            pinyin: '',
            image_url: '/api/recognitions/12/media/original',
            annotated_url: null,
          }),
          makeItem({
            id: 13,
            title: '模糊图片',
            status: 'failed',
            proofread: false,
            suspected_count: 0,
            image_url: '/api/recognitions/13/media/original',
            annotated_url: null,
            error_message: '无法解码图片',
          }),
        ],
        120,
      ),
    )
    const wrapper = mountView()
    await flushPromises()

    expect(mocks.get).toHaveBeenCalledTimes(1)
    expect(mocks.get).toHaveBeenCalledWith('/recognitions?limit=50&offset=0')

    const rows = wrapper.findAll('.history-item')
    expect(rows).toHaveLength(3)

    const first = rows[0]
    expect(first.find('.history-title-row h3').text()).toBe('盲文第一课')
    expect(first.text()).toContain('已完成')
    expect(first.text()).toContain('已校对')
    expect(first.text()).toContain('疑似漏点 1')
    expect(first.find('.history-summary').text()).toContain('你好')
    expect(first.find('.history-pinyin').text()).toContain('ni hao')
    const statsText = first.find('.history-stats').text()
    expect(statsText).toContain('凸点数 12')
    expect(statsText).toContain('盲符格数 4')
    expect(statsText).toContain('疑似漏点数 1')
    expect(first.find('.meta-id').text()).toBe('#11')
    expect(first.text()).toContain('2026-12-31')
    const thumb = first.findComponent(AuthImageStub)
    expect(thumb.props('src')).toBe('/api/recognitions/11/media/annotated')

    const second = rows[1]
    expect(second.find('.history-title-row h3').text()).toBe('识别记录 #12')
    expect(second.text()).toContain('处理中')
    expect(second.text()).toContain('未校对')
    expect(second.find('.history-summary').text()).toContain('暂无文本摘要')
    expect(second.find('.history-pinyin').text()).toContain('暂无拼音摘要')
    expect(second.findComponent(AuthImageStub).props('src')).toBe(
      '/api/recognitions/12/media/original',
    )

    const third = rows[2]
    expect(third.text()).toContain('失败')
    expect(third.findComponent(AuthImageStub).props('src')).toBe(
      '/api/recognitions/13/media/original',
    )

    expect(wrapper.text()).toContain('第 1 / 3 页')
    expect(wrapper.find('[data-page="prev"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-page="next"]').attributes('disabled')).toBeUndefined()
  })

  it('支持关键字搜索、状态筛选、重置与分页，并点击进入详情', async () => {
    mocks.get.mockResolvedValue(payload([makeItem()], 120, 0))
    const wrapper = mountView()
    await flushPromises()

    const expectedFiltered = `/recognitions?${new URLSearchParams({
      q: '盲文',
      status: 'completed',
      limit: '50',
      offset: '0',
    }).toString()}`

    await wrapper.find('#history-keyword').setValue('盲文')
    await wrapper.find('#history-status').setValue('completed')
    await wrapper.find('form.filter-form').trigger('submit')
    await flushPromises()

    expect(mocks.get).toHaveBeenLastCalledWith(expectedFiltered)
    expect(wrapper.find('.history-title-row h3').text()).toBe('盲文第一课')

    await wrapper.find('[data-page="next"]').trigger('click')
    await flushPromises()
    expect(mocks.get).toHaveBeenLastCalledWith(
      `/recognitions?${new URLSearchParams({
        q: '盲文',
        status: 'completed',
        limit: '50',
        offset: '50',
      }).toString()}`,
    )
    expect(wrapper.text()).toContain('第 2 / 3 页')

    await wrapper.find('[data-page="prev"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('第 1 / 3 页')

    // 重置筛选后从第一页重新加载
    mocks.get.mockResolvedValue(payload([makeItem()], 1, 0))
    const resetButton = wrapper.findAll('button').find((button) => button.text() === '重置')
    expect(resetButton).toBeTruthy()
    await resetButton!.trigger('click')
    await flushPromises()
    expect(mocks.get).toHaveBeenLastCalledWith('/recognitions?limit=50&offset=0')

    await wrapper.find('.history-item').trigger('click')
    expect(mocks.navigate).toHaveBeenCalledWith('/recognitions/11')
  })

  it('展示空态；筛选无结果时给出清空筛选入口', async () => {
    mocks.get.mockResolvedValue(payload([], 0, 0))
    const wrapper = mountView()
    await flushPromises()
    expect(wrapper.text()).toContain('还没有识别记录')
    expect(wrapper.text()).toContain('上传第一张盲文图片开始识别')
    expect(wrapper.find('.history-item').exists()).toBe(false)
    expect(wrapper.find('.pagination').exists()).toBe(false)

    // 筛选后无结果
    mocks.get.mockResolvedValue(payload([], 0, 0))
    await wrapper.find('#history-keyword').setValue('不存在的关键字')
    await wrapper.find('form.filter-form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('没有找到匹配的识别记录')
    const clearButton = wrapper.findAll('button').find((button) => button.text() === '清空筛选条件')
    expect(clearButton).toBeTruthy()
    await clearButton!.trigger('click')
    await flushPromises()
    expect(mocks.get).toHaveBeenLastCalledWith('/recognitions?limit=50&offset=0')
  })

  it('加载失败时展示错误并支持重试', async () => {
    mocks.get.mockRejectedValueOnce(new Error('历史记录服务不可用'))
    const wrapper = mountView()
    await flushPromises()

    const alert = wrapper.find('[role="alert"]')
    expect(alert.text()).toContain('历史记录服务不可用')

    mocks.get.mockResolvedValueOnce(payload([makeItem()], 1, 0))
    const retry = wrapper.findAll('button').find((button) => button.text() === '重试')
    expect(retry).toBeTruthy()
    await retry!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.findAll('.history-item')).toHaveLength(1)
  })
})
