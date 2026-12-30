import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import AssignmentDetailView from './AssignmentDetailView.vue'

type LeaveGuard = (to: { path: string; query: Record<string, string> }, from: { path: string; query: Record<string, string> }) => boolean | Promise<boolean>

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
  post: vi.fn(),
  delete: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
  guards: [] as LeaveGuard[],
}))

vi.mock('../api', () => ({
  ApiError: class ApiError extends Error {
    status = 0
    hint = ''
  },
  api: {
    get: mocks.get,
    patch: mocks.patch,
    post: mocks.post,
    delete: mocks.delete,
  },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : '操作失败，请稍后重试'),
  errorHint: () => '',
}))
vi.mock('../router', () => ({
  navigate: mocks.navigate,
  recognitionPath: (id: number | string) => `/recognitions/${id}`,
  onBeforeRouteLeave: (guard: LeaveGuard) => {
    mocks.guards.push(guard)
    return () => {
      const index = mocks.guards.indexOf(guard)
      if (index >= 0) mocks.guards.splice(index, 1)
    }
  },
}))
vi.mock('../ui', () => ({ toast: mocks.toast }))

const ConfirmModalStub = defineComponent({
  name: 'ConfirmModal',
  props: {
    open: { type: Boolean, default: false },
    title: { type: String, default: '' },
    message: { type: String, default: '' },
    confirmText: { type: String, default: '确认' },
    tone: { type: String, default: 'danger' },
    busy: { type: Boolean, default: false },
  },
  emits: ['close', 'confirm'],
  setup(props, { emit }) {
    return () =>
      props.open
        ? h('div', { class: 'confirm-stub', 'data-title': props.title }, [
            h('p', { class: 'confirm-message' }, props.message),
            h('button', { class: 'confirm-cancel', type: 'button', onClick: () => emit('close') }, '取消'),
            h('button', { class: 'confirm-ok', type: 'button', onClick: () => emit('confirm') }, props.confirmText),
          ])
        : null
  },
})

function makeDetail() {
  return {
    id: 1,
    title: '测试作业',
    student: { id: 1, name: '小明', class_name: '一班' },
    assigned_date: '2026-01-01',
    due_date: null,
    note: '',
    pages: [],
    grading: {
      grade: null,
      score: null,
      comment: '',
      grading_status: 'ungraded',
      graded_by: null,
      graded_at: null,
    },
    errors: [],
    summary: {},
  }
}

const target = { path: '/dashboard', query: {} }
const origin = { path: '/assignments/1', query: {} }

describe('AssignmentDetailView 未保存批改离开确认', () => {
  let wrapper: VueWrapper | null = null

  beforeEach(() => {
    mocks.get.mockReset()
    mocks.patch.mockReset()
    mocks.post.mockReset()
    mocks.delete.mockReset()
    mocks.navigate.mockReset()
    mocks.toast.mockReset()
    mocks.guards.length = 0
    mocks.get.mockImplementation(async (path: string) => {
      if (path === '/assignments/meta/errors') {
        return {
          grades: ['优秀', '良好'],
          grading_statuses: ['ungraded', 'in_progress', 'graded'],
        }
      }
      if (path === '/assignments/1') return makeDetail()
      throw new Error(`unexpected GET ${path}`)
    })
    mocks.patch.mockImplementation(async (_path: string, body: Record<string, unknown>) => ({
      ...makeDetail(),
      grading: { ...makeDetail().grading, ...body },
    }))
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    mocks.guards.length = 0
  })

  async function render(): Promise<VueWrapper> {
    wrapper = mount(AssignmentDetailView, {
      props: { id: '1' },
      global: {
        stubs: {
          ConfirmModal: ConfirmModalStub,
          AuthImage: true,
          PagePicker: true,
          Modal: true,
        },
      },
    })
    await flushPromises()
    await nextTick()
    return wrapper
  }

  function currentGuard(): LeaveGuard {
    const guard = mocks.guards[mocks.guards.length - 1]
    if (!guard) throw new Error('组件未注册离开守卫')
    return guard
  }

  it('没有未保存修改时守卫直接放行，不弹确认框', async () => {
    const view = await render()
    expect(mocks.guards).toHaveLength(1)
    expect(view.text()).not.toContain('有未保存的修改')

    const allowed = await currentGuard()(target, origin)
    expect(allowed).toBe(true)
    expect(view.find('.confirm-stub').exists()).toBe(false)
  })

  it('修改批改后守卫先挂起并弹确认框：取消留在本页、确认才允许离开', async () => {
    const view = await render()
    const guard = currentGuard()

    const textarea = view.find('.grading-card textarea')
    expect(textarea.exists()).toBe(true)
    await textarea.setValue('需要继续修改')
    await nextTick()
    expect(view.text()).toContain('有未保存的修改')

    // 第一次：取消离开，守卫返回 false，弹窗关闭，草稿保留。
    let firstResult: boolean | null = null
    const firstGuard = Promise.resolve(guard(target, origin)).then((value) => {
      firstResult = value
      return value
    })
    await flushPromises()
    await nextTick()
    const modal = view.find('.confirm-stub')
    expect(modal.exists()).toBe(true)
    expect(modal.attributes('data-title')).toBe('未保存的批改')
    expect(modal.text()).toContain('批改区有未保存的修改，离开后这些修改将丢失。确定离开吗？')
    expect(modal.text()).toContain('放弃修改并离开')
    expect(firstResult).toBeNull()

    await modal.find('.confirm-cancel').trigger('click')
    await flushPromises()
    expect(await firstGuard).toBe(false)
    expect(firstResult).toBe(false)
    expect(view.find('.confirm-stub').exists()).toBe(false)
    expect((view.find('.grading-card textarea').element as HTMLTextAreaElement).value).toBe('需要继续修改')
    expect(view.text()).toContain('有未保存的修改')

    // 第二次：确认离开，守卫返回 true，弹窗关闭。
    let secondResult: boolean | null = null
    const secondGuard = Promise.resolve(guard(target, origin)).then((value) => {
      secondResult = value
      return value
    })
    await flushPromises()
    await nextTick()
    const modalAgain = view.find('.confirm-stub')
    expect(modalAgain.exists()).toBe(true)
    expect(secondResult).toBeNull()

    await modalAgain.find('.confirm-ok').trigger('click')
    await flushPromises()
    expect(await secondGuard).toBe(true)
    expect(secondResult).toBe(true)
    expect(view.find('.confirm-stub').exists()).toBe(false)
  })

  it('保存批改成功后不再弹出未保存确认', async () => {
    const view = await render()
    const guard = currentGuard()
    const textarea = view.find('.grading-card textarea')
    await textarea.setValue('已完成批改')
    await nextTick()
    expect(view.text()).toContain('有未保存的修改')

    const saveButton = view.find('.grading-card button[type="submit"]')
    expect(saveButton.attributes('disabled')).toBeUndefined()
    await view.find('.grading-card form').trigger('submit')
    await flushPromises()
    await nextTick()

    expect(mocks.patch).toHaveBeenCalledTimes(1)
    expect(mocks.patch.mock.calls[0]?.[0]).toBe('/assignments/1/grading')
    expect(mocks.patch.mock.calls[0]?.[1]).toMatchObject({ comment: '已完成批改' })
    expect(view.text()).not.toContain('有未保存的修改')

    const allowed = await guard(target, origin)
    expect(allowed).toBe(true)
    expect(view.find('.confirm-stub').exists()).toBe(false)
  })
})
