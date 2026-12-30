<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ApiError, api, errorHint, errorMessage } from '../api'
import { navigate } from '../router'
import { toast } from '../ui'
import { formatDateTime, formatThreshold } from '../util'
import {
  recognitionStatusLabel,
  recognitionStatusTone,
  reviewStatusLabel,
  reviewStatusTone,
} from '../labels'
import type {
  ModelInfo,
  Page,
  RecognitionDetail,
  RecognitionListPayload,
  RecognitionSummary,
  Student,
  Textbook,
} from '../types'
import AppIcon from '../components/AppIcon.vue'
import AuthImage from '../components/AuthImage.vue'
import EmptyState from '../components/EmptyState.vue'

const MAX_BYTES = 20 * 1024 * 1024
const ALLOWED_TYPES = ['image/jpeg', 'image/png', 'image/bmp', 'image/webp']
const STUDENT_OPTION_LIMIT = 500

const fileInput = ref<HTMLInputElement | null>(null)
const cameraInput = ref<HTMLInputElement | null>(null)
const selectedFile = ref<File | null>(null)
const previewUrl = ref('')
const dragging = ref(false)
const submitting = ref(false)
const submitError = ref('')
const submitHint = ref('')
const progressStep = ref(0)
let progressTimer: number | undefined

const form = reactive({
  title: '',
  student_id: '' as number | '',
  use_textbook: true,
  textbook_id: '' as number | '',
  threshold: '' as string | number,
})

const students = ref<Student[]>([])
const studentsTotal = ref(0)
const textbooks = ref<Textbook[]>([])
const model = ref<ModelInfo | null>(null)
type OptionKey = 'students' | 'textbooks' | 'model'
const optionLoading = reactive<Record<OptionKey, boolean>>({
  students: false,
  textbooks: false,
  model: false,
})
const optionErrors = reactive<Record<OptionKey, string>>({
  students: '',
  textbooks: '',
  model: '',
})

const records = ref<RecognitionSummary[]>([])
const total = ref(0)
const listLoading = ref(true)
const listLoadingMore = ref(false)
const listError = ref('')
const filters = reactive({
  q: '',
  status: '',
  review_status: '',
})
const pageSize = 9

const effectiveThreshold = computed<number | null>(() => {
  const raw = model.value?.threshold.effective
  if (raw === null || raw === undefined || raw === '') return null
  const parsed = Number(raw)
  return Number.isFinite(parsed) ? parsed : null
})
const effectiveThresholdLabel = computed(() => formatThreshold(effectiveThreshold.value))
const selectedStudent = computed(() => students.value.find((item) => item.id === form.student_id) || null)
const studentsTruncated = computed(() => studentsTotal.value > students.value.length)
const canSubmit = computed(() => Boolean(selectedFile.value) && !submitting.value)
const activeFilterCount = computed(() => [filters.q, filters.status, filters.review_status].filter(Boolean).length)

const progressMessages = [
  '正在检查图片质量…',
  '正在定位盲文区域与盲符…',
  '正在按盲文规则解码与转写…',
  '正在整理可疑位置与对照图…',
]

function clearPreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
}

function acceptFile(file: File | null | undefined) {
  submitError.value = ''
  submitHint.value = ''
  if (!file) return
  if (!ALLOWED_TYPES.includes(file.type) && !/\.(jpe?g|png|bmp|webp)$/i.test(file.name)) {
    submitError.value = '只支持 JPG、PNG、BMP、WEBP 格式的图片'
    return
  }
  if (file.size > MAX_BYTES) {
    submitError.value = `图片大小为 ${(file.size / 1024 / 1024).toFixed(1)} MB，超过 20 MB 上限`
    submitHint.value = '请压缩图片，或裁剪出需要识别的单页后再上传'
    return
  }
  clearPreview()
  selectedFile.value = file
  previewUrl.value = URL.createObjectURL(file)
  if (!form.title.trim()) {
    form.title = file.name.replace(/\.[^.]+$/, '').slice(0, 120)
  }
  if (fileInput.value) fileInput.value.value = ''
  if (cameraInput.value) cameraInput.value.value = ''
}

function onPick(event: Event) {
  const input = event.target as HTMLInputElement
  acceptFile(input.files?.[0])
}

function openFilePicker() {
  if (submitting.value || !fileInput.value) return
  // 先清空，保证再次选择同一个文件时也会触发 change 事件
  fileInput.value.value = ''
  fileInput.value.click()
}

function openCamera() {
  if (submitting.value || !cameraInput.value) return
  cameraInput.value.value = ''
  cameraInput.value.click()
}

function onDrop(event: DragEvent) {
  dragging.value = false
  const file = event.dataTransfer?.files?.[0]
  acceptFile(file)
}

function onDragOver(event: DragEvent) {
  event.preventDefault()
  dragging.value = true
}

function onDragLeave() {
  dragging.value = false
}

function removeFile() {
  selectedFile.value = null
  clearPreview()
  submitError.value = ''
  submitHint.value = ''
}

function startProgress() {
  progressStep.value = 0
  if (progressTimer) window.clearInterval(progressTimer)
  progressTimer = window.setInterval(() => {
    if (progressStep.value < progressMessages.length - 1) progressStep.value += 1
  }, 1400)
}

function stopProgress() {
  if (progressTimer) {
    window.clearInterval(progressTimer)
    progressTimer = undefined
  }
}

async function submit() {
  if (!selectedFile.value) {
    submitError.value = '请先选择一张盲文图片'
    return
  }
  submitError.value = ''
  submitHint.value = ''
  const rawThreshold = (form.threshold === '' ? '' : String(form.threshold)).trim()
  if (rawThreshold) {
    const parsed = Number(rawThreshold)
    if (!Number.isFinite(parsed) || parsed < 0.0001 || parsed > 1) {
      submitError.value = '置信度阈值必须在 0.0001 到 1 之间'
      return
    }
  }
  submitting.value = true
  startProgress()
  try {
    const data = new FormData()
    data.append('file', selectedFile.value)
    if (form.title.trim()) data.append('title', form.title.trim().slice(0, 120))
    if (form.student_id) data.append('student_id', String(form.student_id))
    data.append('use_textbook', form.use_textbook ? 'true' : 'false')
    if (form.use_textbook && form.textbook_id) data.append('textbook_id', String(form.textbook_id))
    if (rawThreshold) data.append('threshold', rawThreshold)
    const record = await api.post<RecognitionDetail>('/recognitions', data)
    toast('识别完成，已生成对照与转写结果')
    navigate(`/recognitions/${record.id}`)
  } catch (error) {
    submitError.value = errorMessage(error)
    submitHint.value = errorHint(error)
    if (error instanceof ApiError) {
      const detail = error.details as { quality?: { issues?: string[] } } | undefined
      const issues = detail?.quality?.issues
      if (issues && issues.length > 0) {
        submitHint.value = `${submitHint.value ? `${submitHint.value}。` : ''}质量问题：${issues.join('、')}`
      }
    }
  } finally {
    stopProgress()
    submitting.value = false
  }
}

function buildQuery(offset: number): string {
  const params = new URLSearchParams()
  params.set('limit', String(pageSize))
  params.set('offset', String(offset))
  if (filters.q.trim()) params.set('q', filters.q.trim())
  if (filters.status) params.set('status', filters.status)
  if (filters.review_status) params.set('review_status', filters.review_status)
  return params.toString()
}

async function loadRecords(reset = true) {
  if (reset) {
    listLoading.value = true
    listError.value = ''
  } else {
    listLoadingMore.value = true
  }
  try {
    const offset = reset ? 0 : records.value.length
    const payload = await api.get<RecognitionListPayload>(`/recognitions?${buildQuery(offset)}`)
    records.value = reset ? payload.items : [...records.value, ...payload.items]
    total.value = payload.total
  } catch (error) {
    if (reset) listError.value = errorMessage(error)
    else toast(errorMessage(error), 'error')
  } finally {
    listLoading.value = false
    listLoadingMore.value = false
  }
}

let searchTimer: number | undefined
function onFilterInput() {
  if (searchTimer) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => loadRecords(true), 300)
}

function resetFilters() {
  filters.q = ''
  filters.status = ''
  filters.review_status = ''
  loadRecords(true)
}

function optionErrorText(error: unknown): string {
  const hint = errorHint(error)
  return hint ? `${errorMessage(error)}：${hint}` : errorMessage(error)
}

async function loadStudents() {
  optionLoading.students = true
  optionErrors.students = ''
  try {
    const data = await api.get<Page<Student>>(`/students?limit=${STUDENT_OPTION_LIMIT}&offset=0`)
    students.value = Array.isArray(data?.items) ? data.items : []
    studentsTotal.value = typeof data?.total === 'number' ? data.total : students.value.length
  } catch (error) {
    optionErrors.students = optionErrorText(error)
  } finally {
    optionLoading.students = false
  }
}

async function loadTextbooks() {
  optionLoading.textbooks = true
  optionErrors.textbooks = ''
  try {
    const data = await api.get<{ items: Textbook[]; total: number }>('/textbooks')
    textbooks.value = (Array.isArray(data?.items) ? data.items : []).filter((item) => item.is_active)
  } catch (error) {
    optionErrors.textbooks = optionErrorText(error)
  } finally {
    optionLoading.textbooks = false
  }
}

async function loadModel() {
  optionLoading.model = true
  optionErrors.model = ''
  try {
    model.value = await api.get<ModelInfo>('/system/model')
  } catch (error) {
    optionErrors.model = optionErrorText(error)
  } finally {
    optionLoading.model = false
  }
}

async function loadOptions() {
  // 三项互不阻塞：任一失败不影响其它项已成功加载的数据，失败项可单独重试
  await Promise.allSettled([loadStudents(), loadTextbooks(), loadModel()])
}

onMounted(() => {
  loadOptions()
  loadRecords(true)
})

onBeforeUnmount(() => {
  clearPreview()
  stopProgress()
  if (searchTimer) window.clearTimeout(searchTimer)
})
</script>

<template>
  <div class="page recognize-page">
    <header class="page-head page-head-row">
      <div>
        <p class="eyebrow">RECOGNIZE</p>
        <h1 class="page-title">盲文识别</h1>
        <p class="page-desc">上传一张清晰的盲文作业照片，系统依次完成质量预检、YOLO 盲符检测、规则转写与教材词句参考，并生成逐行校对结果。</p>
      </div>
      <div class="head-chip">
        <AppIcon name="shield" :size="17" />
        <div>
          <strong>本地检测 · 真实模型</strong>
          <span>当前阈值 {{ effectiveThresholdLabel }} · 不依赖云端</span>
        </div>
      </div>
    </header>

    <div class="recognize-grid">
      <section class="card upload-card">
        <div class="upload-card-head">
          <div>
            <h2>上传盲文图片</h2>
            <p>支持手机系统相机拍照、相册选图，以及电脑拖拽上传。</p>
          </div>
          <span class="badge badge-green">质量预检</span>
        </div>

        <div
          class="dropzone"
          :class="{ 'is-dragging': dragging, 'has-file': Boolean(previewUrl) }"
          @dragover="onDragOver"
          @dragleave="onDragLeave"
          @drop.prevent="onDrop"
        >
          <input
            ref="fileInput"
            class="sr-only"
            type="file"
            accept="image/jpeg,image/png,image/bmp,image/webp"
            aria-label="选择盲文图片"
            @change="onPick"
          />
          <input
            ref="cameraInput"
            class="sr-only"
            type="file"
            accept="image/*"
            capture="environment"
            aria-label="手机拍照识别"
            @change="onPick"
          />

          <template v-if="!previewUrl">
            <div class="drop-graphic" aria-hidden="true">
              <div class="drop-braille">
                <span class="bd on"></span><span class="bd"></span><span class="bd on"></span>
                <span class="bd"></span><span class="bd on"></span><span class="bd on"></span>
              </div>
              <span class="drop-camera"><AppIcon name="camera" :size="22" /></span>
            </div>
            <h3>把盲文作业放进来</h3>
            <p class="drop-hint">拖拽图片到这里，或选择下面的上传方式</p>
            <div class="drop-actions">
              <button class="btn btn-primary" type="button" :disabled="submitting" @click="openCamera">
                <AppIcon name="camera" :size="17" />
                拍照 / 调用相机
              </button>
              <button class="btn btn-soft" type="button" :disabled="submitting" @click="openFilePicker">
                <AppIcon name="image" :size="17" />
                从相册选择
              </button>
            </div>
            <p class="drop-format">JPG · PNG · BMP · WEBP &nbsp;·&nbsp; 单张不超过 20 MB</p>
          </template>

          <template v-else>
            <div class="preview-wrap">
              <img :src="previewUrl" :alt="selectedFile?.name || '待识别图片预览'" />
              <div class="preview-meta">
                <div class="preview-name">
                  <strong>{{ selectedFile?.name }}</strong>
                  <span>{{ selectedFile ? (selectedFile.size / 1024 / 1024).toFixed(2) : '' }} MB · 可重拍或从相册更换</span>
                </div>
                <div class="preview-actions">
                  <button class="btn btn-sm btn-primary" type="button" :disabled="submitting" @click="openCamera">
                    <AppIcon name="camera" :size="15" />
                    重拍
                  </button>
                  <button class="btn btn-sm btn-soft" type="button" :disabled="submitting" @click="openFilePicker">
                    <AppIcon name="image" :size="15" />
                    更换 / 相册
                  </button>
                  <button class="btn btn-sm btn-ghost" type="button" :disabled="submitting" @click="removeFile">
                    <AppIcon name="trash" :size="15" />
                    移除
                  </button>
                </div>
              </div>
            </div>
          </template>
        </div>

        <div v-if="submitError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>{{ submitError }}</strong>
            <p v-if="submitHint">{{ submitHint }}</p>
          </div>
        </div>

        <div v-if="submitting" class="processing-panel" role="status">
          <div class="processing-head">
            <span class="spinner"></span>
            <strong>正在识别，请稍候</strong>
            <span>通常需要几秒到几十秒，请保持页面打开</span>
          </div>
          <ol class="processing-steps">
            <li v-for="(message, index) in progressMessages" :key="message" :class="{ active: index === progressStep, done: index < progressStep }">
              <span class="proc-dot"></span>
              <span>{{ message }}</span>
            </li>
          </ol>
        </div>

        <form class="upload-form" @submit.prevent="submit">
          <div class="form-grid-two">
            <label class="field">
              <span>记录标题</span>
              <input v-model="form.title" type="text" maxlength="120" placeholder="例如：小明 · 静夜思 第 1 页" :disabled="submitting" />
              <small>留空时使用文件名，稍后可在详情页归属到学生。</small>
            </label>
            <label class="field">
              <span>关联学生（可选）</span>
              <div class="select-wrap">
                <select v-model="form.student_id" :disabled="submitting || students.length === 0">
                  <option value="">{{ optionLoading.students ? '正在加载学生…' : '稍后归档 · 暂不关联' }}</option>
                  <option v-for="student in students" :key="student.id" :value="student.id">
                    {{ student.name }} · {{ student.class_name || '未填班级' }}{{ student.student_no ? ` · ${student.student_no}` : '' }}
                  </option>
                </select>
              </div>
              <p v-if="optionErrors.students" class="option-error" role="alert">
                <AppIcon name="alert" :size="14" />
                <span>学生列表加载失败：{{ optionErrors.students }}</span>
                <button class="link-btn" type="button" :disabled="optionLoading.students" @click="loadStudents">
                  {{ optionLoading.students ? '正在重试…' : '重试' }}
                </button>
              </p>
              <template v-else>
                <small v-if="optionLoading.students && students.length === 0">正在加载学生列表…</small>
                <small v-else-if="students.length === 0">还没有学生资料，可在“学生管理”中先添加。</small>
                <small v-else-if="selectedStudent">识别结果将直接归入 {{ selectedStudent.name }} 的档案。</small>
                <small v-else>可等校对完成后再决定归入哪份作业。</small>
                <small v-if="studentsTruncated && !optionLoading.students" class="option-warn">
                  <AppIcon name="info" :size="14" />
                  仅显示前 {{ students.length }} 名学生（共 {{ studentsTotal }} 人），更多学生请到“学生管理”查看。
                </small>
              </template>
            </label>
          </div>

          <div class="form-grid-two">
            <div class="field">
              <span>教材参考（用于候选词加权）</span>
              <div class="switch-line">
                <button
                  type="button"
                  class="switch"
                  :class="{ on: form.use_textbook }"
                  role="switch"
                  :aria-checked="form.use_textbook"
                  :disabled="submitting"
                  @click="form.use_textbook = !form.use_textbook"
                >
                  <span></span>
                </button>
                <span>{{ form.use_textbook ? '启用教材词句参考' : '仅使用通用词库' }}</span>
              </div>
              <div v-if="form.use_textbook" class="select-wrap mt-8">
                <select v-model="form.textbook_id" :disabled="submitting || textbooks.length === 0">
                  <option value="">使用我收藏的教材（{{ textbooks.filter((item) => item.favorite).length }} 本）</option>
                  <option v-for="book in textbooks" :key="book.id" :value="book.id">{{ book.title }}</option>
                </select>
              </div>
              <p v-if="optionErrors.textbooks" class="option-error" role="alert">
                <AppIcon name="alert" :size="14" />
                <span>教材列表加载失败：{{ optionErrors.textbooks }}</span>
                <button class="link-btn" type="button" :disabled="optionLoading.textbooks" @click="loadTextbooks">
                  {{ optionLoading.textbooks ? '正在重试…' : '重试' }}
                </button>
              </p>
              <small v-else-if="optionLoading.textbooks && textbooks.length === 0">正在加载教材列表…</small>
              <small>{{ form.use_textbook ? '指定教材时优先参考该教材；不指定则使用收藏教材。教材只影响转写选词，不会替代盲符检测。' : '关闭后不加载教材短语，仍会按规则与通用词库转写。' }}</small>
            </div>
            <label class="field">
              <span>置信度阈值（可选）</span>
              <div class="input-suffix">
                <input
                  v-model="form.threshold"
                  type="number"
                  inputmode="decimal"
                  min="0.0001"
                  max="1"
                  step="0.0001"
                  :placeholder="`默认 ${effectiveThresholdLabel}`"
                  :disabled="submitting"
                />
                <button class="suffix-btn" type="button" :disabled="submitting || effectiveThreshold === null" @click="form.threshold = effectiveThresholdLabel">填入当前</button>
              </div>
              <small v-if="effectiveThreshold !== null">降低会检出更多盲符但可能增加误检；当前生效阈值 {{ effectiveThresholdLabel }}。</small>
              <small v-else-if="optionLoading.model">正在加载默认阈值…</small>
              <small v-else-if="!optionErrors.model">当前没有可用的默认阈值，请手动填写（0.0001–1）。</small>
              <p v-if="optionErrors.model" class="option-error" role="alert">
                <AppIcon name="alert" :size="14" />
                <span>模型信息加载失败：{{ optionErrors.model }}</span>
                <button class="link-btn" type="button" :disabled="optionLoading.model" @click="loadModel">
                  {{ optionLoading.model ? '正在重试…' : '重试' }}
                </button>
              </p>
            </label>
          </div>

          <div class="upload-submit-row">
            <div class="upload-notice">
              <AppIcon name="info" :size="15" />
              <span>上传即开始真实模型识别。图片质量不佳（模糊、过暗、倾斜严重）会被拒绝并提示重拍。</span>
            </div>
            <button class="btn btn-primary btn-lg" type="submit" :disabled="!canSubmit">
              <span v-if="submitting" class="spinner spinner-sm"></span>
              <AppIcon v-else name="scan" :size="18" />
              {{ submitting ? '正在识别…' : '开始识别' }}
            </button>
          </div>
        </form>
      </section>

      <aside class="recognize-aside">
        <section class="card card-pad guide-card">
          <div class="section-head">
            <div>
              <h2 class="section-title">拍摄小贴士</h2>
              <p class="section-sub">一张好照片，能明显减少漏检与误检</p>
            </div>
            <span class="guide-icon"><AppIcon name="sparkles" :size="18" /></span>
          </div>
          <ul class="guide-list">
            <li>
              <span class="guide-no">01</span>
              <div><strong>光线均匀，避免反光</strong><p>尽量在柔和散射光下拍摄，避免手机阴影盖住凸点。</p></div>
            </li>
            <li>
              <span class="guide-no">02</span>
              <div><strong>镜头与纸面平行</strong><p>正对作业页拍摄，减少透视倾斜与纸面弯曲。</p></div>
            </li>
            <li>
              <span class="guide-no">03</span>
              <div><strong>整页入镜，边缘留白</strong><p>保留四角并留少量边距，不要裁掉最外侧的盲符。</p></div>
            </li>
            <li>
              <span class="guide-no">04</span>
              <div><strong>对焦在凸点，保持稳定</strong><p>点击屏幕让焦点落在纸面，等待对焦完成再按快门。</p></div>
            </li>
          </ul>
          <div class="guide-foot">
            <AppIcon name="info" :size="15" />
            <span>识别结果是教学辅助，可疑处务必对照原图人工校对后再用于批改。</span>
          </div>
        </section>

        <section class="card card-pad flow-card">
          <h2 class="section-title">上传后会发生什么</h2>
          <ol class="mini-flow">
            <li><span class="flow-ic"><AppIcon name="shield" :size="16" /></span><div><strong>质量预检</strong><small>清晰度、亮度、完整度与分辨率不达标会直接提示</small></div></li>
            <li><span class="flow-ic"><AppIcon name="scan" :size="16" /></span><div><strong>YOLO 盲符检测</strong><small>定位每个盲符并输出类别；按置信度阈值过滤</small></div></li>
            <li><span class="flow-ic"><AppIcon name="braille" :size="16" /></span><div><strong>规则解码与转写</strong><small>声韵母、简写、词库共同生成中文候选</small></div></li>
            <li><span class="flow-ic"><AppIcon name="edit" :size="16" /></span><div><strong>逐行校对</strong><small>对照原图修改文本，保存后才能归入作业</small></div></li>
          </ol>
        </section>
      </aside>
    </div>

    <section class="records-section">
      <div class="section-head records-head">
        <div>
          <h2 class="section-title">识别记录</h2>
          <p class="section-sub">共 {{ total }} 份记录，点击查看对照图与逐行转写</p>
        </div>
        <div class="records-tools">
          <div class="search-box">
            <AppIcon name="search" :size="16" />
            <input v-model="filters.q" type="search" placeholder="搜索标题、学生…" aria-label="搜索识别记录" @input="onFilterInput" />
          </div>
          <div class="select-wrap compact">
            <select v-model="filters.status" aria-label="按识别状态筛选" @change="loadRecords(true)">
              <option value="">全部状态</option>
              <option value="completed">已完成</option>
              <option value="processing">处理中</option>
              <option value="failed">失败</option>
            </select>
          </div>
          <div class="select-wrap compact">
            <select v-model="filters.review_status" aria-label="按校对状态筛选" @change="loadRecords(true)">
              <option value="">全部校对状态</option>
              <option value="auto">待人工校对</option>
              <option value="reviewed">已人工校对</option>
            </select>
          </div>
          <button v-if="activeFilterCount > 0" class="btn btn-sm btn-ghost" type="button" @click="resetFilters">
            <AppIcon name="close" :size="14" />
            清除筛选
          </button>
        </div>
      </div>

      <div v-if="listError" class="form-alert form-alert-error records-error">
        <AppIcon name="alert" :size="18" />
        <div><strong>{{ listError }}</strong><p>无法读取识别记录，请稍后重试。</p></div>
        <button class="btn btn-sm btn-ghost" type="button" @click="loadRecords(true)">重新加载</button>
      </div>

      <div v-else-if="listLoading" class="records-grid">
        <div v-for="n in 6" :key="n" class="card record-card skeleton-card">
          <div class="skeleton thumb-skeleton"></div>
          <div class="skeleton line-skeleton w60"></div>
          <div class="skeleton line-skeleton w40"></div>
        </div>
      </div>

      <EmptyState
        v-else-if="records.length === 0"
        icon="scan"
        :title="activeFilterCount > 0 ? '没有符合条件的识别记录' : '还没有识别记录'"
        :description="activeFilterCount > 0 ? '换个关键词或清除筛选条件再看看。' : '在上方上传一张盲文作业照片，开始第一次识别。'"
      >
        <button v-if="activeFilterCount > 0" class="btn btn-soft btn-sm" type="button" @click="resetFilters">清除筛选</button>
        <button v-else class="btn btn-primary btn-sm" type="button" @click="openCamera">
          <AppIcon name="camera" :size="15" />
          上传第一张
        </button>
      </EmptyState>

      <template v-else>
        <div class="records-grid">
          <article v-for="item in records" :key="item.id" class="card record-card">
            <a
              class="record-link"
              :href="`#/recognitions/${item.id}`"
              :aria-label="`查看识别记录 #${item.id}：${item.title || '未命名记录'}`"
            >
              <div class="record-thumb">
                <AuthImage :src="item.images.original" :alt="item.title" />
                <div class="record-thumb-top">
                  <span class="badge badge-dot" :class="`badge-${recognitionStatusTone(item.status)}`">{{ recognitionStatusLabel(item.status) }}</span>
                  <span class="record-id">#{{ item.id }}</span>
                </div>
                <div v-if="item.status === 'completed'" class="record-thumb-bottom">
                  <span class="thumb-stat"><AppIcon name="braille" :size="13" /> {{ item.summary.line_count }} 行</span>
                  <span v-if="item.summary.suspicious_lines > 0" class="thumb-stat is-warn"><AppIcon name="alert" :size="13" /> {{ item.summary.suspicious_lines }} 行可疑</span>
                  <span v-else class="thumb-stat is-ok"><AppIcon name="check" :size="13" /> 无疑点</span>
                </div>
              </div>
              <div class="record-body">
                <div class="record-title-row">
                  <h3>{{ item.title }}</h3>
                  <span class="badge" :class="`badge-${reviewStatusTone(item.review_status)}`">{{ reviewStatusLabel(item.review_status) }}</span>
                </div>
                <div class="record-meta">
                  <span v-if="item.student"><AppIcon name="students" :size="13" /> {{ item.student.name }} · {{ item.student.class_name || '未填班级' }}</span>
                  <span v-else><AppIcon name="clock" :size="13" /> 未关联学生</span>
                  <span><AppIcon name="clock" :size="13" /> {{ formatDateTime(item.created_at) }}</span>
                </div>
                <div v-if="item.status === 'failed'" class="record-failed">{{ item.error_message || '识别失败，请检查图片后重新上传' }}</div>
                <div v-else class="record-foot">
                  <span class="record-level">阈值 {{ formatThreshold(item.threshold) }}</span>
                  <span v-if="item.use_textbook" class="record-level"><AppIcon name="bookOpen" :size="12" /> 教材参考</span>
                  <span class="record-go">查看与校对 <AppIcon name="arrowRight" :size="15" /></span>
                </div>
              </div>
            </a>
          </article>
        </div>
        <div v-if="records.length < total" class="load-more-row">
          <button class="btn btn-soft" type="button" :disabled="listLoadingMore" @click="loadRecords(false)">
            <span v-if="listLoadingMore" class="spinner spinner-sm"></span>
            <AppIcon v-else name="refresh" :size="16" />
            {{ listLoadingMore ? '正在加载…' : `加载更多（已显示 ${records.length} / ${total}）` }}
          </button>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.recognize-page {
  padding-bottom: 20px;
}

.head-chip {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border-radius: 14px;
  border: 1px solid rgba(47, 109, 86, 0.18);
  background: var(--green-soft);
  color: var(--green-deep);
  flex-shrink: 0;
}

.head-chip strong {
  display: block;
  font-size: 12.5px;
  font-weight: 600;
}

.head-chip span {
  display: block;
  color: var(--muted);
  font-size: 11px;
  margin-top: 1px;
}

.recognize-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.75fr) minmax(300px, 1fr);
  gap: 18px;
  align-items: start;
}

.upload-card {
  padding: 24px;
  border-radius: var(--radius-xl);
}

.upload-card-head {
  display: flex;
  justify-content: space-between;
  gap: 14px;
  align-items: flex-start;
  margin-bottom: 16px;
}

.upload-card-head h2 {
  font-family: var(--font-serif);
  font-size: 20px;
  color: var(--ink);
  margin-bottom: 4px;
}

.upload-card-head p {
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.dropzone {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 28px 20px 22px;
  border-radius: 18px;
  border: 1.5px dashed rgba(47, 109, 86, 0.32);
  background:
    radial-gradient(circle at 50% 10%, rgba(217, 188, 133, 0.12), transparent 52%),
    var(--surface-soft);
  transition: border-color 0.2s ease, background 0.2s ease;
  min-height: 250px;
}

.dropzone.is-dragging {
  border-color: var(--green);
  background: var(--green-soft);
}

.dropzone.has-file {
  padding: 16px;
  border-style: solid;
  align-items: stretch;
  min-height: 0;
}

.drop-graphic {
  position: relative;
  width: 82px;
  height: 72px;
  margin-bottom: 14px;
}

.drop-braille {
  display: grid;
  grid-template-columns: repeat(2, 13px);
  gap: 8px 10px;
  justify-content: center;
  align-content: center;
  width: 58px;
  height: 72px;
  border-radius: 16px;
  border: 1px solid rgba(47, 109, 86, 0.22);
  background: #fffdf8;
  box-shadow: 0 8px 20px -12px rgba(27, 75, 59, 0.45);
}

.bd {
  width: 13px;
  height: 13px;
  border-radius: 50%;
  border: 1.5px solid rgba(47, 109, 86, 0.28);
  background: transparent;
}

.bd.on {
  border-color: transparent;
  background: radial-gradient(circle at 35% 30%, #3b7d65, #1e5342);
  box-shadow: inset 0 1px 1px rgba(255, 255, 255, 0.25);
}

.drop-camera {
  position: absolute;
  right: -10px;
  bottom: -4px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: var(--gold);
  color: #fffaf0;
  box-shadow: 0 8px 16px -8px rgba(177, 122, 44, 0.7);
}

.dropzone h3 {
  font-family: var(--font-serif);
  font-size: 19px;
  color: var(--ink);
  margin-bottom: 5px;
}

.drop-hint {
  color: var(--muted);
  font-size: 12.5px;
  margin-bottom: 15px;
}

.drop-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 9px;
}

.drop-format {
  margin-top: 13px;
  color: var(--faint);
  font-size: 11px;
  letter-spacing: 0.02em;
}

.preview-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.preview-wrap img {
  width: 100%;
  max-height: 340px;
  object-fit: contain;
  border-radius: 12px;
  background: #f3ede0;
}

.preview-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.preview-name {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.preview-name strong {
  font-size: 13px;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 380px;
}

.preview-name span {
  color: var(--muted);
  font-size: 11.5px;
}

.preview-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.option-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 6px;
  margin: 0;
  color: var(--danger);
  font-size: 11.5px;
  line-height: 1.6;
}

.option-error .link-btn {
  font-size: 11.5px;
}

.option-warn {
  display: inline-flex;
  align-items: flex-start;
  gap: 5px;
  color: var(--amber);
}

.option-warn .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.upload-form {
  margin-top: 18px;
  display: flex;
  flex-direction: column;
  gap: 15px;
}

.switch-line {
  display: flex;
  align-items: center;
  gap: 9px;
  min-height: 40px;
  color: var(--ink);
  font-size: 12.5px;
}

.switch {
  position: relative;
  width: 38px;
  height: 22px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  background: #e9e2d3;
  transition: background 0.18s ease, border-color 0.18s ease;
  flex-shrink: 0;
}

.switch span {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(40, 30, 10, 0.2);
  transition: transform 0.18s ease;
}

.switch.on {
  background: var(--green);
  border-color: var(--green);
}

.switch.on span {
  transform: translateX(16px);
}

.mt-8 {
  margin-top: 7px;
}

.input-suffix {
  display: flex;
  align-items: stretch;
  gap: 0;
}

.input-suffix input {
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}

.suffix-btn {
  flex-shrink: 0;
  padding: 0 11px;
  border: 1px solid var(--line-strong);
  border-left: none;
  border-radius: 0 11px 11px 0;
  background: var(--surface-warm);
  color: var(--gold-deep);
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}

.suffix-btn:hover {
  background: var(--gold-soft);
}

.upload-submit-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding-top: 15px;
  border-top: 1px solid var(--line);
}

.upload-notice {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  max-width: 380px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

.upload-notice .app-icon {
  margin-top: 1px;
  flex-shrink: 0;
  color: var(--gold-deep);
}

.processing-panel {
  margin-top: 14px;
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--green-soft);
  border: 1px solid rgba(47, 109, 86, 0.16);
}

.processing-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  color: var(--green-deep);
}

.processing-head strong {
  font-size: 13px;
}

.processing-head > span:last-child {
  color: var(--muted);
  font-size: 11.5px;
}

.processing-steps {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px 14px;
  margin-top: 10px;
  list-style: none;
}

.processing-steps li {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--muted);
  font-size: 11.5px;
}

.processing-steps .proc-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: rgba(47, 109, 86, 0.25);
  flex-shrink: 0;
}

.processing-steps li.active {
  color: var(--green-deep);
  font-weight: 600;
}

.processing-steps li.active .proc-dot {
  background: var(--green);
  box-shadow: 0 0 0 3px rgba(47, 109, 86, 0.16);
}

.processing-steps li.done {
  color: var(--green);
}

.processing-steps li.done .proc-dot {
  background: var(--green);
}

.recognize-aside {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.guide-card,
.flow-card {
  border-radius: var(--radius-lg);
}

.guide-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 11px;
  background: var(--gold-soft);
  color: var(--gold-deep);
  flex-shrink: 0;
}

.guide-list {
  display: flex;
  flex-direction: column;
  gap: 13px;
  margin-top: 4px;
}

.guide-list li {
  display: flex;
  gap: 11px;
  align-items: flex-start;
}

.guide-no {
  flex-shrink: 0;
  width: 27px;
  height: 27px;
  border-radius: 9px;
  background: var(--surface-warm);
  color: var(--gold-deep);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-serif);
  font-size: 11px;
  font-weight: 700;
}

.guide-list strong {
  display: block;
  font-size: 12.5px;
  color: var(--ink);
  margin-bottom: 2px;
}

.guide-list p {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

.guide-foot {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 11px;
  line-height: 1.65;
}

.guide-foot .app-icon {
  flex-shrink: 0;
  margin-top: 1px;
  color: var(--gold-deep);
}

.mini-flow {
  display: flex;
  flex-direction: column;
  gap: 11px;
  margin-top: 10px;
}

.mini-flow li {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.flow-ic {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 29px;
  height: 29px;
  border-radius: 9px;
  background: var(--green-soft);
  color: var(--green-deep);
  flex-shrink: 0;
}

.mini-flow strong {
  display: block;
  font-size: 12.5px;
  color: var(--ink);
}

.mini-flow small {
  display: block;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
  margin-top: 1px;
}

.records-section {
  margin-top: 26px;
}

.records-head {
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 12px;
}

.records-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.records-tools .search-box {
  width: 220px;
}

.select-wrap.compact select {
  min-width: 118px;
  padding: 8px 30px 8px 11px;
  font-size: 12px;
  border-radius: 10px;
}

.records-error {
  margin-top: 14px;
  align-items: center;
}

.records-error .btn {
  margin-left: auto;
}

.records-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-top: 14px;
}

.record-card {
  overflow: hidden;
  cursor: pointer;
  transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
  border-radius: 18px;
}

.record-card:hover {
  transform: translateY(-2px);
  border-color: rgba(47, 109, 86, 0.25);
  box-shadow: var(--shadow-md);
}

.record-link {
  display: block;
  height: 100%;
  color: inherit;
  text-decoration: none;
  border-radius: 18px;
}

.record-link:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: -2px;
}

.record-thumb {
  position: relative;
  aspect-ratio: 16 / 10;
  background: #f0e9db;
  overflow: hidden;
}

.record-thumb :deep(.auth-image) {
  width: 100%;
  height: 100%;
}

.record-thumb-top {
  position: absolute;
  top: 10px;
  left: 10px;
  right: 10px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  pointer-events: none;
}

.record-id {
  padding: 3px 7px;
  border-radius: 7px;
  background: rgba(22, 39, 32, 0.55);
  color: rgba(255, 250, 240, 0.9);
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  backdrop-filter: blur(4px);
}

.record-thumb-bottom {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 18px 10px 9px;
  background: linear-gradient(180deg, transparent, rgba(15, 33, 27, 0.76));
  pointer-events: none;
}

.thumb-stat {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 10.5px;
  color: rgba(255, 250, 240, 0.9);
}

.thumb-stat.is-warn {
  color: #ffdf9f;
}

.thumb-stat.is-ok {
  color: #c8ecd9;
}

.record-body {
  padding: 13px 15px 14px;
}

.record-title-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.record-title-row h3 {
  font-family: var(--font-serif);
  font-size: 15px;
  line-height: 1.5;
  color: var(--ink);
  margin: 0;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
}

.record-title-row .badge {
  flex-shrink: 0;
  font-size: 10px;
  padding: 3px 7px;
}

.record-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 5px 12px;
  margin: 7px 0 10px;
  color: var(--muted);
  font-size: 11px;
}

.record-meta span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.record-failed {
  padding: 8px 10px;
  border-radius: 9px;
  background: var(--red-soft);
  color: #9c3b2e;
  font-size: 11px;
  line-height: 1.6;
}

.record-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 9px;
  border-top: 1px solid var(--line);
  font-size: 11px;
  color: var(--muted);
}

.record-level {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--surface-soft);
  font-size: 10.5px;
}

.record-go {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--green);
  font-weight: 600;
  font-size: 11.5px;
}

.load-more-row {
  display: flex;
  justify-content: center;
  margin-top: 18px;
}

.skeleton-card {
  padding: 0 0 16px;
  border-radius: 18px;
}

.thumb-skeleton {
  width: 100%;
  aspect-ratio: 16 / 10;
  border-radius: 0;
}

.skeleton-card .line-skeleton {
  margin: 12px 15px 0;
}

.w60 {
  width: 60%;
}

.w40 {
  width: 40%;
}

@media (max-width: 1180px) {
  .recognize-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .recognize-aside {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .records-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .head-chip {
    display: none;
  }
}

@media (max-width: 720px) {
  .upload-card {
    padding: 16px;
    border-radius: 20px;
  }

  .upload-card-head h2 {
    font-size: 18px;
  }

  .dropzone {
    padding: 22px 14px 18px;
    min-height: 220px;
  }

  .drop-actions {
    width: 100%;
  }

  .drop-actions .btn {
    flex: 1 1 130px;
    padding: 0 12px;
    font-size: 12.5px;
  }

  .preview-name strong {
    max-width: 180px;
  }

  .recognize-aside {
    display: flex;
  }

  .processing-steps {
    grid-template-columns: minmax(0, 1fr);
  }

  .upload-submit-row {
    flex-direction: column-reverse;
    align-items: stretch;
  }

  .upload-submit-row .btn {
    width: 100%;
  }

  .records-head {
    align-items: flex-start;
  }

  .records-tools {
    width: 100%;
  }

  .records-tools .search-box {
    width: 100%;
  }

  .records-tools .select-wrap.compact {
    flex: 1 1 120px;
  }

  .records-tools .select-wrap.compact select {
    width: 100%;
  }

  .records-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .record-card:hover {
    transform: none;
  }

  .record-go {
    font-size: 11px;
  }
}
</style>
