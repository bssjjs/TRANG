import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PagePicker from './PagePicker.vue'
import type { PickerItem } from './PagePicker.vue'

function item(id: number, overrides: Partial<PickerItem> = {}): PickerItem {
  return {
    id,
    title: `识别记录 ${id}`,
    student_id: null,
    student_name: '未关联学生',
    created_at: '2026-06-01T10:00:00',
    review_status: 'pending',
    ...overrides,
  }
}

function mountPicker(props: Record<string, unknown>) {
  return mount(PagePicker, {
    props: {
      modelValue: [],
      catalog: [],
      ...props,
    },
    global: {
      stubs: { AppIcon: true },
    },
  })
}

describe('PagePicker 远程分页与搜索', () => {
  it('展示服务端当前页、总数与分页控件，并在翻页时只发 page 事件', async () => {
    const wrapper = mountPicker({
      remote: true,
      catalog: [item(51), item(52)],
      total: 120,
      offset: 50,
      limit: 50,
      modelValue: [1],
      known: { 1: item(1) },
    })

    expect(wrapper.findAll('.picker-head')[1]?.text()).toContain('共 120 份已完成识别')
    expect(wrapper.findAll('.avail-item')).toHaveLength(2)
    expect(wrapper.find('.picker-pager').text()).toContain('第 2 / 3 页 · 每页 50 条')

    const [prev, next] = wrapper.findAll('.picker-pager button')
    expect(prev?.attributes('disabled')).toBeUndefined()
    expect(next?.attributes('disabled')).toBeUndefined()

    await next?.trigger('click')
    expect(wrapper.emitted('page')).toEqual([[1]])
    await prev?.trigger('click')
    expect(wrapper.emitted('page')).toEqual([[1], [-1]])
    expect(wrapper.emitted('search')).toBeUndefined()
  })

  it('首页禁用上一页、末页禁用下一页，记录不足一页时隐藏分页条', async () => {
    const first = mountPicker({
      remote: true,
      catalog: [item(1), item(2)],
      total: 120,
      offset: 0,
      limit: 50,
    })
    const [prevFirst, nextFirst] = first.findAll('.picker-pager button')
    expect(prevFirst?.attributes('disabled')).toBeDefined()
    expect(nextFirst?.attributes('disabled')).toBeUndefined()
    await prevFirst?.trigger('click')
    expect(first.emitted('page')).toBeUndefined()

    const last = mountPicker({
      remote: true,
      catalog: [item(101), item(102)],
      total: 120,
      offset: 100,
      limit: 50,
    })
    const [prevLast, nextLast] = last.findAll('.picker-pager button')
    expect(prevLast?.attributes('disabled')).toBeUndefined()
    expect(nextLast?.attributes('disabled')).toBeDefined()
    await nextLast?.trigger('click')
    expect(last.emitted('page')).toBeUndefined()
    expect(last.find('.picker-pager').text()).toContain('第 3 / 3 页')

    const single = mountPicker({
      remote: true,
      catalog: [item(1), item(2)],
      total: 2,
      offset: 0,
      limit: 50,
    })
    expect(single.find('.picker-pager').exists()).toBe(false)
  })

  it('加载中显示加载态并隐藏分页条', () => {
    const wrapper = mountPicker({
      remote: true,
      catalog: [],
      total: 120,
      offset: 50,
      limit: 50,
      loading: true,
    })

    expect(wrapper.find('.picker-loading').text()).toContain('正在加载识别记录')
    expect(wrapper.find('.available-list').exists()).toBe(false)
    expect(wrapper.find('.picker-pager').exists()).toBe(false)
    expect(wrapper.find('.picker-error').exists()).toBe(false)
  })

  it('加载失败显示错误态与重试按钮，重试只发 retry 事件', async () => {
    const wrapper = mountPicker({
      remote: true,
      catalog: [item(1)],
      total: 120,
      offset: 0,
      limit: 50,
      error: '网络异常，请检查后端服务',
    })

    const errorBox = wrapper.find('.picker-error')
    expect(errorBox.exists()).toBe(true)
    expect(errorBox.attributes('role')).toBe('alert')
    expect(errorBox.text()).toContain('识别记录加载失败')
    expect(errorBox.text()).toContain('网络异常，请检查后端服务')
    expect(wrapper.find('.available-list').exists()).toBe(false)
    expect(wrapper.find('.picker-pager').exists()).toBe(false)

    await wrapper.find('.picker-retry').trigger('click')
    expect(wrapper.emitted('retry')).toEqual([[]])
  })

  it('空状态区分无记录与搜索无结果', async () => {
    const empty = mountPicker({ remote: true, catalog: [], total: 0 })
    expect(empty.findAll('.picker-empty')[1]?.text()).toContain('还没有已完成的识别记录')

    const wrapper = mountPicker({ remote: true, catalog: [], total: 0 })
    await wrapper.find('.picker-search input').setValue('数学')
    expect(wrapper.emitted('search')).toEqual([['数学']])
    expect(wrapper.findAll('.picker-empty')[1]?.text()).toContain('没有匹配的识别记录')
  })

  it('远程模式关键词只通知父组件，不按当前页字段二次过滤服务端结果', async () => {
    const wrapper = mountPicker({
      remote: true,
      catalog: [item(1, { title: '盲文语文作业' }), item(2, { title: '盲文数学作业' })],
      total: 2,
      limit: 50,
    })

    await wrapper.find('.picker-search input').setValue('数学')
    expect(wrapper.emitted('search')).toEqual([['数学']])
    expect(wrapper.findAll('.avail-item')).toHaveLength(2)
    expect(wrapper.findAll('.picker-block')[1]?.find('.picker-empty').exists()).toBe(false)
  })

  it('按学生过滤只展示该学生或未关联学生的记录，同时保留已选页面', async () => {
    const wrapper = mountPicker({
      remote: true,
      catalog: [
        item(1, { title: '学生 7 的作业', student_id: 7, student_name: '张三' }),
        item(2, { title: '学生 8 的作业', student_id: 8, student_name: '李四' }),
        item(3, { title: '未关联学生的作业', student_id: null }),
      ],
      total: 3,
      offset: 0,
      limit: 50,
      studentId: 7,
      modelValue: [2],
      known: { 2: item(2, { title: '学生 8 的作业', student_id: 8, student_name: '李四' }) },
    })

    expect(wrapper.findAll('.picker-head')[1]?.text()).toContain('共 3 份已完成识别')
    expect(wrapper.findAll('.picker-head')[1]?.text()).toContain('仅显示该学生或未关联学生的记录')
    const available = wrapper.findAll('.avail-item').map((node) => node.text())
    expect(available).toHaveLength(2)
    expect(available[0]).toContain('学生 7 的作业')
    expect(available[1]).toContain('未关联学生的作业')
    expect(available.join(' ')).not.toContain('学生 8 的作业')
    // 已选但不在当前筛选结果中的记录仍保留在已选列表里。
    expect(wrapper.find('.selected-list').text()).toContain('学生 8 的作业')
  })
})

describe('PagePicker 选择保留与本地模式兼容', () => {
  it('跨页/搜索后 unknown 页面仍由 known 保留标题，新增选择按原顺序追加', async () => {
    const wrapper = mountPicker({
      remote: true,
      catalog: [item(31, { title: '新一页的记录 31' }), item(32, { title: '新一页的记录 32' })],
      total: 120,
      offset: 50,
      limit: 50,
      modelValue: [11, 22],
      known: {
        11: item(11, { title: '搜索前选中的记录 11', student_name: '张三' }),
        22: item(22, { title: '第一页选中的记录 22', student_name: '李四' }),
      },
    })

    const selected = wrapper.findAll('.selected-list li')
    expect(selected).toHaveLength(2)
    expect(selected[0]?.text()).toContain('搜索前选中的记录 11')
    expect(selected[1]?.text()).toContain('第一页选中的记录 22')
    expect(wrapper.find('.picker-head').text()).toContain('2 页')

    const available = wrapper.findAll('.avail-item')
    expect(available).toHaveLength(2)
    await available[1]?.trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([[[11, 22, 32]]])

    // 当前页不带已选记录时，已选列表仍由 modelValue 与 known 保留。
    await wrapper.setProps({
      catalog: [item(61, { title: '搜索后的记录 61' })],
      offset: 0,
      total: 1,
      modelValue: [11, 32],
      known: {
        11: item(11, { title: '搜索前选中的记录 11', student_name: '张三' }),
        32: item(32, { title: '新一页的记录 32' }),
      },
    })
    const selectedAfter = wrapper.findAll('.selected-list li')
    expect(selectedAfter).toHaveLength(2)
    expect(selectedAfter[0]?.text()).toContain('搜索前选中的记录 11')
    expect(selectedAfter[1]?.text()).toContain('新一页的记录 32')
  })

  it('已选记录不会重复出现在可添加列表，移除与上移下移保持顺序', async () => {
    const wrapper = mountPicker({
      catalog: [item(1, { title: '一' }), item(2, { title: '二' }), item(3, { title: '三' })],
      modelValue: [1, 2],
    })

    expect(wrapper.findAll('.avail-item')).toHaveLength(1)
    expect(wrapper.find('.avail-item').text()).toContain('三')

    await wrapper.findAll('.selected-list li')[1]?.find('button.order-btn').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([[[2, 1]]])

    await wrapper.findAll('.selected-list li')[0]?.find('.remove-btn').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([[[2, 1]], [[2]]])
  })

  it('本地模式保持关键词本地过滤且不触发远程 search/page 事件', async () => {
    const wrapper = mountPicker({
      catalog: [item(1, { title: '盲文语文' }), item(2, { title: '盲文数学' }), item(3, { title: '英语练习' })],
      modelValue: [],
    })

    expect(wrapper.find('.picker-pager').exists()).toBe(false)
    expect(wrapper.findAll('.avail-item')).toHaveLength(3)

    await wrapper.find('.picker-search input').setValue('数学')
    expect(wrapper.emitted('search')).toBeUndefined()
    const filtered = wrapper.findAll('.avail-item')
    expect(filtered).toHaveLength(1)
    expect(filtered[0]?.text()).toContain('盲文数学')

    await filtered[0]?.trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([[[2]]])
  })
})
