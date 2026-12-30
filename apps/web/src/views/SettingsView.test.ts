import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type DOMWrapper, type VueWrapper } from '@vue/test-utils'

import SettingsView from './SettingsView.vue'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('../api', () => ({
  api: { get: mocks.get, put: mocks.put },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: () => '',
}))

vi.mock('../ui', () => ({
  toast: mocks.toast,
}))

interface TileView {
  value: string
  raw: string
  missing: boolean
}

function tileMap(root: DOMWrapper<Element>): Record<string, TileView> {
  const result: Record<string, TileView> = {}
  for (const tile of root.findAll('.metric-tile')) {
    const label = tile.find('.metric-tile-label').text()
    result[label] = {
      value: tile.find('.metric-tile-value').text(),
      raw: tile.find('.metric-tile-raw').exists() ? tile.find('.metric-tile-raw').text() : '',
      missing: tile.classes().includes('is-missing'),
    }
  }
  return result
}

function sectionByTitle(wrapper: VueWrapper, title: string): DOMWrapper<Element> {
  const section = wrapper
    .findAll('section.card')
    .find((item) => item.find('.section-title').text().includes(title))
  if (!section) throw new Error(`未找到区块：${title}`)
  return section
}

function evalBlock(wrapper: VueWrapper, title: string): DOMWrapper<Element> {
  const block = wrapper
    .findAll('.eval-block')
    .find((item) => item.find('.sub-title').text().includes(title))
  if (!block) throw new Error(`未找到评估区块：${title}`)
  return block
}

async function mountSettings(card: unknown): Promise<VueWrapper> {
  mocks.get.mockImplementation((url: string) => {
    if (url === '/system/model') return Promise.resolve(card)
    return Promise.resolve({ status: 'ok', service: 'odplatform', version: '1.2.3' })
  })
  const wrapper = mount(SettingsView, {
    global: {
      stubs: { AppIcon: true, EmptyState: true },
    },
  })
  await flushPromises()
  return wrapper
}

const realLikeModelCard = {
  dataset: 'dsbi',
  model: 'braille-yolo',
  model_dir: 'models/dsbi/braille-yolo',
  num_classes: 3,
  classes: ['a', 'b', 'c'],
  created_at: '2026-06-01T10:00:00',
  source_run: 'run-20260601-100000',
  threshold: {
    selected: 0.12,
    effective: 0.12,
    override: null,
    is_overridden: false,
    criterion: 'f1',
    iou: 0.5,
    selected_metrics: {
      precision: 0.8,
      recall: 0.7,
      f1: 0.7467,
      localization_recall: 0.91,
      tp: 120,
      fp: 30,
      fn: 51,
    },
    fallback: false,
  },
  val: {
    metrics: {
      mAP50: 0.85,
      mAP50_95: 0.6,
      precision: 0.8,
      recall: 0.7,
      fitness: 0.654321,
    },
    source: 'runs/run-20260601-100000/val',
  },
  test: {
    run_id: 'run-20260602-100000',
    evaluated_at: '2026-06-02T10:00:00',
    threshold: 0.12,
    iou_threshold: 0.5,
    nms_iou: 0.5,
    metrics: {
      mAP50: 0.83,
      mAP50_95: 0.58,
    },
    overall: {
      images: 10,
      gt: 200,
      pred: 180,
      tp: 150,
      fp: 30,
      fn: 50,
      precision: 0.8333,
      recall: 0.75,
      f1: 0.7895,
      localization_recall: 0.9,
    },
    predictions: 'runs/run-20260602-100000/test/predictions.json',
    note: '测试集已冻结，不参与模型选择或阈值调参',
  },
}

afterEach(() => {
  mocks.get.mockReset()
  mocks.put.mockReset()
  mocks.toast.mockReset()
})

describe('SettingsView 指标映射与格式化', () => {
  it('按真实模型卡结构渲染 test.metrics、test.overall、selected_metrics 与 val.metrics', async () => {
    const wrapper = await mountSettings(realLikeModelCard)

    const testMetrics = tileMap(evalBlock(wrapper, '检测指标'))
    expect(Object.keys(testMetrics)).toEqual(['mAP@0.5', 'mAP@0.5:0.95'])
    expect(testMetrics['mAP@0.5']).toEqual({
      value: '83.00%',
      raw: '原始值 0.83（0–1）',
      missing: false,
    })
    expect(testMetrics['mAP@0.5:0.95']).toEqual({
      value: '58.00%',
      raw: '原始值 0.58（0–1）',
      missing: false,
    })
    expect(evalBlock(wrapper, '检测指标').text()).not.toContain('为空或缺失')

    const overall = tileMap(evalBlock(wrapper, '整体统计'))
    expect(Object.keys(overall)).toEqual([
      '图像数',
      'GT 框数',
      '预测框数',
      'TP（真正例）',
      'FP（假正例）',
      'FN（假负例）',
      'Precision（精确率）',
      'Recall（召回率）',
      'F1',
      '定位召回率',
    ])
    expect(overall['图像数']).toEqual({ value: '10', raw: '', missing: false })
    expect(overall['GT 框数']).toEqual({ value: '200', raw: '', missing: false })
    expect(overall['预测框数']).toEqual({ value: '180', raw: '', missing: false })
    expect(overall['TP（真正例）']).toEqual({ value: '150', raw: '', missing: false })
    expect(overall['FP（假正例）']).toEqual({ value: '30', raw: '', missing: false })
    expect(overall['FN（假负例）']).toEqual({ value: '50', raw: '', missing: false })
    expect(overall['Precision（精确率）']).toEqual({
      value: '83.33%',
      raw: '原始值 0.8333（0–1）',
      missing: false,
    })
    expect(overall['Recall（召回率）']).toEqual({
      value: '75.00%',
      raw: '原始值 0.75（0–1）',
      missing: false,
    })
    expect(overall['F1']).toEqual({
      value: '78.95%',
      raw: '原始值 0.7895（0–1）',
      missing: false,
    })
    expect(overall['定位召回率']).toEqual({
      value: '90.00%',
      raw: '原始值 0.9（0–1）',
      missing: false,
    })
    expect(evalBlock(wrapper, '整体统计').text()).not.toContain('为空或缺失')

    const thresholdTiles = tileMap(wrapper.find('.selected-metrics'))
    expect(Object.keys(thresholdTiles)).toEqual([
      'Precision（精确率）',
      'Recall（召回率）',
      'F1',
      '定位召回率',
      'TP（真正例）',
      'FP（假正例）',
      'FN（假负例）',
    ])
    expect(thresholdTiles['Precision（精确率）']).toEqual({
      value: '80.00%',
      raw: '原始值 0.8（0–1）',
      missing: false,
    })
    expect(thresholdTiles['Recall（召回率）']).toEqual({
      value: '70.00%',
      raw: '原始值 0.7（0–1）',
      missing: false,
    })
    expect(thresholdTiles['F1']).toEqual({
      value: '74.67%',
      raw: '原始值 0.7467（0–1）',
      missing: false,
    })
    expect(thresholdTiles['定位召回率']).toEqual({
      value: '91.00%',
      raw: '原始值 0.91（0–1）',
      missing: false,
    })
    expect(thresholdTiles['TP（真正例）']).toEqual({ value: '120', raw: '', missing: false })
    expect(thresholdTiles['FP（假正例）']).toEqual({ value: '30', raw: '', missing: false })
    expect(thresholdTiles['FN（假负例）']).toEqual({ value: '51', raw: '', missing: false })
    expect(wrapper.find('.selected-metrics').text()).not.toContain('selected_metrics 为空')

    const val = tileMap(sectionByTitle(wrapper, '验证集评估'))
    expect(Object.keys(val)).toEqual([
      'mAP@0.5',
      'mAP@0.5:0.95',
      'Precision（精确率）',
      'Recall（召回率）',
      'Fitness（综合适应度）',
    ])
    expect(val['mAP@0.5'].value).toBe('85.00%')
    expect(val['mAP@0.5:0.95'].value).toBe('60.00%')
    expect(val['Precision（精确率）'].value).toBe('80.00%')
    expect(val['Recall（召回率）'].value).toBe('70.00%')
    expect(val['Fitness（综合适应度）']).toEqual({
      value: '0.6543',
      raw: '原始值 0.6543',
      missing: false,
    })

    wrapper.unmount()
  })

  it('部分指标缺失时显示占位符而不是误报整组为空，计数 0 仍有效', async () => {
    const wrapper = await mountSettings({
      ...realLikeModelCard,
      threshold: {
        ...realLikeModelCard.threshold,
        selected_metrics: {
          recall: 0.7,
          localization_recall: 0.9,
          tp: 3,
          fp: 0,
        },
      },
      test: {
        ...realLikeModelCard.test,
        metrics: { mAP50: 0.83 },
        overall: {
          images: 10,
          pred: 180,
          localization_recall: 0.9,
          precision: null,
          f1: 'not-a-number',
        },
      },
    })

    const testMetrics = tileMap(evalBlock(wrapper, '检测指标'))
    expect(testMetrics['mAP@0.5']).toEqual({
      value: '83.00%',
      raw: '原始值 0.83（0–1）',
      missing: false,
    })
    expect(testMetrics['mAP@0.5:0.95']).toEqual({
      value: '—',
      raw: '未记录',
      missing: true,
    })
    expect(evalBlock(wrapper, '检测指标').text()).not.toContain('为空或缺失')

    const overall = tileMap(evalBlock(wrapper, '整体统计'))
    expect(Object.keys(overall)).toHaveLength(10)
    expect(overall['图像数']).toEqual({ value: '10', raw: '', missing: false })
    expect(overall['预测框数']).toEqual({ value: '180', raw: '', missing: false })
    expect(overall['定位召回率']).toEqual({
      value: '90.00%',
      raw: '原始值 0.9（0–1）',
      missing: false,
    })
    expect(overall['Precision（精确率）']).toEqual({ value: '—', raw: '未记录', missing: true })
    expect(overall['F1']).toEqual({ value: '—', raw: '未记录', missing: true })
    expect(overall['GT 框数']).toEqual({ value: '—', raw: '未记录', missing: true })
    expect(evalBlock(wrapper, '整体统计').text()).not.toContain('为空或缺失')

    const thresholdTiles = tileMap(wrapper.find('.selected-metrics'))
    expect(thresholdTiles['Recall（召回率）'].value).toBe('70.00%')
    expect(thresholdTiles['定位召回率'].value).toBe('90.00%')
    expect(thresholdTiles['TP（真正例）']).toEqual({ value: '3', raw: '', missing: false })
    expect(thresholdTiles['FP（假正例）']).toEqual({ value: '0', raw: '', missing: false })
    expect(thresholdTiles['Precision（精确率）']).toEqual({
      value: '—',
      raw: '未记录',
      missing: true,
    })
    expect(thresholdTiles['FN（假负例）']).toEqual({ value: '—', raw: '未记录', missing: true })
    expect(wrapper.find('.selected-metrics').text()).not.toContain('selected_metrics 为空')

    wrapper.unmount()
  })

  it('test.metrics 为空但 test.overall 有数据时只提示检测指标为空', async () => {
    const wrapper = await mountSettings({
      ...realLikeModelCard,
      threshold: { ...realLikeModelCard.threshold, selected_metrics: null },
      test: {
        ...realLikeModelCard.test,
        metrics: {},
        overall: { images: 10, gt: 200, pred: 180, localization_recall: 0.9 },
      },
    })

    const metricsBlock = evalBlock(wrapper, '检测指标')
    expect(metricsBlock.find('.metric-tile').exists()).toBe(false)
    expect(metricsBlock.text()).toContain('test.metrics 为空或缺失')

    const overallBlock = evalBlock(wrapper, '整体统计')
    const overall = tileMap(overallBlock)
    expect(overall['预测框数']).toEqual({ value: '180', raw: '', missing: false })
    expect(overall['定位召回率'].value).toBe('90.00%')
    expect(overallBlock.text()).not.toContain('test.overall 为空或缺失')

    const selected = wrapper.find('.selected-metrics')
    expect(selected.find('.metric-tile').exists()).toBe(false)
    expect(selected.text()).toContain('threshold.selected_metrics 为空')

    wrapper.unmount()
  })
})
