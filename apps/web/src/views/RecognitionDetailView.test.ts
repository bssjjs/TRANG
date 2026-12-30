import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'

import type { RecognitionDetail } from '../types'
import RecognitionDetailView from './RecognitionDetailView.vue'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
  post: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('../api', () => ({
  api: { get: mocks.get, patch: mocks.patch, post: mocks.post },
  errorMessage: (error: unknown) => (error instanceof Error ? error.message : String(error)),
  errorHint: () => '',
}))
vi.mock('../router', () => ({ navigate: mocks.navigate }))
vi.mock('../ui', () => ({ toast: mocks.toast }))

const AuthImageStub = defineComponent({
  name: 'AuthImage',
  props: {
    src: { type: String, default: '' },
    alt: { type: String, default: '' },
  },
  emits: ['load'],
  setup(props, { emit }) {
    return () =>
      h('div', { class: 'auth-image' }, [
        h('img', {
          src: props.src || undefined,
          alt: props.alt,
          onLoad: () => emit('load', { naturalWidth: 1000, naturalHeight: 2000 }),
        }),
      ])
  },
})

function makeRecord(overrides: Partial<RecognitionDetail> = {}): RecognitionDetail {
  return {
    id: 1,
    title: '测试识别记录',
    original_filename: 'test.jpg',
    status: 'completed',
    review_status: 'auto',
    student: { id: 1, name: '小明', class_name: '一班' },
    threshold: 0.1555,
    use_textbook: false,
    textbook_id: null,
    summary: {
      line_count: 2,
      suspicious_lines: 1,
      suspicious_tokens: 1,
      changed_lines: 0,
      char_count: 4,
    },
    note: '',
    error_message: null,
    width: 1000,
    height: 2000,
    quality: {
      ok: true,
      width: 1000,
      height: 2000,
      blur_score: 12.3,
      mean_brightness: 120,
      contrast: 30,
      skew_angle_deg: 0.2,
      polarity: 'dark',
      issues: [],
    },
    runs: {},
    images: {
      original: '/api/recognitions/1/media/original',
      annotated: '/api/recognitions/1/media/annotated',
      enhanced: '/api/recognitions/1/media/enhanced',
      binary: '/api/recognitions/1/media/binary',
    },
    lines: [
      {
        line: 1,
        text: '盲文',
        original: '盲文',
        suspicious: true,
        suspicious_tokens: [
          {
            text: '盲',
            pinyin: 'mang',
            labels: ['同音'],
            reasons: ['同音候选'],
            box: [30, 30, 80, 70],
            cell_boxes: [],
          },
        ],
        changed: false,
        boxes: [],
        line_box: [10, 20, 500, 80],
      },
      {
        line: 2,
        text: '测试',
        original: '测试',
        suspicious: false,
        suspicious_tokens: [],
        changed: false,
        boxes: [],
        line_box: [10, 120, 500, 180],
      },
    ],
    created_by: { id: 1, display_name: '老师' },
    created_at: '2026-12-30T10:00:00',
    updated_at: '2026-12-30T10:00:00',
    ...overrides,
  }
}

let wrapper: VueWrapper | null = null

async function mountView(record: RecognitionDetail = makeRecord()): Promise<VueWrapper> {
  mocks.get.mockImplementation((path: string) =>
    path === '/textbooks' ? Promise.resolve({ items: [] }) : Promise.resolve(record),
  )
  wrapper = mount(RecognitionDetailView, {
    props: { id: '1' },
    attachTo: document.body,
    global: {
      stubs: {
        AuthImage: AuthImageStub,
        AppIcon: true,
        EmptyState: true,
      },
    },
  })
  await flushPromises()
  await nextTick()
  return wrapper
}

async function loadImage(view: VueWrapper): Promise<void> {
  const stage = view.find('.viewer-stage').element as HTMLElement
  const img = view.find('.auth-image img').element as HTMLImageElement
  const rect = {
    left: 0,
    top: 0,
    width: 400,
    height: 600,
    right: 400,
    bottom: 600,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  } as DOMRect
  vi.spyOn(stage, 'getBoundingClientRect').mockReturnValue(rect)
  vi.spyOn(img, 'getBoundingClientRect').mockReturnValue(rect)
  Object.defineProperty(img, 'complete', { value: true, configurable: true })
  Object.defineProperty(img, 'naturalWidth', { value: 1000, configurable: true })
  Object.defineProperty(img, 'naturalHeight', { value: 2000, configurable: true })
  img.dispatchEvent(new Event('load'))
  await flushPromises()
  await nextTick()
  await nextTick()
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    callback(0)
    return 1
  })
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  HTMLElement.prototype.scrollIntoView = vi.fn()
  HTMLElement.prototype.scrollTo = vi.fn() as unknown as typeof HTMLElement.prototype.scrollTo
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('RecognitionDetailView 数值与媒体页签', () => {
  it('阈值显示与四舍五入口径一致，不再截成两位', async () => {
    const view = await mountView()
    expect(view.text()).toContain('阈值 0.1555')
    expect(view.text()).not.toContain('阈值 0.16')
  })

  it('媒体页签支持方向键/Home/End 切换并同步 aria 与焦点', async () => {
    const view = await mountView()
    expect(view.findAll('[role="tab"]')).toHaveLength(4)
    expect(view.find('#media-panel').attributes('role')).toBe('tabpanel')
    expect(view.find('#media-panel').attributes('aria-labelledby')).toBe('media-tab-original')
    expect(view.find('#media-tab-original').attributes('tabindex')).toBe('0')
    expect(view.find('#media-tab-annotated').attributes('tabindex')).toBe('-1')
    expect(view.find('#media-tab-original').attributes('aria-controls')).toBe('media-panel')

    await loadImage(view)
    expect(view.find('.box-overlay').exists()).toBe(true)

    await view.find('#media-tab-original').trigger('keydown', { key: 'ArrowRight' })
    await flushPromises()
    await nextTick()
    expect(view.find('#media-tab-annotated').attributes('aria-selected')).toBe('true')
    expect(view.find('#media-tab-annotated').attributes('tabindex')).toBe('0')
    expect(view.find('#media-tab-original').attributes('tabindex')).toBe('-1')
    expect(view.find('#media-panel').attributes('aria-labelledby')).toBe('media-tab-annotated')
    expect(document.activeElement?.id).toBe('media-tab-annotated')

    await view.find('#media-tab-annotated').trigger('keydown', { key: 'ArrowRight' })
    await flushPromises()
    await nextTick()
    expect(view.find('#media-tab-enhanced').attributes('aria-selected')).toBe('true')
    expect(view.find('.box-overlay').exists()).toBe(false)
    expect(view.text()).toContain('当前为增强图视图')

    await view.find('#media-tab-enhanced').trigger('keydown', { key: 'End' })
    await flushPromises()
    await nextTick()
    expect(view.find('#media-tab-binary').attributes('aria-selected')).toBe('true')
    expect(document.activeElement?.id).toBe('media-tab-binary')

    await view.find('#media-tab-binary').trigger('keydown', { key: 'Home' })
    await flushPromises()
    await nextTick()
    expect(view.find('#media-tab-original').attributes('aria-selected')).toBe('true')
  })
})

describe('RecognitionDetailView 坐标联动与旧记录降级', () => {
  it('可疑字词与坐标框可以双向定位', async () => {
    const view = await mountView()
    await loadImage(view)
    const chip = view.find('[data-chip-key="1-0"]')
    expect(chip.exists()).toBe(true)
    expect(chip.attributes('aria-pressed')).toBe('false')

    await chip.trigger('click')
    await flushPromises()
    await nextTick()
    expect(view.find('[data-chip-key="1-0"]').attributes('aria-pressed')).toBe('true')
    const tokenBox = view.find('[data-token-box="1-0"]')
    expect(tokenBox.exists()).toBe(true)
    expect(tokenBox.attributes('aria-pressed')).toBe('true')
    expect(tokenBox.classes()).toContain('is-selected')
    expect(HTMLElement.prototype.scrollTo).toHaveBeenCalled()

    await view.find('[data-chip-key="1-0"]').trigger('click')
    await nextTick()
    expect(view.find('[data-chip-key="1-0"]').attributes('aria-pressed')).toBe('false')
    expect(view.find('[data-token-box="1-0"]').exists()).toBe(true)

    await view.find('[data-token-box="1-0"]').trigger('click')
    await flushPromises()
    await nextTick()
    expect(view.find('[data-chip-key="1-0"]').attributes('aria-pressed')).toBe('true')
    expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalled()
  })

  it('定位原图切换行框选中状态', async () => {
    const view = await mountView()
    await loadImage(view)
    const row = view.find('[data-line-row="2"]')
    const locate = row.find('.locate-link')
    expect(locate.exists()).toBe(true)
    await locate.trigger('click')
    await nextTick()
    expect(view.find('[data-line-box="2"]').classes()).toContain('is-active')
    expect(view.find('[data-line-box="2"]').attributes('aria-pressed')).toBe('true')
    expect(locate.attributes('aria-pressed')).toBe('true')
    await locate.trigger('click')
    await nextTick()
    expect(view.find('[data-line-box="2"]').classes()).not.toContain('is-active')
  })

  it('没有坐标的旧记录不显示坐标框，可疑字词仍可选中', async () => {
    const record = makeRecord({
      lines: [
        {
          line: 1,
          text: '旧记录',
          original: '旧记录',
          suspicious: true,
          suspicious_tokens: [
            {
              text: '旧',
              labels: ['低置信度'],
              reasons: ['模型置信度较低'],
              cell_boxes: [],
            },
          ],
          changed: false,
          boxes: [],
          line_box: null,
        },
      ],
    })
    const view = await mountView(record)
    await loadImage(view)
    expect(view.find('.box-overlay').exists()).toBe(false)
    expect(view.find('.locate-link').exists()).toBe(false)
    expect(view.text()).toContain('没有坐标数据')
    await view.find('[data-chip-key="1-0"]').trigger('click')
    await flushPromises()
    await nextTick()
    expect(view.find('[data-chip-key="1-0"]').attributes('aria-pressed')).toBe('true')
    expect(view.find('.token-box').exists()).toBe(false)
    expect(mocks.toast).not.toHaveBeenCalled()
  })
})
