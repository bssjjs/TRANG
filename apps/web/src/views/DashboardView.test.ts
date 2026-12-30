import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import DashboardView from './DashboardView.vue'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('../api', () => ({
  api: { get: mocks.get },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : '操作失败，请稍后重试'),
}))
vi.mock('../auth', () => ({ auth: { user: { display_name: '测试老师' } } }))
vi.mock('../router', () => ({ navigate: mocks.navigate }))
vi.mock('../ui', () => ({ toast: mocks.toast }))

const responses: Record<string, unknown> = {}

function installResponses(overrides: Record<string, unknown> = {}): void {
  for (const key of Object.keys(responses)) delete responses[key]
  Object.assign(responses, {
    '/students?limit=1&offset=0': { items: [], total: 12, limit: 1, offset: 0 },
    '/statistics': {
      summary: {
        assignment_count: 3,
        graded_count: 2,
        average_score: 86,
        page_count: 5,
        reviewed_page_count: 4,
      },
      error_types: [],
      by_class: [],
      by_student: [],
      assignments: [],
    },
    '/recognitions?limit=5&offset=0': {
      items: [
        {
          id: 7,
          title: '最近识别标题',
          status: 'completed',
          review_status: 'reviewed',
          student: { name: '小明', class_name: '一班' },
          summary: { suspicious_lines: 0 },
          images: { original: '/api/recognitions/7/media/original', annotated: null },
          created_at: '2026-01-01T08:00:00',
        },
      ],
      total: 7,
      limit: 5,
      offset: 0,
    },
    '/assignments?limit=5&offset=0': {
      items: [
        {
          id: 9,
          title: '最近批改标题',
          student: { name: '小红', class_name: '二班' },
          page_count: 2,
          grading: { grading_status: 'graded', score: 92 },
        },
      ],
      total: 3,
      limit: 5,
      offset: 0,
    },
    '/textbooks': {
      items: [
        {
          id: 1,
          title: '收藏的教材',
          description: '常用教材',
          favorite: true,
          source: '公开出版物',
        },
      ],
      total: 5,
    },
    '/system/model': {
      model: '测试检测模型',
      threshold: { effective: 0.35 },
      val: { metrics: { mAP50: 0.88 } },
    },
    ...overrides,
  })
  mocks.get.mockImplementation(async (path: string) => {
    const value = responses[path]
    if (value instanceof Error) throw value
    if (value === undefined) throw new Error(`unexpected request: ${path}`)
    return value
  })
}

function metricText(wrapper: VueWrapper, label: string): string {
  const card = wrapper.findAll('.metric-card').find((item) => item.find('.metric-label').text() === label)
  if (!card) throw new Error(`未找到指标卡片：${label}`)
  return card.text()
}

describe('DashboardView 工作台局部失败展示', () => {
  let wrapper: VueWrapper | null = null

  beforeEach(() => {
    mocks.get.mockReset()
    mocks.navigate.mockReset()
    mocks.toast.mockReset()
    installResponses()
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  async function render(): Promise<VueWrapper> {
    wrapper = mount(DashboardView, {
      global: {
        stubs: { AuthImage: true },
      },
    })
    await flushPromises()
    return wrapper
  }

  it('全部请求成功时正常展示各项数据，不出现错误提示', async () => {
    const view = await render()

    expect(view.find('.dash-error').exists()).toBe(false)
    expect(metricText(view, '在册学生')).toContain('12')
    expect(metricText(view, '在册学生')).toContain('人')
    expect(metricText(view, '识别记录')).toContain('7')
    expect(metricText(view, '批改记录')).toContain('3')
    expect(metricText(view, '批改记录')).toContain('其中 2 份已批改')
    expect(metricText(view, '平均得分')).toContain('86')
    expect(view.text()).toContain('最近识别标题')
    expect(view.text()).toContain('最近批改标题')
    expect(view.text()).toContain('收藏的教材')
    expect(view.text()).toContain('全部 5 本')
    expect(view.text()).toContain('测试检测模型')
    expect(view.text()).toContain('累计已完成 4 页人工校对')
    expect(mocks.toast).not.toHaveBeenCalled()
  })

  it('仅学生请求失败时显示错误横幅，在册学生显示不可用而非 0，其余数据照常展示', async () => {
    installResponses({
      '/students?limit=1&offset=0': new Error('学生服务不可用'),
    })
    const view = await render()

    const alert = view.find('.dash-error')
    expect(alert.exists()).toBe(true)
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.text()).toContain('部分工作台数据未能加载（在册学生）')
    expect(alert.text()).toContain('相关区域暂不可用')
    expect(alert.text()).toContain('重新加载')

    const studentCard = metricText(view, '在册学生')
    expect(studentCard).toContain('—')
    expect(studentCard).not.toContain('0')
    expect(studentCard).toContain('数据暂时无法加载')

    expect(metricText(view, '识别记录')).toContain('7')
    expect(metricText(view, '批改记录')).toContain('3')
    expect(metricText(view, '平均得分')).toContain('86')
    expect(view.text()).toContain('最近识别标题')
    expect(view.text()).toContain('最近批改标题')
    expect(view.text()).toContain('收藏的教材')
    expect(mocks.toast).toHaveBeenCalledWith(expect.stringContaining('部分工作台数据未能加载（在册学生）'), 'error')
  })

  it('最近识别与教材加载失败时显示局部不可用，不伪装成空数据或 0 本', async () => {
    installResponses({
      '/recognitions?limit=5&offset=0': new Error('识别列表超时'),
      '/textbooks': new Error('教材服务不可用'),
    })
    const view = await render()

    const alert = view.find('.dash-error')
    expect(alert.exists()).toBe(true)
    expect(alert.text()).toContain('最近识别')
    expect(alert.text()).toContain('教材书架')

    expect(metricText(view, '识别记录')).toContain('—')
    expect(metricText(view, '识别记录')).not.toContain('0')
    expect(metricText(view, '在册学生')).toContain('12')

    const recentCards = view.findAll('.recent-card')
    expect(recentCards[0]?.text()).toContain('最近识别暂时无法加载')
    expect(recentCards[0]?.text()).toContain('不代表没有记录')
    expect(recentCards[0]?.text()).not.toContain('还没有识别记录')
    expect(recentCards[1]?.text()).toContain('最近批改标题')

    const shelf = view.find('.shelf-card')
    expect(shelf.text()).toContain('教材数据暂时无法加载')
    expect(shelf.text()).toContain('不代表没有教材')
    expect(shelf.text()).not.toContain('还没有收藏教材')
    expect(shelf.text()).not.toContain('全部 0 本')
    expect(shelf.text()).toContain('查看教材')
    expect(view.text()).toContain('测试检测模型')
  })

  it('全部请求失败时给出整体错误与各区域不可用状态，不把失败项显示为 0', async () => {
    installResponses({
      '/students?limit=1&offset=0': new Error('后端不可用'),
      '/statistics': new Error('后端不可用'),
      '/recognitions?limit=5&offset=0': new Error('后端不可用'),
      '/assignments?limit=5&offset=0': new Error('后端不可用'),
      '/textbooks': new Error('后端不可用'),
      '/system/model': new Error('后端不可用'),
    })
    const view = await render()

    const alert = view.find('.dash-error')
    expect(alert.exists()).toBe(true)
    expect(alert.text()).toContain('后端不可用')
    expect(alert.text()).toContain('请确认后端服务已启动，然后重试。')

    for (const label of ['在册学生', '识别记录', '批改记录', '平均得分']) {
      const card = metricText(view, label)
      expect(card).toContain('—')
      expect(card).toContain('数据暂时无法加载')
      expect(card).not.toMatch(/\d/)
    }

    expect(view.findAll('.recent-card')[0]?.text()).toContain('最近识别暂时无法加载')
    expect(view.findAll('.recent-card')[1]?.text()).toContain('最近批改暂时无法加载')
    expect(view.find('.shelf-card').text()).toContain('教材数据暂时无法加载')
    expect(view.text()).toContain('模型信息暂不可用')
    expect(view.text()).toContain('加载失败，阈值与指标暂不可用')
    expect(view.text()).not.toContain('全部 0 本')
    expect(view.text()).not.toContain('还没有收藏教材')
    expect(mocks.toast).toHaveBeenCalledWith('后端不可用', 'error')
  })

  it('部分失败后点击重新加载，成功时清除错误与不可用标记', async () => {
    installResponses({
      '/students?limit=1&offset=0': new Error('学生服务不可用'),
    })
    const view = await render()
    expect(view.find('.dash-error').exists()).toBe(true)
    expect(metricText(view, '在册学生')).toContain('—')

    installResponses()
    const reload = view.find('.dash-error button')
    expect(reload.exists()).toBe(true)
    await reload.trigger('click')
    await flushPromises()

    expect(view.find('.dash-error').exists()).toBe(false)
    expect(metricText(view, '在册学生')).toContain('12')
    expect(metricText(view, '在册学生')).toContain('人')
    expect(metricText(view, '在册学生')).not.toContain('数据暂时无法加载')
    expect(mocks.toast).toHaveBeenCalledTimes(1)
  })
})
