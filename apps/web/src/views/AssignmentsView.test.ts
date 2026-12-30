import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import AssignmentsView from './AssignmentsView.vue'
import PagePicker from '../components/PagePicker.vue'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  del: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
  route: { query: {} as Record<string, string> },
}))

vi.mock('../api', () => ({
  api: { get: mocks.get, post: mocks.post, delete: mocks.del },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: (error: unknown) => {
    if (error && typeof error === 'object' && 'hint' in error) {
      const hint = (error as { hint?: unknown }).hint
      return typeof hint === 'string' ? hint : ''
    }
    return ''
  },
}))

vi.mock('../router', () => ({
  route: mocks.route,
  navigate: mocks.navigate,
}))

vi.mock('../ui', () => ({
  toast: mocks.toast,
}))

const ModalStub = defineComponent({
  name: 'ModalStub',
  props: {
    open: { type: Boolean, default: false },
    title: { type: String, default: '' },
  },
  emits: ['close'],
  setup(props, { slots }) {
    return () =>
      props.open
        ? h('div', { class: 'modal-stub' }, [
            h('div', { class: 'modal-stub-body' }, slots.default?.()),
            h('div', { class: 'modal-stub-footer' }, slots.footer?.()),
          ])
        : null
  },
})

interface StudentFixture {
  id: number
  name: string
  class_name: string
  student_no: string
}

const student: StudentFixture = { id: 7, name: '张三', class_name: '三年级', student_no: 'S007' }

function recognition(id: number, studentId: number | null = null, title = `识别记录 ${id}`) {
  return {
    id,
    title,
    status: 'completed',
    review_status: 'pending',
    created_at: '2026-06-01T10:00:00',
    student:
      studentId === null
        ? null
        : { id: studentId, name: '张三', class_name: '三年级' },
  }
}

function pageItems(start: number, count: number) {
  return Array.from({ length: count }, (_, index) => recognition(start + index))
}

type RecognitionHandler = (params: URLSearchParams) => unknown

let recognitionHandler: RecognitionHandler
let recognitionRequests: string[]

function mountView() {
  return mount(AssignmentsView, {
    global: {
      stubs: {
        Modal: ModalStub,
        ConfirmModal: true,
        EmptyState: true,
        AppIcon: true,
      },
    },
  })
}

async function openCreateModal(wrapper: VueWrapper) {
  await wrapper.find('.page-actions .btn-primary').trigger('click')
  await flushPromises()
  const modal = wrapper.find('.modal-stub')
  expect(modal.exists()).toBe(true)
  return modal
}

function findAvail(wrapper: VueWrapper, id: number) {
  return wrapper
    .findAll('.avail-item')
    .find((button) => button.text().includes(`#${id} ·`))
}

async function selectAvailable(wrapper: VueWrapper, id: number) {
  const button = findAvail(wrapper, id)
  expect(button, `可添加列表应包含识别记录 #${id}`).toBeTruthy()
  await button?.trigger('click')
}

async function fillTitleAndStudent(wrapper: VueWrapper, title = '第三单元盲文练习') {
  const modal = wrapper.find('.modal-stub')
  await modal.find('input[placeholder^="例如：第三单元"]').setValue(title)
  await modal.find('select').setValue('7')
}

async function submitCreate(wrapper: VueWrapper) {
  const modal = wrapper.find('.modal-stub')
  const button = modal.findAll('.modal-stub-footer button').find((node) => node.text().includes('创建作业'))
  expect(button).toBeTruthy()
  await button?.trigger('click')
  await flushPromises()
}

beforeEach(() => {
  mocks.route.query = {}
  mocks.get.mockReset()
  mocks.post.mockReset()
  mocks.del.mockReset()
  mocks.navigate.mockReset()
  mocks.toast.mockReset()
  recognitionRequests = []
  recognitionHandler = () => ({ items: [], total: 0 })
  mocks.post.mockResolvedValue({
    id: 999,
    title: '第三单元盲文练习',
    student: { id: 7, name: '张三', class_name: '三年级' },
  })
  mocks.get.mockImplementation((url: string) => {
    if (url === '/students?limit=500&offset=0') return Promise.resolve({ items: [student], total: 1 })
    if (url.startsWith('/assignments?')) return Promise.resolve({ items: [], total: 0 })
    if (url.startsWith('/recognitions?')) {
      recognitionRequests.push(url)
      const query = url.split('?')[1] ?? ''
      return Promise.resolve(recognitionHandler(new URLSearchParams(query)))
    }
    return Promise.reject(new Error(`未预期的 GET ${url}`))
  })
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('AssignmentsView 新建作业的服务端分页与搜索', () => {
  it('按服务端分页/搜索加载，跨页与搜索后保留已选，提交完整 recognition_ids', async () => {
    recognitionHandler = (params) => {
      const q = params.get('q') ?? ''
      const offset = Number(params.get('offset') ?? '0')
      if (q === '数学') return { items: [recognition(201, 7, '数学作业 201'), recognition(202, 7)], total: 2 }
      if (q === '无结果') return { items: [], total: 0 }
      if (offset === 0) return { items: pageItems(1, 50), total: 120 }
      if (offset === 50) return { items: pageItems(51, 50), total: 120 }
      return { items: pageItems(101, 20), total: 120 }
    }

    const wrapper = mountView()
    await flushPromises()
    const modal = await openCreateModal(wrapper)

    expect(recognitionRequests[0]).toBe('/recognitions?limit=50&offset=0&status=completed')
    expect(recognitionRequests.every((url) => !url.includes('limit=200'))).toBe(true)
    expect(modal.findAll('.picker-head')[1]?.text()).toContain('共 120 份已完成识别')
    expect(modal.find('.picker-pager').text()).toContain('第 1 / 3 页 · 每页 50 条')

    await modal.findAll('.picker-pager button')[1]?.trigger('click')
    await flushPromises()
    expect(recognitionRequests[recognitionRequests.length - 1]).toBe(
      '/recognitions?limit=50&offset=50&status=completed',
    )
    expect(modal.find('.picker-pager').text()).toContain('第 2 / 3 页')
    await selectAvailable(wrapper, 51)

    await modal.findAll('.picker-pager button')[0]?.trigger('click')
    await flushPromises()
    expect(recognitionRequests[recognitionRequests.length - 1]).toBe(
      '/recognitions?limit=50&offset=0&status=completed',
    )
    await selectAvailable(wrapper, 1)

    await modal.find('.picker-search input').setValue('数学')
    await flushPromises()
    expect(recognitionRequests[recognitionRequests.length - 1]).toBe(
      '/recognitions?limit=50&offset=0&status=completed&q=%E6%95%B0%E5%AD%A6',
    )
    expect(modal.findAll('.picker-head')[1]?.text()).toContain('共 2 份已完成识别')
    await selectAvailable(wrapper, 201)

    const selectedText = modal.find('.selected-list').text()
    expect(modal.find('.picker-head').text()).toContain('3 页')
    expect(selectedText).toContain('识别记录 51')
    expect(selectedText).toContain('识别记录 1')
    expect(selectedText).toContain('数学作业 201')

    // 搜索无结果时展示空状态，已选页面与顺序保持不变。
    await modal.find('.picker-search input').setValue('无结果')
    await flushPromises()
    expect(modal.findAll('.picker-block')[1]?.find('.picker-empty').text()).toContain('没有匹配的识别记录')
    const selectedAfterEmpty = modal.find('.selected-list').text()
    expect(selectedAfterEmpty).toContain('识别记录 51')
    expect(selectedAfterEmpty).toContain('识别记录 1')
    expect(selectedAfterEmpty).toContain('数学作业 201')

    await fillTitleAndStudent(wrapper)
    await submitCreate(wrapper)

    expect(mocks.post).toHaveBeenCalledTimes(1)
    const [url, payload] = mocks.post.mock.calls[0] as [
      string,
      { title: string; student_id: number; recognition_ids: number[] },
    ]
    expect(url).toBe('/assignments')
    expect(payload.title).toBe('第三单元盲文练习')
    expect(payload.student_id).toBe(7)
    expect(payload.recognition_ids).toEqual([51, 1, 201])
    expect(mocks.navigate).toHaveBeenCalledWith('/assignments/999')

    wrapper.unmount()
  })

  it('翻页失败时展示错误态，保留已选页面，重试后恢复分页数据', async () => {
    let failNextPage = true
    recognitionHandler = (params) => {
      const offset = Number(params.get('offset') ?? '0')
      if (offset === 50 && failNextPage) {
        failNextPage = false
        throw Object.assign(new Error('识别服务暂时不可用'), { hint: '请稍后重试' })
      }
      if (offset === 0) return { items: pageItems(1, 50), total: 120 }
      return { items: pageItems(51, 50), total: 120 }
    }

    const wrapper = mountView()
    await flushPromises()
    const modal = await openCreateModal(wrapper)

    await selectAvailable(wrapper, 1)
    expect(modal.find('.selected-list').text()).toContain('识别记录 1')

    await modal.findAll('.picker-pager button')[1]?.trigger('click')
    await flushPromises()

    const errorBox = modal.find('.picker-error')
    expect(errorBox.exists()).toBe(true)
    expect(errorBox.attributes('role')).toBe('alert')
    expect(errorBox.text()).toContain('识别记录加载失败')
    expect(errorBox.text()).toContain('识别服务暂时不可用（请稍后重试）')
    expect(modal.find('.available-list').exists()).toBe(false)
    expect(modal.find('.picker-pager').exists()).toBe(false)
    // 加载失败不会清空此前已选页面。
    expect(modal.find('.selected-list').text()).toContain('识别记录 1')
    expect(modal.find('.picker-head').text()).toContain('1 页')

    const requestsBeforeRetry = recognitionRequests.length
    await modal.find('.picker-retry').trigger('click')
    await flushPromises()

    expect(recognitionRequests).toHaveLength(requestsBeforeRetry + 1)
    expect(recognitionRequests[recognitionRequests.length - 1]).toBe(
      '/recognitions?limit=50&offset=50&status=completed',
    )
    expect(modal.find('.picker-error').exists()).toBe(false)
    expect(modal.find('.picker-pager').text()).toContain('第 2 / 3 页')
    expect(findAvail(wrapper, 51)?.text()).toContain('识别记录 51')
    expect(modal.find('.selected-list').text()).toContain('识别记录 1')

    wrapper.unmount()
  })

  it('初始加载失败显示错误态与重试，重试成功后恢复列表', async () => {
    let failOnce = true
    recognitionHandler = () => {
      if (failOnce) {
        failOnce = false
        throw new Error('识别记录服务连接失败')
      }
      return { items: pageItems(1, 3), total: 3 }
    }

    const wrapper = mountView()
    await flushPromises()
    const modal = await openCreateModal(wrapper)

    expect(modal.find('.picker-error').text()).toContain('识别记录服务连接失败')
    expect(modal.findAll('.picker-block')[1]?.find('.picker-empty').exists()).toBe(false)

    await modal.find('.picker-retry').trigger('click')
    await flushPromises()
    expect(modal.find('.picker-error').exists()).toBe(false)
    expect(modal.findAll('.avail-item')).toHaveLength(3)

    wrapper.unmount()
  })

  it('提交超过 200 条已选记录时完整发送，不截断 recognition_ids', async () => {
    recognitionHandler = () => ({ items: pageItems(1, 2), total: 2 })

    const wrapper = mountView()
    await flushPromises()
    await openCreateModal(wrapper)

    const ids = Array.from({ length: 250 }, (_, index) => index + 1)
    const picker = wrapper.findComponent(PagePicker)
    expect(picker.exists()).toBe(true)
    picker.vm.$emit('update:modelValue', ids)
    await nextTick()
    await flushPromises()

    expect(wrapper.find('.modal-stub .picker-head').text()).toContain('250 页')

    await fillTitleAndStudent(wrapper, '大批量作业')
    await submitCreate(wrapper)

    expect(mocks.post).toHaveBeenCalledTimes(1)
    const [, payload] = mocks.post.mock.calls[0] as [string, { recognition_ids: number[] }]
    expect(payload.recognition_ids).toHaveLength(250)
    expect(payload.recognition_ids).toEqual(ids)
    expect(payload.recognition_ids[0]).toBe(1)
    expect(payload.recognition_ids[249]).toBe(250)

    wrapper.unmount()
  })

  it('从识别详情带入时仍预填标题、学生与已选页面', async () => {
    mocks.route.query = { recognition_id: '9' }
    recognitionHandler = () => ({ items: pageItems(1, 3), total: 3 })
    const originalGet = mocks.get.getMockImplementation()
    mocks.get.mockImplementation((url: string) => {
      if (url === '/recognitions/9') return Promise.resolve(recognition(9, 7, '预填识别作业'))
      return originalGet ? originalGet(url) : Promise.reject(new Error(`未预期的 GET ${url}`))
    })

    const wrapper = mountView()
    await flushPromises()
    await flushPromises()

    const modal = wrapper.find('.modal-stub')
    expect(modal.exists()).toBe(true)
    expect(modal.find('.form-alert-info').text()).toContain('已带入识别记录 #9')
    expect(modal.find('.selected-list').text()).toContain('预填识别作业')
    expect(modal.find('input[placeholder^="例如：第三单元"]').element).toHaveProperty('value', '预填识别作业')

    wrapper.unmount()
  })
})
