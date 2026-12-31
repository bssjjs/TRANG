import { defineComponent, h, nextTick } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import RecognitionDetailView from './RecognitionDetailView.vue'
import type { RecognitionRecord } from '../types'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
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
  navigate: mocks.navigate,
  recognitionPath: (id: number | string) => `/recognitions/${id}`,
}))

vi.mock('../ui', () => ({ toast: mocks.toast }))

const ResultStub = defineComponent({
  name: 'RecognitionResult',
  props: {
    record: { type: Object as () => RecognitionRecord, required: true },
  },
  emits: ['updated', 'deleted'],
  setup(props) {
    return () =>
      h('div', { class: 'result-stub', 'data-record-id': props.record.id }, props.record.title ?? '')
  },
})

function makeRecord(overrides: Partial<RecognitionRecord> = {}): RecognitionRecord {
  return {
    id: 5,
    title: '盲文记录',
    status: 'completed',
    proofread: false,
    dot_count: 3,
    cell_count: 1,
    line_count: 1,
    suspected_count: 0,
    warning_count: 0,
    created_at: '2026-12-31T10:00:00',
    ...overrides,
  }
}

function mountView(id: string | number = 5) {
  return mount(RecognitionDetailView, {
    props: { id },
    global: { stubs: { RecognitionResult: ResultStub } },
  })
}

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset())
})

describe('RecognitionDetailView 识别记录详情', () => {
  it('按路由 id 加载记录并复用结果组件展示，处理中先显示加载态', async () => {
    let resolve!: (record: RecognitionRecord) => void
    mocks.get.mockReturnValue(new Promise<RecognitionRecord>((r) => (resolve = r)))
    const wrapper = mountView(5)

    expect(mocks.get).toHaveBeenCalledWith('/recognitions/5')
    await nextTick()
    expect(wrapper.text()).toContain('正在加载识别记录 #5')

    resolve(makeRecord())
    await flushPromises()

    expect(wrapper.text()).toContain('识别记录详情')
    const result = wrapper.findComponent(ResultStub)
    expect(result.exists()).toBe(true)
    expect(result.props('record')).toMatchObject({ id: 5, title: '盲文记录' })
  })

  it('加载失败时展示错误与重试按钮，重试成功后显示结果', async () => {
    mocks.get.mockRejectedValueOnce(new Error('识别记录不存在'))
    const wrapper = mountView(5)
    await flushPromises()

    expect(wrapper.find('[role="alert"]').text()).toContain('识别记录不存在')
    expect(wrapper.findComponent(ResultStub).exists()).toBe(false)

    mocks.get.mockResolvedValueOnce(makeRecord())
    const retry = wrapper.findAll('button').find((button) => button.text().includes('重试'))
    expect(retry).toBeTruthy()
    await retry!.trigger('click')
    await flushPromises()

    expect(mocks.get).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.findComponent(ResultStub).props('record')).toMatchObject({ id: 5 })
  })

  it('结果页保存校对后更新记录；重新识别生成新 id 时跳转到新记录地址', async () => {
    mocks.get.mockResolvedValueOnce(makeRecord())
    const wrapper = mountView(5)
    await flushPromises()

    const result = wrapper.findComponent(ResultStub)
    const updated = makeRecord({ title: '已校对标题' })
    result.vm.$emit('updated', updated)
    await flushPromises()
    expect(wrapper.findComponent(ResultStub).props('record')).toMatchObject({ title: '已校对标题' })
    expect(mocks.navigate).not.toHaveBeenCalled()

    result.vm.$emit('updated', makeRecord({ id: 9, title: '重新识别结果' }))
    await flushPromises()
    expect(mocks.toast).toHaveBeenCalledWith('已切换到重新识别生成的新记录')
    expect(mocks.navigate).toHaveBeenCalledWith('/recognitions/9', {}, { replace: true })
  })

  it('结果页删除记录后提示并返回历史记录', async () => {
    mocks.get.mockResolvedValueOnce(makeRecord())
    const wrapper = mountView(5)
    await flushPromises()

    wrapper.findComponent(ResultStub).vm.$emit('deleted', 5)
    await flushPromises()

    expect(mocks.toast).toHaveBeenCalledWith('识别记录已删除')
    expect(mocks.navigate).toHaveBeenCalledWith('/history')
  })

  it('路由 id 变化时重新加载记录', async () => {
    mocks.get.mockResolvedValueOnce(makeRecord({ id: 5, title: '第一条' }))
    const wrapper = mountView(5)
    await flushPromises()
    expect(wrapper.findComponent(ResultStub).props('record')).toMatchObject({ id: 5 })

    mocks.get.mockResolvedValueOnce(makeRecord({ id: 6, title: '第二条' }))
    await wrapper.setProps({ id: 6 })
    await flushPromises()

    expect(mocks.get).toHaveBeenLastCalledWith('/recognitions/6')
    expect(wrapper.findComponent(ResultStub).props('record')).toMatchObject({
      id: 6,
      title: '第二条',
    })
  })
})
