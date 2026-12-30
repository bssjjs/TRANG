import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import type { Textbook } from '../types'
import TextbooksView from './TextbooksView.vue'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('../api', () => ({
  ApiError: class ApiError extends Error {
    status = 0
  },
  api: {
    get: mocks.get,
    post: mocks.post,
    patch: mocks.patch,
    delete: mocks.delete,
  },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: () => '',
}))
vi.mock('../auth', () => ({ isAdmin: () => false }))
vi.mock('../router', () => ({ route: { query: {} }, navigate: mocks.navigate }))
vi.mock('../ui', () => ({ toast: mocks.toast }))

const ModalStub = defineComponent({
  name: 'Modal',
  props: {
    open: { type: Boolean, default: false },
    title: { type: String, default: '' },
  },
  setup(props, { slots }) {
    return () => (props.open ? h('div', { class: 'modal-stub' }, slots.default?.()) : null)
  },
})

function makeBook(overrides: Partial<Textbook> & Pick<Textbook, 'id' | 'title'>): Textbook {
  return {
    description: '',
    content: '课文正文',
    is_builtin: true,
    is_active: true,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-01-01T00:00:00',
    favorite: false,
    ...overrides,
  }
}

const books: Textbook[] = [
  makeBook({ id: 1, title: '无来源内置教材', is_builtin: true }),
  makeBook({ id: 2, title: '无来源自编教材', is_builtin: false }),
  makeBook({ id: 3, title: '有来源教材', is_builtin: false, source: ' 公开出版物 ' }),
  makeBook({ id: 4, title: '空白来源教材', is_builtin: true, source: '   ' }),
]

describe('TextbooksView 教材来源展示', () => {
  let wrapper: VueWrapper | null = null

  beforeEach(() => {
    mocks.get.mockReset()
    mocks.get.mockImplementation(async (path: string) => {
      if (path === '/textbooks') return { items: books, total: books.length }
      if (path === '/textbooks/reference') return { items: [], total: 0 }
      const match = /^\/textbooks\/(\d+)$/.exec(path)
      if (match) {
        const book = books.find((item) => item.id === Number(match[1]))
        if (book) return book
        throw new Error('教材不存在')
      }
      throw new Error(`unexpected GET ${path}`)
    })
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('无 source 时统一显示“来源未记录”，不再按内置/自编推断，并保留已有来源', async () => {
    wrapper = mount(TextbooksView, {
      global: {
        stubs: {
          Modal: ModalStub,
          ConfirmModal: true,
          AppIcon: true,
          EmptyState: true,
        },
      },
    })
    await flushPromises()
    await nextTick()

    const sources = wrapper.findAll('.book-source-text').map((item) => item.text())
    expect(sources).toEqual(['来源未记录', '来源未记录', '来源：公开出版物', '来源未记录'])
    expect(wrapper.findAll('.book-source').map((item) => item.attributes('title'))).toEqual([
      '来源未记录',
      '来源未记录',
      '公开出版物',
      '来源未记录',
    ])

    const text = wrapper.text()
    expect(text).not.toContain('内置示例课文')
    expect(text).not.toContain('管理员自编')
    expect(text).toContain('来源：公开出版物')
    // 类型徽标仍按 is_builtin 展示，与来源无关
    expect(text).toContain('内置示例')
    expect(text).toContain('自编教材')
  })

  it('详情弹窗中无 source 的教材同样显示“来源未记录”', async () => {
    wrapper = mount(TextbooksView, {
      attachTo: document.body,
      global: {
        stubs: {
          Modal: ModalStub,
          ConfirmModal: true,
          AppIcon: true,
          EmptyState: true,
        },
      },
    })
    await flushPromises()
    await nextTick()

    const cards = wrapper.findAll('.book-card')
    expect(cards).toHaveLength(4)
    await cards[0].find('.read-btn').trigger('click')
    await flushPromises()
    await nextTick()

    expect(mocks.get).toHaveBeenCalledWith('/textbooks/1')
    const detail = wrapper.find('.modal-stub')
    expect(detail.exists()).toBe(true)
    expect(detail.find('.detail-meta-grid dd').text()).toBe('来源未记录')
    expect(detail.text()).toContain('教材来源')

    wrapper.unmount()
    wrapper = null

    // 再打开有来源的自编教材详情，应保留 source
    wrapper = mount(TextbooksView, {
      attachTo: document.body,
      global: {
        stubs: {
          Modal: ModalStub,
          ConfirmModal: true,
          AppIcon: true,
          EmptyState: true,
        },
      },
    })
    await flushPromises()
    await nextTick()
    await wrapper.findAll('.book-card')[2].find('.read-btn').trigger('click')
    await flushPromises()
    await nextTick()
    expect(wrapper.find('.detail-meta-grid dd').text()).toBe('公开出版物')
  })
})
