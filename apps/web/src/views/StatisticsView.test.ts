import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import type { Student } from '../types'
import StatisticsView from './StatisticsView.vue'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('../api', () => ({
  api: { get: mocks.get, post: mocks.post },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: () => '',
}))
vi.mock('../router', () => ({ navigate: mocks.navigate }))
vi.mock('../ui', () => ({ toast: mocks.toast }))

const EMPTY_STATS = {
  summary: {},
  error_types: [],
  by_class: [],
  by_student: [],
  assignments: [],
}

function makeStudents(count: number): Student[] {
  return Array.from({ length: count }, (_, index) => ({
    id: index + 1,
    name: `学生${index + 1}`,
    student_no: `S${index + 1}`,
    class_name: index < Math.ceil(count / 2) ? '一班' : '二班',
  })) as Student[]
}

function parseStudentQuery(path: string): { limit: number; offset: number } {
  const query = new URLSearchParams(path.split('?')[1] ?? '')
  return {
    limit: Number(query.get('limit')),
    offset: Number(query.get('offset')),
  }
}

type StudentPageResolver = (offset: number, limit: number) => { items: Student[]; total: number }

function mockApis(resolveStudents: StudentPageResolver, offsets: number[]): void {
  mocks.get.mockImplementation(async (path: string) => {
    if (path.startsWith('/statistics')) return EMPTY_STATS
    if (path.startsWith('/students')) {
      const { limit, offset } = parseStudentQuery(path)
      offsets.push(offset)
      return resolveStudents(offset, limit)
    }
    throw new Error(`unexpected GET ${path}`)
  })
}

function mountView() {
  return mount(StatisticsView, {
    global: {
      stubs: { AppIcon: true, EmptyState: true },
    },
  })
}

describe('StatisticsView 学生筛选全量加载', () => {
  let wrapper: VueWrapper | null = null

  beforeEach(() => {
    mocks.get.mockReset()
    mocks.post.mockReset()
    mocks.navigate.mockReset()
    mocks.toast.mockReset()
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('按 500 条分页拉取全部学生，加载完成后不显示截断提示', async () => {
    const all = makeStudents(1001)
    const offsets: number[] = []
    mockApis(
      (offset, limit) => ({
        items: all.slice(offset, offset + limit),
        total: all.length,
      }),
      offsets,
    )

    wrapper = mountView()
    await flushPromises()
    await nextTick()

    expect(offsets).toEqual([0, 500, 1000])
    const options = wrapper.findAll('#stats-student option')
    expect(options).toHaveLength(1002)
    expect(options.some((option) => option.text().includes('学生1001'))).toBe(true)
    expect(wrapper.find('#stats-student').attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).not.toContain('当前仅加载前')
    expect(wrapper.text()).toContain('二班')
  })

  it('任一页加载失败时如实显示错误并禁用学生筛选，重试后恢复', async () => {
    const all = makeStudents(1001)
    const offsets: number[] = []
    let failedOnce = false
    mockApis(
      (offset, limit) => {
        if (offset === 500 && !failedOnce) {
          failedOnce = true
          throw new Error('第二页加载失败')
        }
        return { items: all.slice(offset, offset + limit), total: all.length }
      },
      offsets,
    )

    wrapper = mountView()
    await flushPromises()
    await nextTick()

    expect(offsets).toEqual([0, 500])
    const alert = wrapper.find('.filter-error')
    expect(alert.exists()).toBe(true)
    expect(alert.text()).toContain('学生列表加载失败')
    expect(alert.text()).toContain('第二页加载失败')
    expect(alert.text()).toContain('导出已暂时禁用')
    expect(wrapper.find('#stats-student').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).not.toContain('当前仅加载前')

    offsets.length = 0
    await alert.find('button.link-btn').trigger('click')
    await flushPromises()
    await nextTick()

    expect(offsets).toEqual([0, 500, 1000])
    expect(wrapper.find('.filter-error').exists()).toBe(false)
    expect(wrapper.find('#stats-student').attributes('disabled')).toBeUndefined()
    expect(wrapper.findAll('#stats-student option')).toHaveLength(1002)
    expect(wrapper.text()).toContain('学生1001')
  })

  it('未能取完全部学生时如实提示剩余学生请到学生管理查看，不暗示可按班级筛选', async () => {
    const partial = makeStudents(3)
    const offsets: number[] = []
    mockApis(
      (offset, limit) => {
        if (offset === 0) return { items: partial.slice(0, limit), total: 5 }
        return { items: [], total: 5 }
      },
      offsets,
    )

    wrapper = mountView()
    await flushPromises()
    await nextTick()

    expect(offsets).toEqual([0, 3])
    expect(wrapper.find('.filter-error').exists()).toBe(false)
    const hint = wrapper.findAll('.filter-hint').find((item) => item.text().includes('当前仅加载前'))
    expect(hint).toBeDefined()
    expect(hint!.text()).toContain('当前仅加载前 3 名学生（共 5 人）')
    expect(hint!.text()).toContain('其余学生请到学生管理查看')
    expect(hint!.text()).not.toContain('可按班级筛选查看')
    expect(wrapper.findAll('#stats-student option')).toHaveLength(4)
  })
})
