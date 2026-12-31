import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import RecognitionResult from './RecognitionResult.vue'
import type { RecognitionRecord } from '../types'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
  blob: vi.fn(),
  download: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('../api', () => ({
  api: {
    get: mocks.get,
    post: mocks.post,
    patch: mocks.patch,
    put: mocks.put,
    delete: mocks.delete,
    blob: mocks.blob,
    download: mocks.download,
  },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: () => '',
}))

vi.mock('../ui', () => ({ toast: mocks.toast }))

const AuthImageStub = defineComponent({
  name: 'AuthImage',
  props: {
    src: { type: String, default: '' },
    alt: { type: String, default: '' },
  },
  setup(props) {
    return () =>
      h('div', {
        class: 'auth-image-stub',
        'data-src': props.src,
        'data-alt': props.alt,
      })
  },
})

function makeRecord(overrides: Partial<RecognitionRecord> = {}): RecognitionRecord {
  return {
    id: 7,
    title: '第一课',
    original_filename: 'lesson.png',
    status: 'completed',
    proofread: false,
    dot_count: 12,
    cell_count: 3,
    line_count: 2,
    suspected_count: 3,
    warning_count: 2,
    image_url: '/api/recognitions/7/media/original',
    annotated_url: '/api/recognitions/7/media/annotated',
    preprocessed_url: '/api/recognitions/7/media/preprocessed',
    quality: {
      ok: false,
      issues: ['图像偏暗，可能影响凸点识别', '图像倾斜约 3.20°'],
      framing_issues: ['右侧边缘可能被裁切'],
      skew_angle_deg: 3.2,
      deskew_applied_deg: -3.2,
      width: 1200,
      height: 800,
    },
    result: {
      preprocess: {
        width: 1200,
        height: 800,
        skew_angle_deg: 3.2,
        deskew_applied: true,
      },
      detection: {
        engine: 'dot_model',
        candidate_count: 30,
        detected_count: 12,
      },
      dots: [
        {
          index: 0,
          x: 101.24,
          y: 50.06,
          confidence: 0.9123,
          source: 'dot_model',
          status: 'matched',
          line: 1,
          column: 1,
          cell_index: 0,
          slot: 1,
        },
        {
          index: 1,
          x: 118.8,
          y: 50.2,
          confidence: 0.784,
          source: 'traditional',
          status: 'matched',
          line: 2,
          column: 3,
          cell_index: 2,
          slot: 4,
        },
      ],
      stats: {
        dot_count: 12,
        cell_count: 3,
        line_count: 2,
        suspected_missing_slots: 3,
      },
      lines: [
        { line: 1 },
        { line: 2, suspected_missing: [4] },
      ],
      cells: [
        {
          line: 1,
          column: 2,
          cell_index: 1,
          label: 'dots-13',
          confidence: 0.62,
          status: 'suspect_missing',
          suspected_slots: [2, 5],
          suspicion_sources: { '2': '低置信度检测 0.41', '5': '局部凸点响应 3.2' },
          reasons: ['槽位2疑似漏检（低置信度检测 0.41）'],
        },
        {
          line: 1,
          column: 1,
          cell_index: 0,
          label: 'dots-1',
          confidence: 0.9,
          status: 'detected',
          suspected_slots: [],
        },
        {
          line: 2,
          column: 1,
          cell_index: 0,
          label: 'dots-3',
          confidence: 0.8,
          status: 'detected',
          suspected_slots: [],
        },
      ],
      tokens: [
        {
          index: 0,
          kind: 'syllable',
          line: 1,
          label: 'ni3',
          pinyin: 'ni',
          text: '',
          selected_char: '',
          suspicious: false,
          confidence: 0.91,
          candidates: [{ char: '你' }, { char: '尼' }],
        },
        {
          index: 1,
          kind: 'syllable',
          line: 1,
          label: 'hao3',
          pinyin: 'hao',
          text: '',
          selected_char: '',
          suspicious: true,
          cells: [0],
          reasons: ['所在盲符格存在疑似漏点'],
          candidates: [{ char: '好' }, { char: '号' }],
        },
        {
          index: 2,
          kind: 'number',
          line: 2,
          label: 'num-2',
          pinyin: '',
          text: '2',
          selected_char: '',
          suspicious: false,
          confidence: 0.88,
        },
        {
          index: 3,
          kind: 'punctuation',
          line: 2,
          label: 'period',
          pinyin: '',
          text: '。',
          selected_char: '',
          suspicious: false,
          confidence: 0.97,
        },
        {
          index: 4,
          kind: 'syllable',
          line: 2,
          label: 'ma5',
          pinyin: 'ma',
          text: '',
          selected_char: '',
          suspicious: false,
          confidence: 0.8,
          candidates: [],
        },
        {
          index: 5,
          kind: 'letter',
          line: 2,
          label: 'abc',
          pinyin: '',
          text: 'ABC',
          selected_char: '',
          suspicious: false,
          confidence: 0.84,
          candidates: [{ char: '甲' }],
        },
      ],
    },
    created_at: '2026-12-31T10:00:00',
    updated_at: '2026-12-31T10:01:00',
    ...overrides,
  }
}

function mountResult(record: RecognitionRecord = makeRecord()) {
  return mount(RecognitionResult, {
    props: { record },
    global: {
      stubs: { AuthImage: AuthImageStub },
    },
  })
}

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset())
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('RecognitionResult 识别结果展示', () => {
  it('展示质量提醒、统计卡片、疑似漏检列表、按行分组 token 与图片切换', async () => {
    const wrapper = mountResult()

    // 质量提醒卡片：不阻断结果，合并 issues 与 framing_issues 并展示尺寸/倾斜/纠偏
    const quality = wrapper.find('[data-testid="quality-card"]')
    expect(quality.classes()).toContain('is-warn')
    expect(quality.text()).toContain('图像质量提醒')
    expect(quality.text()).toContain('图像偏暗，可能影响凸点识别')
    expect(quality.text()).toContain('图像倾斜约 3.20°')
    expect(quality.text()).toContain('右侧边缘可能被裁切')
    expect(quality.text()).toContain('1200 × 800 像素')
    expect(quality.text()).toContain('3.20°')
    expect(quality.text()).toContain('已纠偏 -3.20°')

    // 统计卡片优先展示 record 上的统计字段
    const statCards = wrapper.findAll('.stat-grid .stat-card')
    expect(statCards.map((card) => card.find('span').text())).toEqual([
      '凸点数',
      '盲符格数',
      '行数',
      '疑似漏点数',
      '质量提示数',
    ])
    expect(statCards.map((card) => card.find('strong').text())).toEqual(['12', '3', '2', '3', '2'])
    expect(statCards[3].classes()).toContain('is-warn')
    expect(statCards[4].classes()).toContain('is-alert')

    // 疑似漏检：cell 级列出槽位、suspicious、confidence、来源；line 级（不同行）也列出并去重
    const suspected = wrapper.findAll('[data-testid="suspected-item"]')
    expect(suspected).toHaveLength(2)
    expect(suspected[0].text()).toContain('第 1 行')
    expect(suspected[0].text()).toContain('第 2 格')
    expect(suspected[0].text()).toContain('suspicious：是')
    expect(suspected[0].text()).toContain('confidence：62.0%')
    expect(suspected[0].text()).toContain('槽位 2')
    expect(suspected[0].text()).toContain('槽位 5')
    expect(suspected[0].text()).toContain('槽位 2：低置信度检测 0.41')
    expect(suspected[1].text()).toContain('第 2 行')
    expect(suspected[1].text()).toContain('槽位 4')
    expect(suspected[1].text()).toContain('行级疑似漏点提醒')

    // 按 line 分组，token 字段齐全
    const lineGroups = wrapper.findAll('.line-group')
    expect(lineGroups).toHaveLength(2)
    expect(lineGroups[0].attributes('data-line')).toBe('1')
    expect(lineGroups[0].findAll('.token-card')).toHaveLength(2)
    expect(lineGroups[1].attributes('data-line')).toBe('2')
    expect(lineGroups[1].findAll('.token-card')).toHaveLength(4)

    const token0 = wrapper.find('[data-token-index="0"]')
    expect(token0.classes()).not.toContain('is-suspicious')
    expect(token0.text()).toContain('label：ni3')
    expect(token0.text()).toContain('kind：syllable')
    expect(token0.text()).toContain('置信度 91.0%')
    expect(token0.text()).toContain('suspicious：否')
    expect(token0.text()).toContain('selected_char：—')
    expect(token0.text()).toContain('常用字候选（人工点选）')
    expect(token0.findAll('.candidate-btn').map((btn) => btn.text())).toEqual(['你', '尼'])

    // 未直接提供 token.confidence 时按 cells 索引回退到盲符格平均置信度
    const token1 = wrapper.find('[data-token-index="1"]')
    expect(token1.classes()).toContain('is-suspicious')
    expect(token1.text()).toContain('label：hao3')
    expect(token1.text()).toContain('置信度 62.0%')
    expect(token1.text()).toContain('suspicious · 疑似漏检')
    expect(token1.text()).toContain('suspicious：是')
    expect(token1.text()).toContain('所在盲符格存在疑似漏点')

    const token2 = wrapper.find('[data-token-index="2"]')
    expect(token2.text()).toContain('数字')
    expect(token2.text()).toContain('kind：number')
    expect(token2.text()).toContain('label：num-2')
    expect(token2.text()).toContain('置信度 88.0%')
    expect(token2.find('.candidate-block').exists()).toBe(false)

    const token3 = wrapper.find('[data-token-index="3"]')
    expect(token3.text()).toContain('标点')
    expect(token3.text()).toContain('kind：punctuation')

    // syllable 无候选时显示空态；非 syllable 不渲染候选区
    const token4 = wrapper.find('[data-token-index="4"]')
    expect(token4.text()).toContain('暂无常用字候选')
    const token5 = wrapper.find('[data-token-index="5"]')
    expect(token5.text()).toContain('字母')
    expect(token5.find('.candidate-block').exists()).toBe(false)
    expect(
      (token5.find('[aria-label="第 6 个 token 的拼音"]').element as HTMLInputElement).value,
    ).toBe('')

    // 预处理与凸点定位：预处理摘要、逐点坐标/置信度/槽位/来源
    const summary = wrapper.find('[data-testid="preprocess-summary"]')
    expect(summary.text()).toContain('1200 × 800 像素')
    expect(summary.text()).toContain('3.20°')
    expect(summary.text()).toContain('已纠偏 -3.20°')
    expect(summary.text()).toContain('dot_model')
    const dotRows = wrapper.findAll('[data-testid="dot-row"]')
    expect(dotRows).toHaveLength(2)
    expect(dotRows[0].text()).toContain('(101.2, 50.1)')
    expect(dotRows[0].text()).toContain('0.912')
    expect(dotRows[0].text()).toContain('第 1 行 · 第 1 格 · 槽位 1')
    expect(dotRows[0].text()).toContain('YOLO 凸点模型')
    expect(dotRows[1].text()).toContain('(118.8, 50.2)')
    expect(dotRows[1].text()).toContain('0.784')
    expect(dotRows[1].text()).toContain('第 2 行 · 第 3 格 · 槽位 4')
    expect(dotRows[1].text()).toContain('传统图像处理')
    expect(wrapper.find('[data-testid="dots-pager"]').exists()).toBe(false)

    // 图片查看：原图 / 预处理图 / 标注图 / 并排，AuthImage 拿到受保护接口地址
    expect(wrapper.find('[data-media-panel="original"]').exists()).toBe(true)
    expect(wrapper.find('[data-media-panel="annotated"]').exists()).toBe(false)
    expect(wrapper.find('[data-media-panel="preprocessed"]').exists()).toBe(false)
    expect(wrapper.find('[data-media-panel="original"] .auth-image-stub').attributes('data-src')).toBe(
      '/api/recognitions/7/media/original',
    )

    await wrapper.find('[data-media="preprocessed"]').trigger('click')
    expect(wrapper.findAll('.media-panel')).toHaveLength(1)
    expect(wrapper.find('[data-media-panel="original"]').exists()).toBe(false)
    expect(wrapper.find('[data-media-panel="annotated"]').exists()).toBe(false)
    expect(
      wrapper.find('[data-media-panel="preprocessed"] .auth-image-stub').attributes('data-src'),
    ).toBe('/api/recognitions/7/media/preprocessed')

    await wrapper.find('[data-media="both"]').trigger('click')
    const panels = wrapper.findAll('.media-panel')
    expect(panels).toHaveLength(2)
    expect(wrapper.find('[data-media-panel="annotated"] .auth-image-stub').attributes('data-src')).toBe(
      '/api/recognitions/7/media/annotated',
    )

    await wrapper.find('[data-media="annotated"]').trigger('click')
    expect(wrapper.find('[data-media-panel="original"]').exists()).toBe(false)
    expect(wrapper.find('[data-media-panel="preprocessed"]').exists()).toBe(false)
    expect(wrapper.find('[data-media-panel="annotated"]').exists()).toBe(true)

    await wrapper.find('[data-action="show-preprocessed"]').trigger('click')
    expect(wrapper.find('[data-media="preprocessed"]').attributes('aria-selected')).toBe('true')
    expect(wrapper.find('[data-media-panel="preprocessed"]').exists()).toBe(true)

    await wrapper.find('.suspected-card .btn-ghost').trigger('click')
    expect(wrapper.find('[data-media="annotated"]').attributes('aria-selected')).toBe('true')
  })

  it('质量正常时显示良好且疑似漏点为空态', () => {
    const record = makeRecord({
      quality: { ok: true, issues: [], framing_issues: [], skew_angle_deg: 0.1, deskew_applied_deg: 0 },
      suspected_count: 0,
      warning_count: 0,
      result: {
        stats: { dot_count: 6, cell_count: 1, line_count: 1, suspected_missing_slots: 0 },
        lines: [{ line: 1 }],
        cells: [{ line: 1, column: 1, confidence: 0.9, status: 'detected', suspected_slots: [] }],
        tokens: [
          {
            kind: 'syllable',
            line: 1,
            pinyin: 'de',
            text: '',
            suspicious: false,
            confidence: 0.9,
            candidates: [{ char: '的' }],
          },
        ],
      },
    })
    const wrapper = mountResult(record)
    const quality = wrapper.find('[data-testid="quality-card"]')
    expect(quality.classes()).toContain('is-ok')
    expect(quality.text()).toContain('图像质量良好')
    expect(quality.text()).toContain('未纠偏')
    expect(wrapper.find('.suspected-empty').text()).toContain('未发现疑似漏点')
    expect(wrapper.find('[data-token-index="0"]').find('.candidate-btn').text()).toBe('的')
    // 实际接口 token 只有 labels 数组时也能展示
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('label：—')
  })
})

describe('RecognitionResult 人工点选与校对保存', () => {
  it('候选字点选切换/取消，手动编辑拼音与文本，保存时只提交修改过的 token', async () => {
    const record = makeRecord()
    const updated: RecognitionRecord = { ...record, proofread: true, title: '第一课（已校对）' }
    mocks.patch.mockResolvedValue(updated)
    const wrapper = mountResult(record)

    // 点选候选字：选中 -> 切换 -> 再次点击取消 -> 重新选中
    const token0Buttons = () => wrapper.findAll('[data-token-index="0"] .candidate-btn')
    expect(token0Buttons()[0].attributes('aria-pressed')).toBe('false')
    await token0Buttons()[0].trigger('click')
    expect(token0Buttons()[0].classes()).toContain('is-active')
    expect(token0Buttons()[0].attributes('aria-pressed')).toBe('true')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('selected_char：你')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('已选：你')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('人工点选：你')

    await token0Buttons()[1].trigger('click')
    expect(token0Buttons()[0].attributes('aria-pressed')).toBe('false')
    expect(token0Buttons()[1].attributes('aria-pressed')).toBe('true')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('selected_char：尼')

    await token0Buttons()[1].trigger('click')
    expect(token0Buttons()[1].attributes('aria-pressed')).toBe('false')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('selected_char：—')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('尚未点选，保留拼音')

    await token0Buttons()[0].trigger('click')
    const token1Buttons = wrapper.findAll('[data-token-index="1"] .candidate-btn')
    expect(token1Buttons.map((btn) => btn.text())).toEqual(['好', '号'])
    await token1Buttons[0].trigger('click')

    // 手动编辑任意 token 的拼音 / 文本，并修改标题
    await wrapper.find('input[aria-label="第 1 个 token 的拼音"]').setValue('ní')
    await wrapper.find('input[aria-label="第 3 个 token 的文本"]').setValue('3')
    await wrapper.find('input[aria-label="识别记录标题"]').setValue('第一课（已校对）')

    expect(wrapper.find('.save-hint').text()).toContain('有未保存的修改：3 处 token 修改、标题已修改')

    await wrapper.find('[data-action="save-proofread"]').trigger('click')
    await flushPromises()

    expect(mocks.patch).toHaveBeenCalledTimes(1)
    expect(mocks.patch).toHaveBeenCalledWith('/recognitions/7', {
      token_edits: [
        { index: 0, pinyin: 'ní', selected_char: '你' },
        { index: 1, selected_char: '好' },
        { index: 2, text: '3' },
      ],
      mark_proofread: true,
      title: '第一课（已校对）',
    })

    const emitted = wrapper.emitted('updated')
    expect(emitted).toBeTruthy()
    expect(emitted?.[0]).toEqual([updated])
    expect(wrapper.text()).toContain('已校对')
    expect(wrapper.find('.save-hint').text()).toContain('当前没有未保存的修改')
    expect(mocks.toast).toHaveBeenCalledWith('校对已保存，并已标记为已校对')
  })

  it('标记为已校对与取消已校对只提交 mark_proofread，且可取消候选点选', async () => {
    const record = makeRecord()
    mocks.patch.mockResolvedValueOnce({ ...record, proofread: true })
    mocks.patch.mockResolvedValueOnce({ ...record, proofread: false })
    const wrapper = mountResult(record)

    // 未修改时通过取消点选按钮清除已选候选
    await wrapper.findAll('[data-token-index="0"] .candidate-btn')[0].trigger('click')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('selected_char：你')
    await wrapper.find('[data-token-index="0"] .candidate-selected .link-btn').trigger('click')
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('selected_char：—')

    const toggle = wrapper.find('[data-action="toggle-proofread"]')
    expect(toggle.text()).toContain('标记为已校对')
    await toggle.trigger('click')
    await flushPromises()
    expect(mocks.patch).toHaveBeenNthCalledWith(1, '/recognitions/7', {
      token_edits: [],
      mark_proofread: true,
    })
    expect(wrapper.find('[data-action="toggle-proofread"]').text()).toContain('取消已校对')

    await wrapper.find('[data-action="toggle-proofread"]').trigger('click')
    await flushPromises()
    expect(mocks.patch).toHaveBeenNthCalledWith(2, '/recognitions/7', {
      token_edits: [],
      mark_proofread: false,
    })
    expect(wrapper.find('[data-action="toggle-proofread"]').text()).toContain('标记为已校对')
    expect(wrapper.emitted('updated')).toHaveLength(2)
  })

  it('保存校对失败时展示错误并保留未保存的编辑', async () => {
    mocks.patch.mockRejectedValue(new Error('token 索引不存在'))
    const wrapper = mountResult()
    await wrapper.find('input[aria-label="第 3 个 token 的文本"]').setValue('9')
    await wrapper.find('[data-action="save-proofread"]').trigger('click')
    await flushPromises()

    const alert = wrapper.find('[role="alert"]')
    expect(alert.exists()).toBe(true)
    expect(alert.text()).toContain('token 索引不存在')
    expect(
      (wrapper.find('input[aria-label="第 3 个 token 的文本"]').element as HTMLInputElement).value,
    ).toBe('9')
    expect(wrapper.find('.save-hint').text()).toContain('有未保存的修改：1 处 token 修改')
    expect(wrapper.emitted('updated')).toBeUndefined()
  })

  it('旧记录缺少预处理图和凸点坐标时展示空态并隐藏预处理图签', () => {
    const record = makeRecord({
      preprocessed_url: null,
      result: {
        stats: { dot_count: 0, cell_count: 0, line_count: 0, suspected_missing_slots: 0 },
        tokens: [],
      },
    })
    const wrapper = mountResult(record)
    expect(wrapper.find('[data-media="preprocessed"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="preprocess-summary"]').text()).toContain('1200 × 800 像素')
    expect(wrapper.find('[data-testid="preprocess-summary"]').text()).toContain('检测引擎—')
    expect(wrapper.find('[data-testid="preprocessed-missing"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="dots-empty"]').text()).toContain('没有可用的凸点定位坐标')
    expect(wrapper.find('[data-testid="dot-row"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="dots-pager"]').exists()).toBe(false)
  })

  it('凸点坐标表每页 20 条，翻页与切换记录后回到第一页', async () => {
    const dots = Array.from({ length: 45 }, (_, index) => ({
      index,
      x: index + 0.5,
      y: 100 + index,
      confidence: 0.5 + index / 100,
      source: index % 2 === 0 ? 'dot_model' : 'traditional',
      status: 'matched',
      line: 1,
      column: index + 1,
      cell_index: index,
      slot: 1,
    }))
    const base = makeRecord()
    const record = makeRecord({
      result: { ...base.result, dots },
    })
    const wrapper = mountResult(record)

    expect(wrapper.findAll('[data-testid="dot-row"]')).toHaveLength(20)
    const pager = wrapper.find('[data-testid="dots-pager"]')
    expect(pager.text()).toContain('共 45 个凸点，第 1 / 3 页')
    expect(wrapper.find('[data-action="dots-prev"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-action="dots-next"]').attributes('disabled')).toBeUndefined()

    await wrapper.find('[data-action="dots-next"]').trigger('click')
    expect(wrapper.find('[data-testid="dots-pager"]').text()).toContain('第 2 / 3 页')
    const page2 = wrapper.findAll('[data-testid="dot-row"]')
    expect(page2).toHaveLength(20)
    expect(page2[0].text()).toContain('(20.5, 120.0)')
    expect(page2[0].text()).toContain('0.700')

    await wrapper.find('[data-action="dots-next"]').trigger('click')
    expect(wrapper.find('[data-testid="dots-pager"]').text()).toContain('第 3 / 3 页')
    expect(wrapper.findAll('[data-testid="dot-row"]')).toHaveLength(5)
    expect(wrapper.find('[data-action="dots-next"]').attributes('disabled')).toBeDefined()

    await wrapper.find('[data-action="dots-prev"]').trigger('click')
    expect(wrapper.find('[data-testid="dots-pager"]').text()).toContain('第 2 / 3 页')

    await wrapper.setProps({ record: { ...record, id: 8, title: '另一份记录' } })
    expect(wrapper.find('[data-testid="dots-pager"]').text()).toContain('第 1 / 3 页')
    expect(wrapper.findAll('[data-testid="dot-row"]')[0].text()).toContain('(0.5, 100.0)')
  })
})

describe('RecognitionResult 重新识别、删除与导出', () => {
  it('重新识别切换到新记录并重置草稿，删除记录二次确认后通知父组件', async () => {
    const record = makeRecord()
    const newRecord: RecognitionRecord = {
      ...record,
      id: 8,
      title: '重新识别结果',
      proofread: false,
      result: {
        stats: { dot_count: 6, cell_count: 1, line_count: 1, suspected_missing_slots: 0 },
        lines: [{ line: 1 }],
        cells: [{ line: 1, column: 1, confidence: 0.95, status: 'detected', suspected_slots: [] }],
        tokens: [
          {
            kind: 'syllable',
            line: 1,
            pinyin: 'shi',
            text: '',
            selected_char: '',
            suspicious: false,
            confidence: 0.95,
            candidates: [{ char: '是' }, { char: '时' }],
          },
        ],
      },
    }
    mocks.post.mockResolvedValue(newRecord)
    mocks.delete.mockResolvedValue({ deleted: true, id: 8 })
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const wrapper = mountResult(record)

    await wrapper.find('input[aria-label="第 3 个 token 的文本"]').setValue('99')
    await wrapper.find('[data-action="rerun"]').trigger('click')
    await flushPromises()

    expect(mocks.post).toHaveBeenCalledWith('/recognitions/7/rerun')
    expect(wrapper.emitted('updated')?.[0]).toEqual([newRecord])
    expect(wrapper.text()).toContain('RECOGNITION #8')
    expect((wrapper.find('input[aria-label="识别记录标题"]').element as HTMLInputElement).value).toBe(
      '重新识别结果',
    )
    const cards = wrapper.findAll('.token-card')
    expect(cards).toHaveLength(1)
    expect(cards[0].find('.candidate-btn').text()).toBe('是')
    expect(wrapper.find('.save-hint').text()).toContain('当前没有未保存的修改')

    // 删除前取消确认：不调用接口也不派发 deleted
    confirmSpy.mockReturnValueOnce(false)
    await wrapper.find('[data-action="delete"]').trigger('click')
    await flushPromises()
    expect(mocks.delete).not.toHaveBeenCalled()
    expect(wrapper.emitted('deleted')).toBeUndefined()

    confirmSpy.mockReturnValueOnce(true)
    await wrapper.find('[data-action="delete"]').trigger('click')
    await flushPromises()
    expect(mocks.delete).toHaveBeenCalledWith('/recognitions/8')
    expect(wrapper.emitted('deleted')?.[0]).toEqual([8])
    expect(mocks.toast).toHaveBeenCalledWith('识别记录已删除')
  })

  it('TXT / DOCX / 标注图导出调用带凭证的 download 接口及默认文件名', async () => {
    mocks.download.mockResolvedValue(undefined)
    const wrapper = mountResult()

    await wrapper.find('[data-export="txt"]').trigger('click')
    await flushPromises()
    expect(mocks.download).toHaveBeenLastCalledWith('/recognitions/7/export/txt', 'recognition-7.txt')

    await wrapper.find('[data-export="docx"]').trigger('click')
    await flushPromises()
    expect(mocks.download).toHaveBeenLastCalledWith('/recognitions/7/export/docx', 'recognition-7.docx')

    await wrapper.find('[data-export="annotation"]').trigger('click')
    await flushPromises()
    expect(mocks.download).toHaveBeenLastCalledWith(
      '/recognitions/7/export/annotation',
      'recognition-7-annotated.png',
    )
    expect(mocks.download).toHaveBeenCalledTimes(3)
    expect(mocks.toast).toHaveBeenCalledWith('TXT 文本导出已开始')
    expect(mocks.toast).toHaveBeenCalledWith('Word 文档导出已开始')
    expect(mocks.toast).toHaveBeenCalledWith('标注图 PNG导出已开始')
  })

  it('导出失败时在页面提示错误', async () => {
    mocks.download.mockRejectedValue(new Error('导出服务不可用'))
    const wrapper = mountResult()
    await wrapper.find('[data-export="txt"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('导出服务不可用')
    expect(mocks.toast).not.toHaveBeenCalled()
  })
})
