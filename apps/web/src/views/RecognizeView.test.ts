import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import RecognizeView from './RecognizeView.vue'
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
    return () => h('div', { class: 'auth-image-stub', 'data-src': props.src, 'data-alt': props.alt })
  },
})

function makeRecord(overrides: Partial<RecognitionRecord> = {}): RecognitionRecord {
  return {
    id: 21,
    title: '三年级第一课',
    original_filename: 'braille.png',
    status: 'completed',
    proofread: false,
    dot_count: 9,
    cell_count: 2,
    line_count: 1,
    suspected_count: 0,
    warning_count: 0,
    image_url: '/api/recognitions/21/media/original',
    annotated_url: '/api/recognitions/21/media/annotated',
    quality: {
      ok: true,
      issues: [],
      framing_issues: [],
      skew_angle_deg: 0.2,
      deskew_applied_deg: 0,
      width: 800,
      height: 600,
    },
    result: {
      stats: { dot_count: 9, cell_count: 2, line_count: 1, suspected_missing_slots: 0 },
      lines: [{ line: 1 }],
      cells: [
        { line: 1, column: 1, confidence: 0.9, status: 'detected', suspected_slots: [] },
        { line: 1, column: 2, confidence: 0.85, status: 'detected', suspected_slots: [] },
      ],
      tokens: [
        {
          kind: 'syllable',
          line: 1,
          pinyin: 'ni',
          text: '',
          selected_char: '',
          suspicious: false,
          confidence: 0.92,
          candidates: [{ char: '你' }],
        },
      ],
    },
    created_at: '2026-12-31T10:00:00',
    updated_at: null,
    ...overrides,
  }
}

function mountView() {
  return mount(RecognizeView, {
    global: {
      stubs: { AuthImage: AuthImageStub },
    },
  })
}

async function selectFile(wrapper: ReturnType<typeof mountView>, file: File) {
  const input = wrapper.find('[data-testid="file-input"]')
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change')
}

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset())
  // jsdom 下 Vitest 的 URL.createObjectURL 无法读取 jsdom Blob，改为返回模拟地址
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-preview')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('RecognizeView 上传识别', () => {
  it('提供拖拽/点击选择与拍照相册入口，提交 multipart 的 file 与 title 并展示结果', async () => {
    const record = makeRecord()
    mocks.post.mockResolvedValue(record)
    const wrapper = mountView()

    const input = wrapper.find('[data-testid="file-input"]')
    expect(input.attributes('type')).toBe('file')
    expect(input.attributes('accept')).toBe('image/*')
    expect(input.attributes('capture')).toBe('environment')
    expect(wrapper.find('[data-testid="dropzone"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('20MB')
    expect(wrapper.text()).toContain('支持拖拽')
    expect(wrapper.find('[data-testid="dropzone"]').text()).toContain('拖到')

    const file = new File(['braille-bytes'], 'braille.png', { type: 'image/png' })
    await selectFile(wrapper, file)

    expect(wrapper.find('.selected-name').text()).toBe('braille.png')
    expect(wrapper.find('.selected-meta').text()).toContain('image/png')
    await wrapper.find('#recognize-title').setValue('三年级第一课')
    await wrapper.find('[data-action="submit-recognition"]').trigger('click')
    await flushPromises()

    expect(mocks.post).toHaveBeenCalledTimes(1)
    const [path, body] = mocks.post.mock.calls[0] as [string, FormData]
    expect(path).toBe('/recognitions')
    expect(body).toBeInstanceOf(FormData)
    expect((body.get('file') as File).name).toBe('braille.png')
    expect((body.get('file') as File).type).toBe('image/png')
    expect(body.get('title')).toBe('三年级第一课')

    // 上传成功后切换展示识别结果
    expect(wrapper.find('[data-testid="dropzone"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('RECOGNITION #21')
    expect((wrapper.find('input[aria-label="识别记录标题"]').element as HTMLInputElement).value).toBe(
      '三年级第一课',
    )
    expect(wrapper.findAll('.stat-card strong').map((node) => node.text())).toEqual(['9', '2', '1', '0', '0'])
    expect(wrapper.find('[data-token-index="0"]').text()).toContain('ni')
    expect(wrapper.find('[data-token-index="0"] .candidate-btn').text()).toBe('你')
    expect(mocks.toast).toHaveBeenCalledWith('识别完成，已载入识别记录')
  })

  it('不填标题时不提交 title 字段，拖拽图片同样可载入并支持重新展开上传', async () => {
    const record = makeRecord({ id: 22, title: 'braille' })
    mocks.post.mockResolvedValue(record)
    const wrapper = mountView()

    const file = new File(['drop-bytes'], 'braille.png', { type: 'image/png' })
    await wrapper.find('[data-testid="dropzone"]').trigger('drop', {
      dataTransfer: { files: [file] },
    })

    expect(wrapper.find('.selected-name').text()).toBe('braille.png')
    await wrapper.find('[data-action="submit-recognition"]').trigger('click')
    await flushPromises()

    expect(mocks.post).toHaveBeenCalledTimes(1)
    const [path, body] = mocks.post.mock.calls[0] as [string, FormData]
    expect(path).toBe('/recognitions')
    expect((body.get('file') as File).name).toBe('braille.png')
    expect(body.has('title')).toBe(false)

    // 结果页可再次展开上传新图片
    expect(wrapper.text()).toContain('RECOGNITION #22')
    const uploadNew = wrapper.findAll('button').find((button) => button.text().includes('上传新图片'))
    expect(uploadNew).toBeTruthy()
    await uploadNew!.trigger('click')
    expect(wrapper.find('[data-testid="dropzone"]').exists()).toBe(true)
    // 展开上传区时原有识别结果仍保留展示
    expect(wrapper.text()).toContain('RECOGNITION #22')
  })

  it('校验非图片、超过 20MB 与空文件，上传失败时显示错误且保留上传表单', async () => {
    const wrapper = mountView()

    const textFile = new File(['hello'], 'note.txt', { type: 'text/plain' })
    await selectFile(wrapper, textFile)
    expect(wrapper.find('[role="alert"]').text()).toContain('仅支持上传图片文件')
    expect(wrapper.find('.selected-panel').exists()).toBe(false)

    const hugeFile = new File(['x'], 'huge.png', { type: 'image/png' })
    Object.defineProperty(hugeFile, 'size', { value: 21 * 1024 * 1024 })
    await selectFile(wrapper, hugeFile)
    expect(wrapper.find('[role="alert"]').text()).toContain('超过 20MB 上限')
    expect(wrapper.find('.selected-panel').exists()).toBe(false)

    const emptyFile = new File([], 'empty.png', { type: 'image/png' })
    await selectFile(wrapper, emptyFile)
    expect(wrapper.find('[role="alert"]').text()).toContain('所选图片为空文件')
    expect(wrapper.find('.selected-panel').exists()).toBe(false)

    mocks.post.mockRejectedValue(new Error('无法解码图片，请更换清晰图片'))
    const valid = new File(['valid'], 'braille.png', { type: 'image/png' })
    await selectFile(wrapper, valid)
    expect(wrapper.find('.selected-panel').exists()).toBe(true)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    await wrapper.find('[data-action="submit-recognition"]').trigger('click')
    await flushPromises()

    expect(mocks.post).toHaveBeenCalledTimes(1)
    const alert = wrapper.find('[role="alert"]')
    expect(alert.text()).toContain('无法解码图片，请更换清晰图片')
    expect(wrapper.text()).not.toContain('RECOGNITION #')
    expect(wrapper.find('.selected-panel').exists()).toBe(true)
    expect(
      wrapper.find('[data-action="submit-recognition"]').attributes('disabled'),
    ).toBeUndefined()
  })

  it('处理中的记录可刷新状态，删除当前记录后返回上传界面', async () => {
    const processing = makeRecord({ id: 23, status: 'processing', title: '处理中记录' })
    const completed = makeRecord({ id: 23, status: 'completed', title: '处理中记录' })
    mocks.post.mockResolvedValue(processing)
    mocks.get.mockResolvedValue(completed)
    mocks.delete.mockResolvedValue({ deleted: true, id: 23 })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const wrapper = mountView()

    await selectFile(wrapper, new File(['x'], 'scan.png', { type: 'image/png' }))
    await wrapper.find('[data-action="submit-recognition"]').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('该识别记录仍在处理中')
    expect(mocks.toast).toHaveBeenCalledWith('识别完成，已载入识别记录')

    const refreshButton = wrapper.findAll('button').find((button) => button.text().includes('刷新状态'))
    expect(refreshButton).toBeTruthy()
    await refreshButton!.trigger('click')
    await flushPromises()

    expect(mocks.get).toHaveBeenCalledWith('/recognitions/23')
    expect(wrapper.text()).not.toContain('该识别记录仍在处理中')

    const deleteButton = wrapper.findAll('button').find((button) => button.text().includes('删除记录'))
    expect(deleteButton).toBeTruthy()
    await deleteButton!.trigger('click')
    await flushPromises()

    expect(mocks.delete).toHaveBeenCalledWith('/recognitions/23')
    expect(wrapper.find('[data-testid="dropzone"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('RECOGNITION #23')
  })
})
