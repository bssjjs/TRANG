import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import SettingsView from './SettingsView.vue'
import type { ModelInfo, OperationLog, SettingSchemaItem, SettingsPayload } from '../types'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('../api', () => ({
  api: {
    get: mocks.get,
    post: mocks.post,
    patch: vi.fn(),
    put: mocks.put,
    delete: vi.fn(),
    blob: vi.fn(),
    download: vi.fn(),
  },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: () => '',
}))

vi.mock('../ui', () => ({ toast: mocks.toast }))

function makeSchema(values: Record<string, number> = {}): SettingSchemaItem[] {
  const base = [
    {
      key: 'conf_threshold',
      label: '凸点置信度阈值',
      description: '凸点检测框的置信度过滤阈值',
      value: 0.25,
      default: 0.25,
      min: 0.05,
      max: 0.95,
      type: 'float',
    },
    {
      key: 'iou_threshold',
      label: 'NMS IoU 阈值',
      description: '非极大值抑制的 IoU 阈值',
      value: 0.45,
      default: 0.45,
      min: 0.1,
      max: 0.9,
      type: 'float',
    },
    {
      key: 'max_detections',
      label: '最大候选数',
      description: '单张图片最多保留的候选凸点数',
      value: 300,
      default: 300,
      min: 1,
      max: 5000,
      type: 'int',
    },
    {
      key: 'row_pitch',
      label: '行距先验',
      description: '0 表示自动估计行距',
      value: 0,
      default: 0,
      min: 0,
      max: 200,
      type: 'float',
    },
    {
      key: 'col_pitch',
      label: '列距先验',
      description: '0 表示自动估计列距',
      value: 0,
      default: 0,
      min: 0,
      max: 200,
      type: 'float',
    },
  ]
  return base.map((item) => ({ ...item, value: values[item.key] ?? item.value })) as SettingSchemaItem[]
}

function makeSettingsPayload(values: Record<string, number> = {}): SettingsPayload {
  const settings: Record<string, number> = {
    conf_threshold: 0.25,
    iou_threshold: 0.45,
    max_detections: 300,
    row_pitch: 0,
    col_pitch: 0,
    ...values,
  }
  return { settings, schema: makeSchema(settings) }
}

const modelInfo: ModelInfo = {
  model_name: 'YOLOv8n-dots',
  model_ready: true,
  engine: 'onnxruntime',
  classes: ['dot'],
  metrics: {
    val: { mAP50: 0.95, precision: 0.9 },
    test: null,
    traditional: null,
    layout: { val: { dot_precision: 0.75, char_accuracy: 0.92 }, test: null },
  },
  training: { epochs: 100, batch: 16 },
  notes: '凸点检测模型卡说明',
  card_error: '',
}

const logItem: OperationLog = {
  id: 1,
  created_at: '2026-12-31T10:00:00',
  actor_username: 'admin',
  actor_role: '',
  action: 'recognition.proofread',
  target_type: 'recognition',
  target_id: 11,
  detail: '更新 2 个 token 的人工校对',
}

interface SetupOptions {
  model?: ModelInfo | null
  settings?: SettingsPayload
  logs?: OperationLog[]
}

function setupApi(options: SetupOptions = {}) {
  const model = options.model === undefined ? modelInfo : options.model
  const settings = options.settings ?? makeSettingsPayload()
  const logs = options.logs ?? [logItem]
  mocks.get.mockImplementation((path: string) => {
    if (path === '/system/model') {
      return model ? Promise.resolve(model) : Promise.reject(new Error('模型信息不可用'))
    }
    if (path === '/system/settings') return Promise.resolve(settings)
    if (path === '/system/logs?limit=100') {
      return Promise.resolve({ items: logs, total: logs.length, limit: 100, offset: 0 })
    }
    return Promise.reject(new Error(`未预期的 GET ${path}`))
  })
}

function mountView() {
  return mount(SettingsView)
}

function inputValue(wrapper: ReturnType<typeof mountView>, key: string): string {
  return (wrapper.find(`#setting-${key}`).element as HTMLInputElement).value
}

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset())
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('SettingsView 系统设置', () => {
  it('加载凸点模型状态与指标、参数表单和操作日志', async () => {
    setupApi()
    const wrapper = mountView()
    await flushPromises()

    expect(mocks.get).toHaveBeenCalledWith('/system/model')
    expect(mocks.get).toHaveBeenCalledWith('/system/settings')
    expect(mocks.get).toHaveBeenCalledWith('/system/logs?limit=100')

    const modelCard = wrapper.find('[data-testid="model-card"]')
    expect(modelCard.text()).toContain('YOLOv8n-dots')
    expect(modelCard.text()).toContain('模型就绪')
    expect(modelCard.text()).toContain('onnxruntime')
    expect(modelCard.text()).toContain('dot')
    expect(modelCard.text()).toContain('凸点检测模型卡说明')
    expect(modelCard.find('[data-metric="val"]').text()).toContain('0.95')
    expect(modelCard.find('[data-metric="val"]').text()).toContain('0.9')
    expect(modelCard.find('[data-metric="test"]').text()).toContain('暂无')
    expect(modelCard.find('[data-metric="traditional"]').text()).toContain('暂无')
    expect(modelCard.find('[data-metric="layout"]').text()).toContain('凸点精确率')
    expect(modelCard.find('[data-metric="layout"]').text()).toContain('0.92')
    expect(modelCard.text()).toContain('100')
    expect(modelCard.text()).not.toContain('63 类')

    const settingsCard = wrapper.find('[data-testid="settings-card"]')
    expect(settingsCard.text()).toContain('凸点置信度阈值')
    expect(settingsCard.text()).toContain('NMS IoU 阈值')
    expect(settingsCard.text()).toContain('最大候选数')
    expect(settingsCard.text()).toContain('行距先验')
    expect(settingsCard.text()).toContain('列距先验')
    expect(settingsCard.findAll('.setting-field')).toHaveLength(5)
    expect(inputValue(wrapper, 'conf_threshold')).toBe('0.25')
    expect(inputValue(wrapper, 'iou_threshold')).toBe('0.45')
    expect(inputValue(wrapper, 'max_detections')).toBe('300')
    expect(inputValue(wrapper, 'row_pitch')).toBe('0')

    const logsCard = wrapper.find('[data-testid="logs-card"]')
    const row = logsCard.find('tbody tr')
    expect(row.exists()).toBe(true)
    expect(row.find('.cell-time').text()).toContain('2026-12-31')
    expect(row.find('.cell-actor').text()).toContain('admin')
    expect(row.text()).toContain('recognition.proofread')
    expect(row.find('.cell-target').text()).toContain('recognition #11')
    expect(row.find('.cell-detail').text()).toContain('更新 2 个 token 的人工校对')

    // 日志可刷新
    await logsCard.find('[data-action="refresh-logs"]').trigger('click')
    await flushPromises()
    expect(mocks.get.mock.calls.filter(([path]) => path === '/system/logs?limit=100')).toHaveLength(2)
  })

  it('只把修改过的字段以数字类型 PUT 到 /system/settings，成功后更新记录', async () => {
    const initial = makeSettingsPayload()
    setupApi({ settings: initial })
    mocks.put.mockResolvedValue(
      makeSettingsPayload({ conf_threshold: 0.3, max_detections: 500 }),
    )
    const wrapper = mountView()
    await flushPromises()

    await wrapper.find('#setting-conf_threshold').setValue('0.3')
    await wrapper.find('#setting-max_detections').setValue('500')
    expect(wrapper.findAll('.setting-field .badge').map((node) => node.text())).toEqual([
      '已修改',
      '已修改',
    ])

    await wrapper.find('form.settings-form').trigger('submit')
    await flushPromises()

    expect(mocks.put).toHaveBeenCalledTimes(1)
    const [path, payload] = mocks.put.mock.calls[0] as [string, Record<string, unknown>]
    expect(path).toBe('/system/settings')
    expect(payload).toEqual({ conf_threshold: 0.3, max_detections: 500 })
    expect(Object.keys(payload).sort()).toEqual(['conf_threshold', 'max_detections'])
    expect(Object.values(payload).every((value) => typeof value === 'number')).toBe(true)

    expect(mocks.toast).toHaveBeenCalledWith('系统参数已保存')
    expect(wrapper.find('[data-testid="settings-card"] [role="status"]').text()).toContain(
      '已保存 2 项系统参数',
    )
    expect(inputValue(wrapper, 'conf_threshold')).toBe('0.3')
    expect(inputValue(wrapper, 'max_detections')).toBe('500')
    expect(wrapper.findAll('.setting-field .badge')).toHaveLength(0)
  })

  it('前端校验范围与整数，非法输入拦截保存并展示错误；服务端失败时保留已编辑值', async () => {
    setupApi()
    mocks.put.mockRejectedValueOnce(new Error('保存失败：参数不合法'))
    const wrapper = mountView()
    await flushPromises()

    await wrapper.find('#setting-conf_threshold').setValue('1.5')
    expect(wrapper.find('[data-setting="conf_threshold"] .field-error').text()).toContain(
      '不能大于 0.95',
    )
    await wrapper.find('form.settings-form').trigger('submit')
    await flushPromises()
    expect(mocks.put).not.toHaveBeenCalled()
    expect(wrapper.find('.settings-form > [role="alert"]').text()).toContain('参数校验未通过')
    expect(wrapper.find('.settings-form > [role="alert"]').text()).toContain('不能大于 0.95')

    await wrapper.find('#setting-max_detections').setValue('5.5')
    await wrapper.find('#setting-conf_threshold').setValue('0.3')
    expect(
      wrapper.find('[data-setting="max_detections"] .field-error').text(),
    ).toContain('必须是整数')
    await wrapper.find('form.settings-form').trigger('submit')
    await flushPromises()
    expect(mocks.put).not.toHaveBeenCalled()

    await wrapper.find('#setting-max_detections').setValue('500')
    await wrapper.find('form.settings-form').trigger('submit')
    await flushPromises()
    expect(mocks.put).toHaveBeenCalledWith('/system/settings', {
      conf_threshold: 0.3,
      max_detections: 500,
    })
    expect(wrapper.find('.settings-form > [role="alert"]').text()).toContain(
      '保存失败：参数不合法',
    )
    // 保存失败后草稿仍保留用户的修改
    expect(inputValue(wrapper, 'conf_threshold')).toBe('0.3')
    expect(inputValue(wrapper, 'max_detections')).toBe('500')
    expect(wrapper.findAll('.setting-field .badge')).toHaveLength(2)
  })

  it('恢复默认值只填回草稿不提交，点击保存才提交修改后的默认值', async () => {
    setupApi()
    const wrapper = mountView()
    await flushPromises()

    await wrapper.find('#setting-conf_threshold').setValue('0.5')
    await wrapper.find('#setting-row_pitch').setValue('12')
    await wrapper.find('[data-action="restore-defaults"]').trigger('click')
    await flushPromises()

    expect(mocks.put).not.toHaveBeenCalled()
    expect(inputValue(wrapper, 'conf_threshold')).toBe('0.25')
    expect(inputValue(wrapper, 'row_pitch')).toBe('0')
    expect(wrapper.find('[data-testid="settings-card"] [role="status"]').text()).toContain(
      '已填入默认值，尚未保存',
    )

    // 草稿与已保存值一致时不会发起 PUT
    await wrapper.find('form.settings-form').trigger('submit')
    await flushPromises()
    expect(mocks.put).not.toHaveBeenCalled()

    // 修改一项后再恢复默认并保存
    await wrapper.find('#setting-conf_threshold').setValue('0.6')
    await wrapper.find('#setting-iou_threshold').setValue('0.6')
    await wrapper.find('[data-action="restore-defaults"]').trigger('click')
    await wrapper.find('#setting-conf_threshold').setValue('0.5')
    mocks.put.mockResolvedValue(makeSettingsPayload({ conf_threshold: 0.5 }))
    await wrapper.find('form.settings-form').trigger('submit')
    await flushPromises()

    expect(mocks.put).toHaveBeenCalledTimes(1)
    expect(mocks.put).toHaveBeenCalledWith('/system/settings', { conf_threshold: 0.5 })
  })

  it('恢复默认参数并清空测试记录：取消不调用，确认后 POST {confirm:true} 并刷新设置与模型', async () => {
    setupApi()
    const wrapper = mountView()
    await flushPromises()

    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    mocks.post.mockResolvedValue({ cleared_recognitions: 12 })
    await wrapper.find('[data-action="reset-system"]').trigger('click')
    await flushPromises()
    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(confirmSpy.mock.calls[0][0]).toContain('确定恢复默认参数并清空全部识别测试记录吗')
    expect(mocks.post).not.toHaveBeenCalled()

    confirmSpy.mockReturnValueOnce(true)
    mocks.get.mockClear()
    mocks.get.mockImplementation((path: string) => {
      if (path === '/system/model') return Promise.resolve(modelInfo)
      if (path === '/system/settings') {
        return Promise.resolve(makeSettingsPayload({ conf_threshold: 0.4 }))
      }
      return Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 })
    })
    await wrapper.find('#setting-conf_threshold').setValue('0.4')
    await wrapper.find('[data-action="reset-system"]').trigger('click')
    await flushPromises()

    expect(mocks.post).toHaveBeenCalledTimes(1)
    expect(mocks.post).toHaveBeenCalledWith('/system/reset', { confirm: true })
    const postedBody = mocks.post.mock.calls[0][1] as Record<string, unknown>
    expect(Object.keys(postedBody)).toEqual(['confirm'])
    expect(postedBody.confirm).toBe(true)
    expect(typeof postedBody.confirm).toBe('boolean')

    const refreshed = mocks.get.mock.calls.map(([path]) => path)
    expect(refreshed).toContain('/system/settings')
    expect(refreshed).toContain('/system/model')
    expect(wrapper.find('[data-testid="reset-card"] [role="status"]').text()).toContain(
      '已恢复默认参数并清空 12 条识别测试记录',
    )
    expect(mocks.toast).toHaveBeenCalledWith('已恢复默认参数并清空 12 条识别测试记录')
    // 重置后重新载入了设置，草稿与刷新后的值一致
    expect(inputValue(wrapper, 'conf_threshold')).toBe('0.4')
    expect(wrapper.findAll('.setting-field .badge')).toHaveLength(0)
  })

  it('模型未就绪时展示未就绪状态与模型卡错误，指标为空时显示暂无', async () => {
    setupApi({
      model: {
        model_name: 'YOLOv8n-dots',
        model_ready: false,
        engine: 'onnxruntime',
        classes: ['dot'],
        metrics: {},
        training: null,
        notes: '',
        card_error: '模型权重缺失，请先训练或指定模型路径',
      },
    })
    const wrapper = mountView()
    await flushPromises()

    const modelCard = wrapper.find('[data-testid="model-card"]')
    expect(modelCard.text()).toContain('模型未就绪')
    expect(modelCard.find('.model-card-error').text()).toContain('模型权重缺失')
    expect(modelCard.find('[data-metric="val"]').text()).toContain('暂无')
    expect(modelCard.find('[data-metric="test"]').text()).toContain('暂无')
    expect(modelCard.find('[data-metric="traditional"]').text()).toContain('暂无')
  })
})
