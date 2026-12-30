<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ApiError, api, errorHint, errorMessage } from '../api'
import AppIcon from '../components/AppIcon.vue'
import AuthImage from '../components/AuthImage.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import EmptyState from '../components/EmptyState.vue'
import Modal from '../components/Modal.vue'
import PagePicker from '../components/PagePicker.vue'
import {
  ERROR_SOURCE_LABELS,
  MEDIA_KINDS,
  MEDIA_LABELS,
  gradeTone,
  gradingStatusLabel,
  gradingStatusTone,
  reviewStatusLabel,
  reviewStatusTone,
  type MediaKind,
} from '../labels'
import { navigate, onBeforeRouteLeave, recognitionPath } from '../router'
import type { GradingStatus, Page } from '../types'
import { toast } from '../ui'
import { formatBytes, formatDate, formatDateTime, formatScore } from '../util'

/* ------------------------------------------------------------------ */
/* 本地类型：与后端 assignments.py / recognition.py 的公开结构对齐       */
/* ------------------------------------------------------------------ */

interface AssignmentStudent {
  id: number
  name: string
  class_name?: string
  student_no?: string
}

type GradedBy =
  | number
  | string
  | { id?: number; display_name?: string; name?: string; username?: string }
  | null

interface GradingInfo {
  assignment_id?: number
  grade: string | null
  score: number | null
  comment: string
  grading_status: GradingStatus | string
  graded_by: GradedBy
  graded_at: string | null
  updated_at?: string | null
}

interface SuspiciousToken {
  text: string
  pinyin?: string
  labels?: string[]
  reasons?: string[]
}

interface RecognitionLine {
  line: number
  text: string
  original?: string
  suspicious?: boolean
  changed?: boolean
  suspicious_tokens?: SuspiciousToken[]
}

interface RecognitionSummary {
  line_count?: number
  suspicious_lines?: number
  suspicious_tokens?: number
  changed_lines?: number
  char_count?: number
}

interface AssignmentPage {
  /** 识别记录编号；PagePicker 与错点 recognition_id 均使用此值 */
  id: number
  page_id?: number
  position?: number
  title?: string
  original_filename?: string
  status?: string
  review_status?: string
  student_mismatch?: boolean
  student?: AssignmentStudent | null
  images?: Partial<Record<MediaKind, string | null>>
  lines?: RecognitionLine[]
  summary?: RecognitionSummary
  created_at?: string
}

interface GradingError {
  id: number
  assignment_id?: number
  recognition_id: number | null
  recognition_title?: string | null
  page_id?: number | null
  line_no: number | null
  error_type: string
  error_label?: string | null
  category?: string
  expected?: string | null
  actual?: string | null
  note?: string | null
  created_at?: string
  updated_at?: string
}

interface AssignmentSummaryInfo {
  page_count?: number
  reviewed_pages?: number
  error_count?: number
  system_errors?: number
  student_errors?: number
  error_counts_by_type?: Record<string, number>
}

interface AssignmentDetail {
  id: number
  title: string
  student: AssignmentStudent
  assigned_date: string
  due_date: string | null
  note: string
  pages: AssignmentPage[]
  grading: GradingInfo
  errors: GradingError[]
  summary: AssignmentSummaryInfo
  created_by?: number
  created_at?: string
  updated_at?: string
}

interface ErrorTypeOption {
  code: string
  label: string
}

interface ErrorTypeGroups {
  system: ErrorTypeOption[]
  student: ErrorTypeOption[]
}

interface ErrorMeta {
  error_type_groups?: Partial<ErrorTypeGroups>
  grades?: string[]
  grading_statuses?: string[]
}

interface StudentOption {
  id: number
  name: string
  class_name?: string
  student_no?: string
}

interface PickerItem {
  id: number
  title: string
  student_id?: number | null
  student_name?: string
  created_at?: string
  review_status?: string
}

interface RecognitionCatalogItem {
  id: number
  title?: string
  student_id?: number | null
  student?: { id?: number; name?: string; class_name?: string } | null
  created_at?: string
  review_status?: string
}

interface ExportFile {
  format: string
  filename: string
  size?: number
  mime?: string
  download_url?: string
}

interface ExportRecord {
  id: number
  assignment_id?: number
  kind?: string
  formats?: string[]
  files: ExportFile[]
  created_by?: number
  created_at?: string
}

type ErrorCategory = 'system' | 'student'
type ExportFormat = 'txt' | 'docx' | 'images'

const DEFAULT_GRADES = ['优秀', '良好', '合格', '待改进']
const DEFAULT_STATUSES: GradingStatus[] = ['ungraded', 'in_progress', 'graded']
const DEFAULT_GROUPS: ErrorTypeGroups = {
  system: [
    { code: 'missed', label: '漏检盲符' },
    { code: 'misrecognized', label: '误识盲符' },
    { code: 'transcription', label: '转写/译写错误' },
    { code: 'punctuation', label: '标点错误' },
    { code: 'recognition_other', label: '识别其他' },
  ],
  student: [
    { code: 'missing', label: '漏写/漏答' },
    { code: 'extra', label: '多写' },
    { code: 'dot_error', label: '点位书写错误' },
    { code: 'wrong_char', label: '错字/错词' },
    { code: 'student_other', label: '学生其他' },
  ],
}
const ALL_FORMATS: ExportFormat[] = ['txt', 'docx', 'images']
const EXPORT_FORMATS: { value: ExportFormat; label: string; desc: string }[] = [
  { value: 'txt', label: 'TXT 文本', desc: '纯文本批改记录' },
  { value: 'docx', label: 'Word 文档', desc: '可继续编辑的批改报告' },
  { value: 'images', label: '标注图片 ZIP', desc: '各页标注图与导出说明' },
]

const props = defineProps<{ id?: string }>()

function fullError(error: unknown): string {
  const hint = errorHint(error)
  return hint ? `${errorMessage(error)}（${hint}）` : errorMessage(error)
}

function normalizeStatus(status: string | null | undefined): GradingStatus {
  return status === 'graded' || status === 'in_progress' ? status : 'ungraded'
}

const assignmentId = computed(() => (props.id ?? '').trim())

/* ------------------------------------------------------------------ */
/* 错误类型元数据                                                       */
/* ------------------------------------------------------------------ */

const meta = ref<ErrorMeta | null>(null)
const metaError = ref('')
let metaSeq = 0

const grades = computed<string[]>(() => (meta.value?.grades?.length ? meta.value.grades : DEFAULT_GRADES))
const gradingStatuses = computed<GradingStatus[]>(() => {
  const list = (meta.value?.grading_statuses ?? []).filter(
    (status): status is GradingStatus =>
      status === 'ungraded' || status === 'in_progress' || status === 'graded',
  )
  return list.length ? list : DEFAULT_STATUSES
})
const errorGroups = computed<ErrorTypeGroups>(() => {
  const groups = meta.value?.error_type_groups
  return {
    system: groups?.system?.length ? groups.system : DEFAULT_GROUPS.system,
    student: groups?.student?.length ? groups.student : DEFAULT_GROUPS.student,
  }
})

async function loadMeta(): Promise<void> {
  const seq = ++metaSeq
  metaError.value = ''
  try {
    const res = await api.get<ErrorMeta>('/assignments/meta/errors')
    if (seq === metaSeq) meta.value = res
  } catch (error) {
    if (seq === metaSeq) metaError.value = fullError(error)
  }
}

/* ------------------------------------------------------------------ */
/* 作业详情                                                             */
/* ------------------------------------------------------------------ */

const detail = ref<AssignmentDetail | null>(null)
const loading = ref(true)
const loadError = ref('')
const loadErrorStatus = ref(0)
const refreshing = ref(false)
let detailSeq = 0

const pages = computed<AssignmentPage[]>(() => detail.value?.pages ?? [])
const activePageId = ref<number | null>(null)
const activePage = computed<AssignmentPage | null>(
  () => pages.value.find((page) => page.id === activePageId.value) ?? null,
)
const activePageIndex = computed(() => pages.value.findIndex((page) => page.id === activePageId.value))

const pagePanelEl = ref<HTMLElement | null>(null)

async function loadDetail(): Promise<void> {
  const id = assignmentId.value
  if (!id) {
    loading.value = false
    loadError.value = '缺少作业编号，无法加载作业详情。'
    loadErrorStatus.value = 400
    return
  }
  const seq = ++detailSeq
  loading.value = true
  loadError.value = ''
  loadErrorStatus.value = 0
  try {
    const res = await api.get<AssignmentDetail>(`/assignments/${encodeURIComponent(id)}`)
    if (seq !== detailSeq) return
    applyDetail(res, true)
  } catch (error) {
    if (seq !== detailSeq) return
    loadError.value = fullError(error)
    loadErrorStatus.value = error instanceof ApiError ? error.status : 0
  } finally {
    if (seq === detailSeq) loading.value = false
  }
}

/** 静默刷新详情（用于错点增删改后同步统计与批改状态）；保留未保存的批改草稿。 */
async function refreshDetail(): Promise<boolean> {
  const id = assignmentId.value
  if (!id) return false
  const seq = ++detailSeq
  try {
    const res = await api.get<AssignmentDetail>(`/assignments/${encodeURIComponent(id)}`)
    if (seq !== detailSeq) return false
    applyDetail(res, false)
    return true
  } catch (error) {
    if (seq === detailSeq) toast(fullError(error), 'error')
    return false
  }
}

function ensureActivePage(next: AssignmentDetail): void {
  if (activePageId.value != null && next.pages.some((page) => page.id === activePageId.value)) return
  activePageId.value = next.pages[0]?.id ?? null
}

function applyDetail(next: AssignmentDetail, syncGrading: boolean): void {
  const wasDirty = gradingDirty.value
  const prev = detail.value
  detail.value = next
  ensureActivePage(next)
  if (syncGrading || !wasDirty || !prev) {
    syncGradingForm()
    return
  }
  // 新增/修改错点会让后端把“未批改”自动推进为“批改中”；草稿状态下只同步这一状态，避免保存时把它退回“未批改”。
  if (
    prev.grading.grading_status === 'ungraded' &&
    next.grading.grading_status === 'in_progress' &&
    gradingForm.grading_status === 'ungraded' &&
    !gradingForm.grade &&
    !gradingScoreText().trim()
  ) {
    gradingForm.grading_status = 'in_progress'
  }
}

async function manualRefresh(): Promise<void> {
  if (refreshing.value) return
  refreshing.value = true
  const ok = await refreshDetail()
  refreshing.value = false
  if (ok) toast('作业详情已刷新')
}

/* ------------------------------------------------------------------ */
/* 错点分组与展示辅助                                                   */
/* ------------------------------------------------------------------ */

function errorCategory(err: GradingError): ErrorCategory {
  if (err.category === 'system' || err.category === 'student') return err.category
  const groups = errorGroups.value
  if (groups.student.some((item) => item.code === err.error_type)) return 'student'
  if (groups.system.some((item) => item.code === err.error_type)) return 'system'
  return 'student'
}

function errorTypeLabel(err: GradingError): string {
  if (err.error_label) return err.error_label
  const groups = errorGroups.value
  return [...groups.system, ...groups.student].find((item) => item.code === err.error_type)?.label ?? err.error_type
}

const systemErrorList = computed<GradingError[]>(() =>
  (detail.value?.errors ?? []).filter((err) => errorCategory(err) === 'system'),
)
const studentErrorList = computed<GradingError[]>(() =>
  (detail.value?.errors ?? []).filter((err) => errorCategory(err) === 'student'),
)

const summary = computed(() => {
  const current = detail.value
  const errors = current?.errors ?? []
  const info = current?.summary
  const list = current?.pages ?? []
  return {
    pageCount: info?.page_count ?? list.length,
    reviewedPages: info?.reviewed_pages ?? list.filter((page) => page.review_status === 'reviewed').length,
    errorCount: info?.error_count ?? errors.length,
    systemErrors: info?.system_errors ?? errors.filter((err) => errorCategory(err) === 'system').length,
    studentErrors: info?.student_errors ?? errors.filter((err) => errorCategory(err) === 'student').length,
  }
})

const errorGroupViews = computed(() => [
  {
    key: 'system' as const,
    title: ERROR_SOURCE_LABELS.system || '系统识别问题',
    badge: '模型 / 转写问题 · 不计入学生错点',
    badgeClass: 'badge-amber',
    desc: '用于标记模型误识、漏检或转写/译写等系统侧问题，只用于改进识别与转写，不统计为学生错点。',
    items: systemErrorList.value,
  },
  {
    key: 'student' as const,
    title: ERROR_SOURCE_LABELS.student || '学生书写问题',
    badge: '计入学生错点',
    badgeClass: 'badge-gold',
    desc: '学生在盲文书写、点位或字词上出现的错误，计入学生错点统计。',
    items: studentErrorList.value,
  },
])

function pageLabelForError(err: GradingError): string {
  if (err.recognition_id == null) return '未关联页面'
  const index = pages.value.findIndex((page) => page.id === err.recognition_id)
  const page = index >= 0 ? pages.value[index] : null
  const parts: string[] = []
  if (index >= 0) parts.push(`第 ${index + 1} 页`)
  parts.push(page?.title || err.recognition_title || `识别记录 #${err.recognition_id}`)
  return parts.join(' · ')
}

function errorLinePreview(err: GradingError): string {
  if (err.recognition_id == null || err.line_no == null) return ''
  const page = pages.value.find((item) => item.id === err.recognition_id)
  const line = page?.lines?.find((item) => item.line === err.line_no)
  const text = line?.text || line?.original || ''
  return text.length > 80 ? `${text.slice(0, 80)}…` : text
}

async function focusPageForError(err: GradingError): Promise<void> {
  if (err.recognition_id == null) return
  if (!pages.value.some((page) => page.id === err.recognition_id)) return
  activePageId.value = err.recognition_id
  await nextTick()
  pagePanelEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

/* ------------------------------------------------------------------ */
/* 批改区                                                               */
/* ------------------------------------------------------------------ */

const gradingForm = reactive({
  grade: '',
  score: '' as string | number,
  comment: '',
  grading_status: 'ungraded' as GradingStatus,
})
const gradingSaving = ref(false)
const gradingError = ref('')

function gradingScoreText(): string {
  // `<input type="number">` 的 v-model 会把输入自动转成 number，统一转回字符串再校验。
  return gradingForm.score === '' || gradingForm.score === null || gradingForm.score === undefined
    ? ''
    : String(gradingForm.score)
}

function syncGradingForm(): void {
  const grading = detail.value?.grading
  gradingForm.grading_status = normalizeStatus(grading?.grading_status)
  gradingForm.grade = grading?.grade ?? ''
  gradingForm.score = grading?.score == null ? '' : String(grading.score)
  gradingForm.comment = grading?.comment ?? ''
  gradingError.value = ''
}

const activeGradingStatus = computed<GradingStatus>(() => normalizeStatus(detail.value?.grading.grading_status))

const gradingDirty = computed<boolean>(() => {
  const grading = detail.value?.grading
  if (!grading) return false
  return (
    gradingForm.grade !== (grading.grade ?? '') ||
    gradingScoreText().trim() !== (grading.score == null ? '' : String(grading.score)) ||
    gradingForm.comment !== (grading.comment ?? '') ||
    gradingForm.grading_status !== normalizeStatus(grading.grading_status)
  )
})

const leaveConfirmOpen = ref(false)
let leaveResolver: ((allowed: boolean) => void) | null = null

function confirmLeave(): Promise<boolean> | boolean {
  if (!gradingDirty.value) return true
  return new Promise<boolean>((resolve) => {
    leaveResolver = resolve
    leaveConfirmOpen.value = true
  })
}

function resolveLeave(allowed: boolean): void {
  leaveConfirmOpen.value = false
  const resolver = leaveResolver
  leaveResolver = null
  resolver?.(allowed)
}

// 批改区有未保存内容时，侧栏切换、页面内跳转及浏览器前进/后退都先弹确认。
onBeforeRouteLeave(() => confirmLeave())

const gradeOptions = computed<string[]>(() => {
  const list = [...grades.value]
  if (gradingForm.grade && !list.includes(gradingForm.grade)) list.unshift(gradingForm.grade)
  return list
})

const statusOptions = computed<{ code: GradingStatus; label: string }[]>(() => {
  const codes = [...gradingStatuses.value]
  if (!codes.includes(gradingForm.grading_status)) codes.push(gradingForm.grading_status)
  return codes.map((code) => ({ code, label: gradingStatusLabel(code) }))
})

const gradedByDisplay = computed<string>(() => {
  const raw = detail.value?.grading.graded_by
  if (raw == null || raw === '') return '—'
  if (typeof raw === 'number') return `用户 #${raw}`
  if (typeof raw === 'string') return raw
  const name = raw.display_name || raw.name || raw.username || ''
  if (name) return name
  return raw.id != null ? `用户 #${raw.id}` : '—'
})

function onGradeChange(): void {
  if (gradingForm.grade && gradingForm.grading_status === 'ungraded') {
    gradingForm.grading_status = 'graded'
  }
}

function onScoreInput(): void {
  if (gradingScoreText().trim() !== '' && gradingForm.grading_status === 'ungraded') {
    gradingForm.grading_status = 'in_progress'
  }
}

function onStatusChange(): void {
  if (gradingForm.grading_status === 'ungraded') {
    gradingForm.grade = ''
    gradingForm.score = ''
  }
}

function resetGrading(): void {
  if (gradingSaving.value) return
  syncGradingForm()
}

async function saveGrading(): Promise<void> {
  if (gradingSaving.value || !detail.value || !assignmentId.value) return
  gradingError.value = ''
  const id = assignmentId.value

  const grade = gradingForm.grade.trim()
  if (grade && !grades.value.includes(grade)) {
    gradingError.value = '请选择有效的批改等级。'
    return
  }
  const scoreText = gradingScoreText().trim()
  let score: number | null = null
  if (scoreText !== '') {
    if (!/^\d+(\.\d+)?$/.test(scoreText)) {
      gradingError.value = '分数必须是 0–100 之间的数字。'
      return
    }
    const parsed = Number(scoreText)
    if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) {
      gradingError.value = '分数必须在 0–100 之间。'
      return
    }
    score = Number(formatScore(scoreText))
  }

  let status = normalizeStatus(gradingForm.grading_status)
  if (status === 'ungraded' && (grade || score !== null)) {
    status = grade ? 'graded' : 'in_progress'
  }
  if (status === 'graded' && !grade) {
    gradingError.value = '批改状态为“已批改”时，请先选择等级。'
    return
  }
  if (gradingForm.comment.length > 3000) {
    gradingError.value = '评语不能超过 3000 个字。'
    return
  }

  gradingSaving.value = true
  try {
    const res = await api.patch<AssignmentDetail>(
      `/assignments/${encodeURIComponent(id)}/grading`,
      {
        grade: grade || null,
        score,
        comment: gradingForm.comment.trim(),
        grading_status: status,
      },
    )
    if (assignmentId.value !== id) return
    applyDetail(res, true)
    toast('批改结果已保存')
  } catch (error) {
    gradingError.value = fullError(error)
  } finally {
    gradingSaving.value = false
  }
}

/* ------------------------------------------------------------------ */
/* 编辑作业信息（含页面组成）                                           */
/* ------------------------------------------------------------------ */

const editOpen = ref(false)
const editSaving = ref(false)
const editError = ref('')
const editForm = reactive({
  title: '',
  student_id: null as number | null,
  assigned_date: '',
  due_date: '',
  note: '',
})
const editRecognitionIds = ref<number[]>([])

const STUDENT_OPTION_LIMIT = 500
const RECOGNITION_PAGE_SIZE = 50

const students = ref<StudentOption[]>([])
const studentsTotal = ref(0)
const studentsLoaded = ref(false)
const studentsLoading = ref(false)
const studentsError = ref('')
let studentsSeq = 0

const recognitionCatalog = ref<PickerItem[]>([])
const recognitionTotal = ref(0)
const recognitionOffset = ref(0)
const recognitionQuery = ref('')
const recognitionLoadedQuery = ref('')
const recognitionsLoaded = ref(false)
const recognitionsLoading = ref(false)
const recognitionsError = ref('')
let recognitionPendingOffset = 0
let recognitionPendingQuery = ''
let recognitionSeq = 0
const catalogCache = reactive<Record<number, PickerItem>>({})

const studentsTruncated = computed<boolean>(() => studentsTotal.value > students.value.length)

const studentOptions = computed<StudentOption[]>(() => {
  const list = [...students.value]
  const current = detail.value?.student
  if (current && !list.some((item) => item.id === current.id)) {
    list.unshift({
      id: current.id,
      name: current.name,
      class_name: current.class_name,
      student_no: current.student_no,
    })
  }
  return list
})

const knownPages = computed<Record<number, PickerItem>>(() => {
  const map: Record<number, PickerItem> = {}
  for (const page of pages.value) {
    map[page.id] = {
      id: page.id,
      title: page.title || `识别记录 #${page.id}`,
      student_id: page.student?.id ?? null,
      student_name: page.student?.name || '未关联学生',
      created_at: page.created_at,
      review_status: page.review_status,
    }
  }
  return map
})

const pickerKnown = computed<Record<number, PickerItem>>(() => {
  const map: Record<number, PickerItem> = { ...knownPages.value }
  for (const item of Object.values(catalogCache)) map[item.id] = item
  return map
})

const recognitionPage = computed<number>(
  () => Math.floor(recognitionOffset.value / RECOGNITION_PAGE_SIZE) + 1,
)
const recognitionPageCount = computed<number>(() =>
  Math.max(1, Math.ceil(recognitionTotal.value / RECOGNITION_PAGE_SIZE)),
)
const hasPrevRecognitionPage = computed<boolean>(() => recognitionOffset.value > 0)
const hasNextRecognitionPage = computed<boolean>(
  () => recognitionOffset.value + RECOGNITION_PAGE_SIZE < recognitionTotal.value,
)
const recognitionRangeStart = computed<number>(() =>
  recognitionTotal.value === 0 ? 0 : recognitionOffset.value + 1,
)
const recognitionRangeEnd = computed<number>(() =>
  Math.min(recognitionTotal.value, recognitionOffset.value + recognitionCatalog.value.length),
)
const searchEmpty = computed<boolean>(
  () =>
    !recognitionsLoading.value &&
    !recognitionsError.value &&
    Boolean(recognitionLoadedQuery.value) &&
    recognitionCatalog.value.length === 0,
)
const catalogEmptyOverride = computed<boolean>(
  () => searchEmpty.value || Boolean(recognitionsError.value),
)

function mapRecognitionItem(item: RecognitionCatalogItem): PickerItem {
  return {
    id: item.id,
    title: item.title || `识别记录 #${item.id}`,
    student_id: item.student?.id ?? item.student_id ?? null,
    student_name: item.student?.name || '未关联学生',
    created_at: item.created_at,
    review_status: item.review_status,
  }
}

function buildRecognitionQuery(query: string, offset: number): string {
  const params = new URLSearchParams()
  params.set('q', query)
  params.set('limit', String(RECOGNITION_PAGE_SIZE))
  params.set('offset', String(offset))
  params.set('status', 'completed')
  return params.toString()
}

async function loadStudents(force = false): Promise<void> {
  if (studentsLoading.value) return
  if (studentsLoaded.value && !force) return
  const seq = ++studentsSeq
  studentsLoading.value = true
  studentsError.value = ''
  try {
    const res = await api.get<Page<StudentOption>>(`/students?limit=${STUDENT_OPTION_LIMIT}&offset=0`)
    if (seq !== studentsSeq) return
    students.value = Array.isArray(res?.items) ? res.items : []
    studentsTotal.value = typeof res?.total === 'number' ? res.total : students.value.length
    studentsLoaded.value = true
  } catch (error) {
    if (seq === studentsSeq) studentsError.value = fullError(error)
  } finally {
    if (seq === studentsSeq) studentsLoading.value = false
  }
}

async function loadRecognitionCatalog(
  offset = recognitionOffset.value,
  force = false,
  query = recognitionLoadedQuery.value,
): Promise<void> {
  if (recognitionsLoading.value && !force) return
  const targetOffset = Math.max(0, offset)
  const targetQuery = query.trim()
  if (
    !force &&
    recognitionsLoaded.value &&
    targetOffset === recognitionOffset.value &&
    targetQuery === recognitionLoadedQuery.value
  ) {
    return
  }
  const seq = ++recognitionSeq
  recognitionPendingOffset = targetOffset
  recognitionPendingQuery = targetQuery
  recognitionsLoading.value = true
  recognitionsError.value = ''
  try {
    let requestOffset = targetOffset
    for (let attempt = 0; attempt < 2; attempt += 1) {
      const res = await api.get<Page<RecognitionCatalogItem>>(
        `/recognitions?${buildRecognitionQuery(targetQuery, requestOffset)}`,
      )
      if (seq !== recognitionSeq) return
      const items = Array.isArray(res?.items) ? res.items : []
      const total = typeof res?.total === 'number' ? res.total : items.length
      if (items.length === 0 && total > 0 && requestOffset >= total) {
        const lastOffset = Math.max(
          0,
          Math.floor((total - 1) / RECOGNITION_PAGE_SIZE) * RECOGNITION_PAGE_SIZE,
        )
        if (lastOffset !== requestOffset) {
          requestOffset = lastOffset
          continue
        }
      }
      recognitionOffset.value = requestOffset
      recognitionTotal.value = total
      recognitionLoadedQuery.value = targetQuery
      recognitionCatalog.value = items.map(mapRecognitionItem)
      for (const item of recognitionCatalog.value) catalogCache[item.id] = item
      recognitionsLoaded.value = true
      break
    }
  } catch (error) {
    if (seq === recognitionSeq) recognitionsError.value = fullError(error)
  } finally {
    if (seq === recognitionSeq) recognitionsLoading.value = false
  }
}

async function ensureCatalog(): Promise<void> {
  await Promise.allSettled([loadStudents(), loadRecognitionCatalog()])
}

function retryStudents(): void {
  if (studentsLoading.value) return
  void loadStudents(true)
}

function retryRecognitionCatalog(): void {
  if (recognitionsLoading.value) return
  void loadRecognitionCatalog(recognitionPendingOffset, true, recognitionPendingQuery)
}

function applyRecognitionSearch(): void {
  void loadRecognitionCatalog(0, true, recognitionQuery.value.trim())
}

function onRecognitionInput(event: Event): void {
  // 直接取输入框当前值，避免 v-model 与 @input 的更新顺序影响搜索关键词
  const target = event.target as HTMLInputElement | null
  const value = target ? target.value : recognitionQuery.value
  void loadRecognitionCatalog(0, true, value.trim())
}

function submitRecognitionSearch(): void {
  applyRecognitionSearch()
}

function clearRecognitionSearch(): void {
  recognitionQuery.value = ''
  applyRecognitionSearch()
}

function goRecognitionPage(delta: number): void {
  if (recognitionsLoading.value) return
  const nextOffset = recognitionOffset.value + delta * RECOGNITION_PAGE_SIZE
  if (nextOffset < 0 || nextOffset >= recognitionTotal.value) return
  void loadRecognitionCatalog(nextOffset, true, recognitionLoadedQuery.value)
}

function openEdit(): void {
  const current = detail.value
  if (!current || editSaving.value || deleting.value) return
  editForm.title = current.title
  editForm.student_id = current.student?.id ?? null
  editForm.assigned_date = current.assigned_date ?? ''
  editForm.due_date = current.due_date ?? ''
  editForm.note = current.note ?? ''
  editRecognitionIds.value = current.pages.map((page) => page.id)
  editError.value = ''
  editOpen.value = true
  void ensureCatalog()
}

function closeEdit(): void {
  if (editSaving.value) return
  editOpen.value = false
  editError.value = ''
}

async function submitEdit(): Promise<void> {
  if (editSaving.value || !detail.value || !assignmentId.value) return
  editError.value = ''
  const id = assignmentId.value

  const title = editForm.title.trim()
  if (!title) {
    editError.value = '请填写作业标题。'
    return
  }
  if (title.length > 120) {
    editError.value = '作业标题不能超过 120 个字。'
    return
  }
  if (editForm.student_id == null) {
    editError.value = '请选择学生。'
    return
  }
  const assignedDate = editForm.assigned_date.trim()
  if (!assignedDate) {
    editError.value = '请选择布置日期。'
    return
  }
  const dueDate = editForm.due_date.trim()
  if (dueDate && dueDate < assignedDate) {
    editError.value = '截止日期不能早于布置日期。'
    return
  }
  if (editForm.note.length > 2000) {
    editError.value = '备注不能超过 2000 个字。'
    return
  }
  const ids = editRecognitionIds.value
  if (!ids.length) {
    editError.value = '请至少保留一页识别记录。'
    return
  }
  if (ids.length > 100) {
    editError.value = '一个作业最多包含 100 页识别记录。'
    return
  }

  editSaving.value = true
  try {
    const res = await api.patch<AssignmentDetail>(`/assignments/${encodeURIComponent(id)}`, {
      title,
      student_id: editForm.student_id,
      assigned_date: assignedDate,
      due_date: dueDate || null,
      note: editForm.note.trim(),
      recognition_ids: ids,
    })
    if (assignmentId.value !== id) return
    applyDetail(res, false)
    editOpen.value = false
    toast('作业信息已更新')
  } catch (error) {
    editError.value = fullError(error)
  } finally {
    editSaving.value = false
  }
}

/* ------------------------------------------------------------------ */
/* 删除作业                                                             */
/* ------------------------------------------------------------------ */

const deleteOpen = ref(false)
const deleting = ref(false)

function askDelete(): void {
  if (deleting.value || editSaving.value) return
  deleteOpen.value = true
}

function closeDelete(): void {
  if (deleting.value) return
  deleteOpen.value = false
}

async function confirmDelete(): Promise<void> {
  if (deleting.value || !assignmentId.value) return
  deleting.value = true
  try {
    await api.delete(`/assignments/${encodeURIComponent(assignmentId.value)}`)
    deleteOpen.value = false
    // 作业已删除，丢弃批改区未保存内容，避免离开时再被未保存确认拦住。
    syncGradingForm()
    toast('作业已删除')
    navigate('/assignments')
  } catch (error) {
    toast(fullError(error), 'error')
  } finally {
    deleting.value = false
  }
}

/* ------------------------------------------------------------------ */
/* 错点记录：新增 / 编辑 / 删除                                         */
/* ------------------------------------------------------------------ */

const errorModalOpen = ref(false)
const errorSaving = ref(false)
const errorFormError = ref('')
const errorEditing = ref<GradingError | null>(null)
const errorForm = reactive({
  category: 'student' as ErrorCategory,
  error_type: '',
  recognition_id: null as number | null,
  line_no: '',
  expected: '',
  actual: '',
  note: '',
})

const errorTypeOptions = computed<ErrorTypeOption[]>(() => errorGroups.value[errorForm.category])

const errorPage = computed<AssignmentPage | null>(() => {
  if (errorForm.recognition_id == null) return null
  return pages.value.find((page) => page.id === errorForm.recognition_id) ?? null
})

const errorLineChoices = computed<{ line: number; text: string }[]>(() => {
  const page = errorPage.value
  if (!page) return []
  const seen = new Set<number>()
  const list: { line: number; text: string }[] = []
  for (const item of page.lines ?? []) {
    if (typeof item.line !== 'number' || seen.has(item.line)) continue
    seen.add(item.line)
    list.push({ line: item.line, text: item.text || item.original || '（空行）' })
  }
  list.sort((a, b) => a.line - b.line)
  if (errorForm.line_no !== '') {
    const existing = Number(errorForm.line_no)
    if (Number.isInteger(existing) && existing > 0 && !seen.has(existing)) {
      list.push({ line: existing, text: '（当前记录行）' })
    }
  }
  return list
})

function openCreateError(category: ErrorCategory): void {
  if (errorSaving.value || errorDeleting.value) return
  errorEditing.value = null
  errorForm.category = category
  errorForm.error_type = errorTypeOptions.value[0]?.code ?? ''
  errorForm.recognition_id = activePage.value?.id ?? null
  errorForm.line_no = ''
  errorForm.expected = ''
  errorForm.actual = ''
  errorForm.note = ''
  errorFormError.value = ''
  errorModalOpen.value = true
}

function openEditError(err: GradingError): void {
  if (errorSaving.value || errorDeleting.value) return
  errorEditing.value = err
  errorForm.category = errorCategory(err)
  const options = errorTypeOptions.value
  errorForm.error_type = options.some((item) => item.code === err.error_type)
    ? err.error_type
    : (options[0]?.code ?? err.error_type)
  const pageId = err.recognition_id ?? null
  errorForm.recognition_id = pageId != null && pages.value.some((page) => page.id === pageId) ? pageId : null
  errorForm.line_no = err.line_no != null ? String(err.line_no) : ''
  errorForm.expected = err.expected ?? ''
  errorForm.actual = err.actual ?? ''
  errorForm.note = err.note ?? ''
  errorFormError.value = ''
  errorModalOpen.value = true
}

function closeErrorModal(): void {
  if (errorSaving.value) return
  errorModalOpen.value = false
  errorFormError.value = ''
}

function onErrorCategoryChange(): void {
  errorForm.error_type = errorTypeOptions.value[0]?.code ?? ''
}

function onErrorPageChange(): void {
  if (errorForm.recognition_id == null) {
    errorForm.line_no = ''
    return
  }
  const page = pages.value.find((item) => item.id === errorForm.recognition_id)
  if (!page) {
    errorForm.recognition_id = null
    errorForm.line_no = ''
    return
  }
  if (errorForm.line_no !== '') {
    const lineNo = Number(errorForm.line_no)
    if (!(page.lines ?? []).some((item) => item.line === lineNo)) errorForm.line_no = ''
  }
}

async function submitErrorForm(): Promise<void> {
  if (errorSaving.value || !assignmentId.value || !detail.value) return
  errorFormError.value = ''
  const id = assignmentId.value

  const type = errorForm.error_type
  if (!type || !errorTypeOptions.value.some((item) => item.code === type)) {
    errorFormError.value = '请选择错误类型。'
    return
  }
  const recognitionId = errorForm.recognition_id
  if (recognitionId != null && !pages.value.some((page) => page.id === recognitionId)) {
    errorFormError.value = '所属页面不属于当前作业，请重新选择。'
    return
  }
  let lineNo: number | null = null
  if (errorForm.line_no.trim() !== '') {
    if (recognitionId == null) {
      errorFormError.value = '填写行号前，请先选择所属页面。'
      return
    }
    const parsed = Number(errorForm.line_no)
    if (!Number.isInteger(parsed) || parsed < 1) {
      errorFormError.value = '行号必须是大于 0 的整数。'
      return
    }
    lineNo = parsed
  }
  const expected = errorForm.expected.trim()
  const actual = errorForm.actual.trim()
  const note = errorForm.note.trim()
  if (!expected && !actual && !note) {
    errorFormError.value = '请至少填写正确内容、实际内容或说明中的一项。'
    return
  }
  if (expected.length > 500 || actual.length > 500) {
    errorFormError.value = '正确内容和实际内容均不能超过 500 个字。'
    return
  }
  if (note.length > 1000) {
    errorFormError.value = '说明不能超过 1000 个字。'
    return
  }

  const payload = {
    error_type: type,
    recognition_id: recognitionId,
    line_no: lineNo,
    expected,
    actual,
    note,
  }
  const wasEdit = Boolean(errorEditing.value)
  errorSaving.value = true
  try {
    if (errorEditing.value) {
      await api.patch<GradingError>(
        `/assignments/${encodeURIComponent(id)}/errors/${errorEditing.value.id}`,
        payload,
      )
    } else {
      await api.post<GradingError>(`/assignments/${encodeURIComponent(id)}/errors`, payload)
    }
    if (assignmentId.value !== id) return
    const synced = await refreshDetail()
    errorModalOpen.value = false
    errorFormError.value = ''
    if (synced) {
      toast(wasEdit ? '错点记录已更新' : '错点记录已添加')
    } else {
      toast(wasEdit ? '错点已更新，但列表刷新失败，请稍后点击“刷新”' : '错点已添加，但列表刷新失败，请稍后点击“刷新”', 'warning')
    }
  } catch (error) {
    errorFormError.value = fullError(error)
  } finally {
    errorSaving.value = false
  }
}

const errorDeleteOpen = ref(false)
const errorDeleting = ref(false)
const errorDeleteTarget = ref<GradingError | null>(null)

function askDeleteError(err: GradingError): void {
  if (errorDeleting.value || errorSaving.value) return
  errorDeleteTarget.value = err
  errorDeleteOpen.value = true
}

function closeDeleteError(): void {
  if (errorDeleting.value) return
  errorDeleteOpen.value = false
  errorDeleteTarget.value = null
}

async function confirmDeleteError(): Promise<void> {
  const target = errorDeleteTarget.value
  if (!target || errorDeleting.value || !assignmentId.value) return
  const id = assignmentId.value
  errorDeleting.value = true
  try {
    await api.delete(`/assignments/${encodeURIComponent(id)}/errors/${target.id}`)
    if (assignmentId.value !== id) return
    const synced = await refreshDetail()
    errorDeleteOpen.value = false
    errorDeleteTarget.value = null
    if (synced) {
      toast('错点记录已删除')
    } else {
      toast('错点已删除，但列表刷新失败，请稍后点击“刷新”', 'warning')
    }
  } catch (error) {
    toast(fullError(error), 'error')
  } finally {
    errorDeleting.value = false
  }
}

/* ------------------------------------------------------------------ */
/* 导出与下载                                                           */
/* ------------------------------------------------------------------ */

const exportFormats = ref<ExportFormat[]>([...ALL_FORMATS])
const exporting = ref(false)
const exportError = ref('')
const exportResult = ref<ExportRecord | null>(null)
const downloadError = ref('')
const downloading = reactive<Record<string, boolean>>({})

function toggleExportFormat(format: ExportFormat): void {
  if (exporting.value) return
  const selected = new Set<ExportFormat>(exportFormats.value)
  if (selected.has(format)) selected.delete(format)
  else selected.add(format)
  exportFormats.value = ALL_FORMATS.filter((item) => selected.has(item))
  exportError.value = ''
}

function exportFormatLabel(format: string): string {
  return EXPORT_FORMATS.find((item) => item.value === format)?.label ?? format.toUpperCase()
}

async function runExport(): Promise<void> {
  if (exporting.value || !assignmentId.value) return
  exportError.value = ''
  downloadError.value = ''
  const id = assignmentId.value
  if (!exportFormats.value.length) {
    exportError.value = '请至少选择一种导出格式。'
    return
  }
  exporting.value = true
  try {
    const res = await api.post<ExportRecord>(`/assignments/${encodeURIComponent(id)}/export`, {
      formats: [...exportFormats.value],
    })
    if (assignmentId.value !== id) return
    if (!res || !Array.isArray(res.files)) {
      exportError.value = '导出接口返回的数据不完整，请稍后重试。'
      return
    }
    exportResult.value = res
    toast('导出文件已生成，可在下方下载')
  } catch (error) {
    exportError.value = fullError(error)
  } finally {
    exporting.value = false
  }
}

function downloadKey(exportId: number, format: string): string {
  return `${exportId}:${format}`
}

function isDownloading(exportId: number, format: string): boolean {
  return Boolean(downloading[downloadKey(exportId, format)])
}

async function downloadFile(exportId: number, file: ExportFile): Promise<void> {
  const key = downloadKey(exportId, file.format)
  if (downloading[key]) return
  downloading[key] = true
  downloadError.value = ''
  try {
    await api.download(`/exports/${exportId}/files/${encodeURIComponent(file.format)}`, file.filename || 'download')
    toast(`已开始下载：${file.filename || exportFormatLabel(file.format)}`)
  } catch (error) {
    const message = fullError(error)
    downloadError.value = message
    toast(message, 'error')
  } finally {
    downloading[key] = false
  }
}

/* ------------------------------------------------------------------ */
/* 页面查看、页签与离开保护                                             */
/* ------------------------------------------------------------------ */

const mediaKind = ref<MediaKind>('annotated')
const zoomed = ref(false)

const availableKinds = computed<MediaKind[]>(() => {
  const images = activePage.value?.images
  return MEDIA_KINDS.filter((kind) => Boolean(images && images[kind]))
})

const currentMedia = computed<MediaKind | null>(() => {
  const kinds = availableKinds.value
  if (kinds.includes(mediaKind.value)) return mediaKind.value
  if (kinds.includes('annotated')) return 'annotated'
  return kinds[0] ?? null
})

const activeImageUrl = computed<string>(() => {
  const page = activePage.value
  const kind = currentMedia.value
  if (!page || !kind) return ''
  return page.images?.[kind] ?? ''
})

const activeLines = computed<RecognitionLine[]>(() => activePage.value?.lines ?? [])
const activeSuspiciousCount = computed<number>(() => activeLines.value.filter((line) => line.suspicious).length)

watch([activePageId, currentMedia], () => {
  zoomed.value = false
})

function selectPage(id: number): void {
  if (activePageId.value === id) return
  activePageId.value = id
}

function onTabsKeydown(event: KeyboardEvent): void {
  const total = pages.value.length
  if (!total) return
  const currentIndex = pages.value.findIndex((page) => page.id === activePageId.value)
  let nextIndex = currentIndex
  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') nextIndex = (currentIndex + 1 + total) % total
  else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') nextIndex = (currentIndex - 1 + total) % total
  else if (event.key === 'Home') nextIndex = 0
  else if (event.key === 'End') nextIndex = total - 1
  else return
  event.preventDefault()
  const target = pages.value[nextIndex]
  if (!target) return
  selectPage(target.id)
  void nextTick(() => {
    document.getElementById(`page-tab-${target.id}`)?.focus()
  })
}

function goBack(): void {
  navigate('/assignments')
}

function goRecognize(recognitionId: number | null | undefined): void {
  if (recognitionId == null) return
  navigate(recognitionPath(recognitionId))
}

function onBeforeUnload(event: BeforeUnloadEvent): void {
  if (!gradingDirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

/* ------------------------------------------------------------------ */
/* 初始化、id 切换与清理                                                */
/* ------------------------------------------------------------------ */

function cancelRecognitionBrowse(): void {
  recognitionSeq += 1
  studentsSeq += 1
  recognitionQuery.value = ''
  recognitionLoadedQuery.value = ''
  recognitionOffset.value = 0
  recognitionTotal.value = 0
  recognitionPendingOffset = 0
  recognitionPendingQuery = ''
  recognitionCatalog.value = []
  recognitionsLoaded.value = false
  recognitionsLoading.value = false
  recognitionsError.value = ''
  studentsLoaded.value = false
  studentsLoading.value = false
  studentsError.value = ''
}

function resetForId(): void {
  detailSeq += 1
  detail.value = null
  loading.value = true
  loadError.value = ''
  loadErrorStatus.value = 0
  refreshing.value = false
  activePageId.value = null
  mediaKind.value = 'annotated'
  zoomed.value = false

  editOpen.value = false
  editSaving.value = false
  editError.value = ''
  editRecognitionIds.value = []
  cancelRecognitionBrowse()

  deleteOpen.value = false
  deleting.value = false

  errorModalOpen.value = false
  errorSaving.value = false
  errorFormError.value = ''
  errorEditing.value = null
  errorDeleteOpen.value = false
  errorDeleting.value = false
  errorDeleteTarget.value = null
  Object.assign(errorForm, {
    category: 'student',
    error_type: '',
    recognition_id: null,
    line_no: '',
    expected: '',
    actual: '',
    note: '',
  })

  exportFormats.value = [...ALL_FORMATS]
  exporting.value = false
  exportError.value = ''
  exportResult.value = null
  downloadError.value = ''
  for (const key of Object.keys(downloading)) delete downloading[key]

  syncGradingForm()
}

watch(
  () => props.id,
  () => {
    resetForId()
    void loadDetail()
  },
)

onMounted(() => {
  window.addEventListener('beforeunload', onBeforeUnload)
  void loadMeta()
  void loadDetail()
})

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', onBeforeUnload)
  detailSeq += 1
  metaSeq += 1
  studentsSeq += 1
  recognitionSeq += 1
})
</script>

<template>
  <div class="page assignment-detail">
    <!-- 加载骨架 -->
    <template v-if="loading">
      <div class="back-row">
        <button type="button" class="back-link" @click="goBack">
          <AppIcon name="back" :size="16" /> 批改记录
        </button>
      </div>
      <div class="skeleton-hero card card-pad" aria-busy="true" aria-live="polite">
        <span class="sr-only">正在加载作业详情…</span>
        <div class="skeleton skel-line skel-w-30"></div>
        <div class="skeleton skel-line skel-title"></div>
        <div class="skeleton skel-line skel-w-60"></div>
        <div class="skel-stats">
          <div v-for="n in 4" :key="n" class="skeleton skel-stat"></div>
        </div>
      </div>
      <div class="detail-grid">
        <div class="skeleton skel-card"></div>
        <div class="skel-col">
          <div class="skeleton skel-card skel-card-sm"></div>
          <div class="skeleton skel-card skel-card-sm"></div>
        </div>
      </div>
    </template>

    <!-- 错误态 / 404 -->
    <template v-else-if="!detail">
      <div class="back-row">
        <button type="button" class="back-link" @click="goBack">
          <AppIcon name="back" :size="16" /> 批改记录
        </button>
      </div>
      <div class="card card-pad state-card is-error" role="alert">
        <div class="state-icon">
          <AppIcon :name="loadErrorStatus === 404 ? 'search' : 'alert'" :size="30" />
        </div>
        <h1 class="state-title">{{ loadErrorStatus === 404 ? '作业不存在' : '作业加载失败' }}</h1>
        <p class="state-desc">
          {{ loadError || '暂时无法获取作业详情，请稍后重试。' }}
        </p>
        <div class="state-actions">
          <button type="button" class="btn btn-primary" @click="loadDetail">
            <AppIcon name="refresh" :size="16" /> 重新加载
          </button>
          <button type="button" class="btn btn-soft" @click="goBack">
            <AppIcon name="back" :size="16" /> 返回批改记录
          </button>
        </div>
      </div>
    </template>

    <!-- 主内容 -->
    <template v-else>
      <div class="back-row">
        <button type="button" class="back-link" @click="goBack">
          <AppIcon name="back" :size="16" /> 批改记录
        </button>
        <button
          type="button"
          class="link-btn refresh-link"
          :disabled="refreshing || gradingSaving || editSaving || errorSaving || errorDeleting || deleting"
          @click="manualRefresh"
        >
          <AppIcon name="refresh" :size="14" /> {{ refreshing ? '刷新中…' : '刷新' }}
        </button>
      </div>

      <!-- 作业概览 -->
      <section class="hero card" aria-labelledby="assignment-title">
        <div class="hero-head">
          <div class="hero-main">
            <p class="eyebrow">作业批改</p>
            <div class="hero-title-row">
              <h1 id="assignment-title" class="page-title">{{ detail.title }}</h1>
              <div class="hero-badges">
                <span class="badge badge-dot" :class="`badge-${gradingStatusTone(activeGradingStatus)}`">
                  {{ gradingStatusLabel(activeGradingStatus) }}
                </span>
                <span v-if="detail.grading.grade" class="badge" :class="`badge-${gradeTone(detail.grading.grade)}`">
                  {{ detail.grading.grade }}
                </span>
                <span v-if="detail.grading.score != null" class="badge badge-gray">得分 {{ formatScore(detail.grading.score) }}</span>
              </div>
            </div>
            <div class="hero-meta">
              <span class="meta-chip">
                <AppIcon name="students" :size="15" /> {{ detail.student.name }}
              </span>
              <span class="meta-chip">
                <AppIcon name="textbook" :size="15" /> {{ detail.student.class_name || '未填班级' }}
              </span>
              <span class="meta-chip">学号 {{ detail.student.student_no || '—' }}</span>
              <span class="meta-chip">
                <AppIcon name="clock" :size="15" /> 布置 {{ formatDate(detail.assigned_date) }}
              </span>
              <span class="meta-chip">
                <AppIcon name="clock" :size="15" /> 截止 {{ detail.due_date ? formatDate(detail.due_date) : '未设置' }}
              </span>
            </div>
            <p v-if="detail.note" class="hero-note">备注：{{ detail.note }}</p>
          </div>
          <div class="hero-actions">
            <button
              type="button"
              class="btn btn-soft"
              :disabled="editSaving || deleting || refreshing"
              @click="openEdit"
            >
              <AppIcon name="edit" :size="16" /> 编辑作业信息
            </button>
            <button
              type="button"
              class="btn btn-danger-soft"
              :disabled="deleting || editSaving || refreshing"
              @click="askDelete"
            >
              <AppIcon name="trash" :size="16" /> 删除作业
            </button>
          </div>
        </div>

        <div class="hero-stats">
          <div class="stat">
            <span class="stat-label">识别页数</span>
            <strong class="stat-value">{{ summary.pageCount }}<small> 页</small></strong>
            <span class="stat-sub">已校对 {{ summary.reviewedPages }} / {{ summary.pageCount }} 页</span>
          </div>
          <div class="stat">
            <span class="stat-label">错点总数</span>
            <strong class="stat-value">{{ summary.errorCount }}<small> 处</small></strong>
            <span class="stat-sub">系统 {{ summary.systemErrors }} 处 · 学生 {{ summary.studentErrors }} 处</span>
          </div>
          <div class="stat stat-student">
            <span class="stat-label">学生错点</span>
            <strong class="stat-value">{{ summary.studentErrors }}<small> 处</small></strong>
            <span class="stat-sub">仅统计“学生书写问题”</span>
          </div>
          <div class="stat stat-system">
            <span class="stat-label">系统识别问题</span>
            <strong class="stat-value">{{ summary.systemErrors }}<small> 处</small></strong>
            <span class="stat-sub">模型 / 转写问题，不计入学生错点</span>
          </div>
        </div>
        <p class="hero-foot">
          创建于 {{ detail.created_at ? formatDateTime(detail.created_at) : '—' }}
          <template v-if="detail.updated_at"> · 最近更新 {{ formatDateTime(detail.updated_at) }}</template>
        </p>
      </section>

      <div class="detail-grid">
        <!-- 识别页查看 -->
        <section ref="pagePanelEl" class="card page-panel" aria-labelledby="pages-title">
          <div class="section-head panel-head">
            <div>
              <h2 id="pages-title" class="section-title">
                识别页 <span class="count">{{ pages.length }}</span>
              </h2>
              <p class="section-sub">切换页面查看检测标注图、原图与转写行预览；逐字校对请进入识别详情。</p>
            </div>
            <button
              v-if="activePage"
              type="button"
              class="btn btn-soft btn-sm"
              @click="goRecognize(activePage.id)"
            >
              <AppIcon name="edit" :size="15" /> 逐字校对
            </button>
          </div>

          <div v-if="!pages.length" class="empty-wrap">
            <EmptyState
              icon="image"
              title="尚未添加识别页"
              description="点击右上角“编辑作业信息”，为作业选择已完成的识别记录页面。"
            >
              <button type="button" class="btn btn-primary btn-sm" @click="openEdit">
                <AppIcon name="edit" :size="15" /> 修改页面组成
              </button>
            </EmptyState>
          </div>

          <template v-else>
            <div class="page-tabs" role="tablist" aria-label="识别页列表" @keydown="onTabsKeydown">
              <button
                v-for="(page, index) in pages"
                :id="`page-tab-${page.id}`"
                :key="page.id"
                type="button"
                role="tab"
                class="page-tab"
                :class="{ 'is-active': activePage?.id === page.id }"
                :aria-selected="activePage?.id === page.id"
                :tabindex="activePage?.id === page.id ? 0 : -1"
                @click="selectPage(page.id)"
              >
                <span class="page-tab-no">第 {{ index + 1 }} 页</span>
                <span class="page-tab-title">{{ page.title || `识别记录 #${page.id}` }}</span>
                <span
                  v-if="page.student_mismatch"
                  class="page-tab-warn"
                  title="学生不一致"
                  aria-label="学生不一致"
                >!</span>
                <span
                  v-if="page.review_status === 'reviewed'"
                  class="page-tab-ok"
                  title="已人工校对"
                  aria-hidden="true"
                >✓</span>
              </button>
            </div>

            <div
              v-if="activePage"
              :id="`page-panel-${activePage.id}`"
              class="page-body"
              role="tabpanel"
              :aria-labelledby="`page-tab-${activePage.id}`"
            >
              <div class="page-info">
                <div class="page-info-main">
                  <h3 class="page-name">{{ activePage.title || `识别记录 #${activePage.id}` }}</h3>
                  <div class="page-badges">
                    <span
                      class="badge badge-dot"
                      :class="`badge-${reviewStatusTone(activePage.review_status || 'auto')}`"
                    >
                      {{ reviewStatusLabel(activePage.review_status || 'auto') }}
                    </span>
                    <span v-if="activePage.original_filename" class="badge badge-gray">
                      {{ activePage.original_filename }}
                    </span>
                    <span class="page-count-note">
                      共 {{ activePage.summary?.line_count ?? (activePage.lines?.length ?? 0) }} 行 · 可疑
                      {{ activePage.summary?.suspicious_lines ?? activeSuspiciousCount }} 行
                    </span>
                  </div>
                </div>
              </div>

              <div v-if="activePage.student_mismatch" class="notice notice-warn student-mismatch" role="status">
                <AppIcon name="alert" :size="18" />
                <div>
                  <strong>学生不一致提示</strong>
                  <p>
                    该页识别记录关联的学生为“{{ activePage.student?.name || '未知学生' }}”，与当前作业学生“{{
                      detail.student.name
                    }}”不一致，请核对页面组成。
                  </p>
                </div>
              </div>

              <div v-if="availableKinds.length" class="media-bar">
                <div class="media-tabs" role="group" aria-label="查看图片类型">
                  <button
                    v-for="kind in availableKinds"
                    :key="kind"
                    type="button"
                    class="media-tab"
                    :class="{ 'is-active': currentMedia === kind }"
                    :aria-pressed="currentMedia === kind"
                    @click="mediaKind = kind"
                  >
                    {{ MEDIA_LABELS[kind] }}
                  </button>
                </div>
                <button
                  v-if="activeImageUrl"
                  type="button"
                  class="icon-btn"
                  :aria-label="zoomed ? '适应窗口大小' : '放大查看'"
                  :title="zoomed ? '适应窗口大小' : '放大查看'"
                  :aria-pressed="zoomed"
                  @click="zoomed = !zoomed"
                >
                  <AppIcon :name="zoomed ? 'image' : 'search'" :size="17" />
                </button>
              </div>

              <div class="page-stage" :class="{ 'is-zoomed': zoomed }">
                <div v-if="activeImageUrl" class="stage-inner">
                  <AuthImage
                    :src="activeImageUrl"
                    :alt="`第 ${activePageIndex + 1} 页 · ${MEDIA_LABELS[currentMedia || 'original']}`"
                  />
                </div>
                <div v-else class="stage-empty">
                  <AppIcon name="image" :size="28" />
                  <span>该页暂无可查看的{{ MEDIA_LABELS[currentMedia || 'original'] }}</span>
                </div>
              </div>
              <p v-if="availableKinds.length" class="stage-hint">
                当前显示：{{ MEDIA_LABELS[currentMedia || 'original'] }}
                <template v-if="zoomed">（已放大，可在图内滚动查看）</template>
              </p>

              <div class="lines-block">
                <div class="lines-head">
                  <h4 class="lines-title">转写行预览</h4>
                  <span class="lines-sub">
                    {{ activeLines.length }} 行
                    <template v-if="activeSuspiciousCount"> · 可疑 {{ activeSuspiciousCount }} 行</template>
                  </span>
                </div>
                <div v-if="!activeLines.length" class="lines-empty">
                  该页暂无转写行预览，可前往“逐字校对”查看完整识别结果。
                </div>
                <ol v-else class="line-list">
                  <li
                    v-for="line in activeLines"
                    :key="line.line"
                    class="line-row"
                    :class="{ 'is-suspicious': line.suspicious, 'is-changed': line.changed }"
                  >
                    <span class="line-no">{{ line.line }}</span>
                    <div class="line-main">
                      <span class="line-text">{{ line.text || line.original || '（空行）' }}</span>
                      <span
                        v-if="line.changed && line.original && line.original !== line.text"
                        class="line-original"
                      >
                        原文：{{ line.original }}
                      </span>
                      <div
                        v-if="line.suspicious || line.changed || (line.suspicious_tokens && line.suspicious_tokens.length)"
                        class="line-tags"
                      >
                        <span v-if="line.suspicious" class="susp-chip">可疑行</span>
                        <span v-if="line.changed" class="susp-chip is-changed">已修改</span>
                        <span
                          v-for="(token, tIndex) in line.suspicious_tokens || []"
                          :key="`${line.line}-${tIndex}`"
                          class="token-chip"
                          :title="token.reasons?.join('；') || undefined"
                        >
                          {{ token.text
                          }}<template v-if="token.labels && token.labels.length"> · {{ token.labels.join('/') }}</template>
                        </span>
                      </div>
                    </div>
                  </li>
                </ol>
                <div class="lines-foot">
                  <button
                    type="button"
                    class="btn btn-ghost btn-sm"
                    :disabled="errorSaving || errorDeleting"
                    @click="openCreateError('system')"
                  >
                    <AppIcon name="plus" :size="15" /> 记录本页系统识别问题
                  </button>
                  <button
                    type="button"
                    class="btn btn-ghost btn-sm"
                    :disabled="errorSaving || errorDeleting"
                    @click="openCreateError('student')"
                  >
                    <AppIcon name="plus" :size="15" /> 记录本页学生书写问题
                  </button>
                </div>
              </div>
            </div>
          </template>
        </section>

        <!-- 批改 / 错点 / 导出 -->
        <div class="work-pane">
          <!-- 批改区 -->
          <section class="card card-pad grading-card" aria-labelledby="grading-title">
            <div class="section-head">
              <div>
                <h2 id="grading-title" class="section-title">批改结果</h2>
                <p class="section-sub">设置等级、分数、批改状态与评语；切换状态后请记得保存。</p>
              </div>
              <span v-if="gradingDirty" class="badge badge-gold">有未保存的修改</span>
            </div>

            <form class="form-stack" novalidate @submit.prevent="saveGrading">
              <div class="field-row">
                <label class="field">
                  <span>批改等级</span>
                  <select v-model="gradingForm.grade" :disabled="gradingSaving" @change="onGradeChange">
                    <option value="">暂不评级</option>
                    <option v-for="grade in gradeOptions" :key="grade" :value="grade">{{ grade }}</option>
                  </select>
                </label>
                <label class="field">
                  <span>分数（0–100）</span>
                  <input
                    v-model="gradingForm.score"
                    type="number"
                    inputmode="decimal"
                    min="0"
                    max="100"
                    step="0.5"
                    placeholder="留空表示不计分"
                    :disabled="gradingSaving"
                    @input="onScoreInput"
                  />
                </label>
              </div>

              <label class="field">
                <span>批改状态</span>
                <select v-model="gradingForm.grading_status" :disabled="gradingSaving" @change="onStatusChange">
                  <option v-for="item in statusOptions" :key="item.code" :value="item.code">
                    {{ item.label }}
                  </option>
                </select>
                <small>选择“已批改”前需先选等级；“未批改”会清空等级、分数与批改人。</small>
              </label>

              <label class="field">
                <span>评语</span>
                <textarea
                  v-model="gradingForm.comment"
                  rows="4"
                  maxlength="3000"
                  placeholder="写下本次作业的总体评价、鼓励或改进建议…"
                  :disabled="gradingSaving"
                ></textarea>
                <small>{{ gradingForm.comment.length }} / 3000</small>
              </label>

              <div v-if="gradingError" class="form-alert form-alert-error" role="alert">
                <AppIcon name="alert" :size="18" />
                <div>
                  <strong>保存失败</strong>
                  <p>{{ gradingError }}</p>
                </div>
              </div>

              <div class="grading-foot">
                <div class="grading-audit">
                  <span>批改人：{{ gradedByDisplay }}</span>
                  <span>
                    批改时间：{{ detail.grading.graded_at ? formatDateTime(detail.grading.graded_at) : '—' }}
                  </span>
                </div>
                <div class="grading-actions">
                  <button
                    v-if="gradingDirty"
                    type="button"
                    class="btn btn-ghost btn-sm"
                    :disabled="gradingSaving"
                    @click="resetGrading"
                  >
                    放弃修改
                  </button>
                  <button
                    type="submit"
                    class="btn btn-primary"
                    :disabled="gradingSaving || !gradingDirty"
                  >
                    <span v-if="gradingSaving" class="spinner spinner-sm spinner-light" aria-hidden="true"></span>
                    <AppIcon v-else name="save" :size="16" />
                    {{ gradingSaving ? '保存中…' : '保存批改结果' }}
                  </button>
                </div>
              </div>
            </form>
          </section>

          <!-- 错点记录 -->
          <section class="card card-pad errors-card" aria-labelledby="errors-title">
            <div class="section-head">
              <div>
                <h2 id="errors-title" class="section-title">
                  错点记录 <span class="count">{{ detail.errors.length }}</span>
                </h2>
                <p class="section-sub">按来源分为系统识别问题与学生书写问题，只有学生书写问题计入学生错点。</p>
              </div>
              <div class="head-actions">
                <button
                  type="button"
                  class="btn btn-ghost btn-sm"
                  :disabled="errorSaving || errorDeleting || errorModalOpen || errorDeleteOpen"
                  @click="openCreateError('system')"
                >
                  <AppIcon name="plus" :size="15" /> 系统识别问题
                </button>
                <button
                  type="button"
                  class="btn btn-primary btn-sm"
                  :disabled="errorSaving || errorDeleting || errorModalOpen || errorDeleteOpen"
                  @click="openCreateError('student')"
                >
                  <AppIcon name="plus" :size="15" /> 学生书写问题
                </button>
              </div>
            </div>

            <p v-if="metaError" class="meta-warn" role="status">
              <AppIcon name="alert" :size="15" />
              <span>错误类型配置加载失败，当前使用默认类型。</span>
              <button type="button" class="link-btn" @click="loadMeta">重试</button>
            </p>

            <div v-if="!detail.errors.length" class="errors-empty">
              <EmptyState
                icon="check"
                title="还没有错点记录"
                description="批改时发现模型识别问题或学生书写问题，可按来源添加到对应分组；系统识别问题不会计入学生错点。"
              >
                <button
                  type="button"
                  class="btn btn-primary btn-sm"
                  :disabled="errorSaving || errorDeleting"
                  @click="openCreateError('student')"
                >
                  <AppIcon name="plus" :size="15" /> 添加第一条错点
                </button>
              </EmptyState>
            </div>

            <div v-else class="error-groups">
              <div
                v-for="group in errorGroupViews"
                :key="group.key"
                class="error-group"
                :class="`error-group-${group.key}`"
              >
                <div class="error-group-head">
                  <div class="error-group-title">
                    <span class="group-dot" :class="`is-${group.key}`" aria-hidden="true"></span>
                    <h3>
                      {{ group.title }} <span class="count">{{ group.items.length }}</span>
                    </h3>
                  </div>
                  <span class="badge" :class="group.badgeClass">{{ group.badge }}</span>
                </div>
                <p class="error-group-desc">{{ group.desc }}</p>

                <div v-if="!group.items.length" class="group-empty">
                  暂无{{ group.title }}记录。
                </div>
                <ul v-else class="error-list">
                  <li v-for="err in group.items" :key="err.id" class="error-item" :class="`is-${group.key}`">
                    <div class="error-item-head">
                      <div class="error-item-tags">
                        <span class="badge" :class="group.key === 'system' ? 'badge-amber' : 'badge-gold'">
                          {{ errorTypeLabel(err) }}
                        </span>
                        <span v-if="err.recognition_id != null" class="error-loc">
                          {{ pageLabelForError(err) }}
                          <template v-if="err.line_no != null"> · 第 {{ err.line_no }} 行</template>
                        </span>
                        <span v-else class="error-loc is-muted">未关联页面</span>
                      </div>
                      <div class="error-item-actions">
                        <button
                          v-if="err.recognition_id != null && pages.some((page) => page.id === err.recognition_id)"
                          type="button"
                          class="link-btn"
                          @click="focusPageForError(err)"
                        >
                          查看所在页
                        </button>
                        <button
                          type="button"
                          class="icon-btn"
                          :aria-label="`编辑错点：${errorTypeLabel(err)}`"
                          title="编辑错点"
                          :disabled="errorSaving || errorDeleting"
                          @click="openEditError(err)"
                        >
                          <AppIcon name="edit" :size="16" />
                        </button>
                        <button
                          type="button"
                          class="icon-btn icon-btn-danger"
                          :aria-label="`删除错点：${errorTypeLabel(err)}`"
                          title="删除错点"
                          :disabled="errorSaving || errorDeleting"
                          @click="askDeleteError(err)"
                        >
                          <AppIcon name="trash" :size="16" />
                        </button>
                      </div>
                    </div>

                    <p v-if="errorLinePreview(err)" class="error-line-preview">
                      原行：{{ errorLinePreview(err) }}
                    </p>

                    <dl v-if="err.expected || err.actual || err.note" class="error-fields">
                      <div v-if="err.expected" class="error-field">
                        <dt>{{ group.key === 'system' ? '应为' : '正确内容' }}</dt>
                        <dd>{{ err.expected }}</dd>
                      </div>
                      <div v-if="err.actual" class="error-field">
                        <dt>{{ group.key === 'system' ? '实际识别为' : '实际内容' }}</dt>
                        <dd>{{ err.actual }}</dd>
                      </div>
                      <div v-if="err.note" class="error-field is-note">
                        <dt>说明</dt>
                        <dd>{{ err.note }}</dd>
                      </div>
                    </dl>

                    <p class="error-item-foot">
                      记录于 {{ err.created_at ? formatDateTime(err.created_at) : '—' }}
                      <template v-if="err.updated_at && err.updated_at !== err.created_at">
                        · 更新于 {{ formatDateTime(err.updated_at) }}
                      </template>
                    </p>
                  </li>
                </ul>
              </div>
            </div>
          </section>

          <!-- 导出区 -->
          <section class="card card-pad export-card" aria-labelledby="export-title">
            <div class="section-head">
              <div>
                <h2 id="export-title" class="section-title">导出批改结果</h2>
                <p class="section-sub">勾选需要的文件格式，生成后可逐个下载；导出不会改动当前作业数据。</p>
              </div>
            </div>

            <div class="export-formats" role="group" aria-label="选择导出格式">
              <label
                v-for="fmt in EXPORT_FORMATS"
                :key="fmt.value"
                class="format-option"
                :class="{ 'is-checked': exportFormats.includes(fmt.value), 'is-disabled': exporting }"
              >
                <input
                  class="format-input"
                  type="checkbox"
                  :checked="exportFormats.includes(fmt.value)"
                  :disabled="exporting"
                  @change="toggleExportFormat(fmt.value)"
                />
                <span class="format-text">
                  <strong>{{ fmt.label }}</strong>
                  <small>{{ fmt.desc }}</small>
                </span>
              </label>
            </div>

            <div class="export-actions">
              <button
                type="button"
                class="btn btn-primary"
                :disabled="exporting || !exportFormats.length"
                @click="runExport"
              >
                <span v-if="exporting" class="spinner spinner-sm spinner-light" aria-hidden="true"></span>
                <AppIcon v-else name="download" :size="16" />
                {{ exporting ? '正在生成导出文件…' : '导出所选格式' }}
              </button>
              <span class="export-note">已选 {{ exportFormats.length }} / {{ EXPORT_FORMATS.length }} 种格式</span>
            </div>

            <div v-if="exportError" class="form-alert form-alert-error export-alert" role="alert">
              <AppIcon name="alert" :size="18" />
              <div>
                <strong>导出失败</strong>
                <p>{{ exportError }}</p>
              </div>
            </div>

            <div v-if="exportResult" class="export-result" aria-live="polite">
              <div class="export-result-head">
                <h3 class="export-result-title">已生成的文件</h3>
                <span v-if="exportResult.created_at" class="export-result-time">
                  生成于 {{ formatDateTime(exportResult.created_at) }}
                </span>
              </div>
              <ul v-if="exportResult.files.length" class="export-files">
                <li
                  v-for="file in exportResult.files"
                  :key="`${exportResult.id}-${file.format}`"
                  class="export-file"
                >
                  <div class="export-file-main">
                    <span class="file-type">{{ exportFormatLabel(file.format) }}</span>
                    <div class="file-info">
                      <span class="file-name">{{ file.filename }}</span>
                      <span class="file-size">
                        {{ typeof file.size === 'number' ? formatBytes(file.size) : '大小未知' }}
                      </span>
                    </div>
                  </div>
                  <button
                    type="button"
                    class="btn btn-soft btn-sm"
                    :disabled="isDownloading(exportResult.id, file.format)"
                    :aria-label="`下载 ${file.filename}`"
                    @click="downloadFile(exportResult.id, file)"
                  >
                    <span
                      v-if="isDownloading(exportResult.id, file.format)"
                      class="spinner spinner-sm"
                      aria-hidden="true"
                    ></span>
                    <AppIcon v-else name="download" :size="15" />
                    {{ isDownloading(exportResult.id, file.format) ? '下载中…' : '下载' }}
                  </button>
                </li>
              </ul>
              <p v-else class="group-empty">导出记录中没有可下载的文件，请重新导出。</p>
              <p v-if="downloadError" class="download-error" role="alert">{{ downloadError }}</p>
            </div>
          </section>
        </div>
      </div>

      <!-- 编辑作业信息弹窗 -->
      <Modal
        :open="editOpen"
        title="编辑作业信息"
        eyebrow="作业资料与页面组成"
        width="680px"
        :close-on-backdrop="!editSaving"
        @close="closeEdit"
      >
        <form id="edit-assignment-form" class="form-stack" novalidate @submit.prevent="submitEdit">
          <label class="field">
            <span>作业标题 <em>*</em></span>
            <input
              v-model="editForm.title"
              type="text"
              maxlength="120"
              placeholder="例如：第三单元 盲文点位练习"
              autocomplete="off"
              :disabled="editSaving"
            />
            <small>{{ editForm.title.length }} / 120</small>
          </label>

          <div class="field-row">
            <label class="field">
              <span>学生 <em>*</em></span>
              <select
                v-model="editForm.student_id"
                :disabled="editSaving || studentsLoading || Boolean(studentsError)"
              >
                <option :value="null" disabled>请选择学生</option>
                <option v-for="stu in studentOptions" :key="stu.id" :value="stu.id">
                  {{ stu.name }}<template v-if="stu.class_name"> · {{ stu.class_name }}</template
                  ><template v-if="stu.student_no">（{{ stu.student_no }}）</template>
                </option>
              </select>
              <small v-if="studentsLoading">正在加载学生列表…</small>
              <div v-if="studentsError" class="catalog-error" role="alert">
                <span>
                  学生列表加载失败：{{ studentsError }}。已选学生仍会保留，可重试加载后再更换。
                </span>
                <button
                  type="button"
                  class="link-btn retry-link"
                  :disabled="studentsLoading"
                  @click="retryStudents"
                >
                  {{ studentsLoading ? '正在重试…' : '重试加载学生' }}
                </button>
              </div>
              <small v-else-if="studentsTruncated" class="catalog-warn">
                仅显示前 {{ students.length }} 名学生（共 {{ studentsTotal }} 人），更多学生请到“学生管理”查看。
              </small>
            </label>
            <label class="field">
              <span>布置日期 <em>*</em></span>
              <input v-model="editForm.assigned_date" type="date" :disabled="editSaving" />
            </label>
          </div>

          <div class="field-row">
            <label class="field">
              <span>截止日期</span>
              <input
                v-model="editForm.due_date"
                type="date"
                :disabled="editSaving"
                :min="editForm.assigned_date || undefined"
              />
              <small>留空表示不设置截止日期；不能早于布置日期。</small>
            </label>
            <label class="field">
              <span>作业备注</span>
              <input
                v-model="editForm.note"
                type="text"
                maxlength="2000"
                placeholder="选填，例如练习范围或提交要求"
                :disabled="editSaving"
              />
              <small>{{ editForm.note.length }} / 2000</small>
            </label>
          </div>

          <div class="page-picker-block">
            <div class="picker-head">
              <div>
                <span class="field-label">页面组成 <em>*</em></span>
                <p class="picker-desc">
                  已选识别页按顺序作为作业页面，可移除、上移或下移；更换学生后，页面须属于新学生或未关联学生。
                </p>
              </div>
              <span class="badge badge-gray">已选 {{ editRecognitionIds.length }} / 100</span>
            </div>
            <div class="catalog-toolbar">
              <form class="catalog-search" role="search" @submit.prevent="submitRecognitionSearch">
                <label class="sr-only" for="assignment-recognition-search">搜索可添加的识别记录</label>
                <input
                  id="assignment-recognition-search"
                  v-model="recognitionQuery"
                  type="search"
                  placeholder="搜索标题、学生或编号…"
                  aria-label="搜索可添加的识别记录"
                  autocomplete="off"
                  :disabled="editSaving"
                  @input="onRecognitionInput"
                />
                <button type="submit" class="btn btn-soft btn-sm" :disabled="editSaving">搜索</button>
                <button
                  v-if="recognitionQuery || recognitionLoadedQuery"
                  type="button"
                  class="btn btn-ghost btn-sm"
                  :disabled="editSaving"
                  @click="clearRecognitionSearch"
                >
                  清除
                </button>
              </form>
              <p class="catalog-meta" aria-live="polite">
                <template v-if="recognitionsLoading">正在加载识别记录…</template>
                <template v-else-if="recognitionTotal > 0">
                  共 {{ recognitionTotal }} 份已完成识别<template v-if="recognitionLoadedQuery"
                    >（关键词“{{ recognitionLoadedQuery }}”）</template
                  >，当前显示第 {{ recognitionRangeStart }}–{{ recognitionRangeEnd }} 条
                </template>
                <template v-else-if="recognitionLoadedQuery"
                  >共 0 份匹配“{{ recognitionLoadedQuery }}”的已完成识别</template
                >
                <template v-else>共 0 份已完成识别</template>
              </p>
            </div>

            <div v-if="recognitionsError" class="form-alert form-alert-error catalog-alert" role="alert">
              <AppIcon name="alert" :size="18" />
              <div>
                <strong>识别记录列表加载失败</strong>
                <p>{{ recognitionsError }}</p>
                <button
                  type="button"
                  class="link-btn retry-link"
                  :disabled="recognitionsLoading"
                  @click="retryRecognitionCatalog"
                >
                  {{ recognitionsLoading ? '正在重试…' : '重试加载识别记录' }}
                </button>
              </div>
            </div>

            <div class="catalog-picker" :class="{ 'is-empty-override': catalogEmptyOverride }">
              <PagePicker
                v-model="editRecognitionIds"
                :catalog="recognitionCatalog"
                :known="pickerKnown"
                :loading="recognitionsLoading"
                :disabled="editSaving"
              />
            </div>
            <p v-if="searchEmpty" class="catalog-empty" role="status">
              没有找到匹配“{{ recognitionLoadedQuery }}”的识别记录，请更换关键词或清除搜索。
            </p>

            <nav
              v-if="recognitionTotal > RECOGNITION_PAGE_SIZE || recognitionOffset > 0"
              class="catalog-pager"
              aria-label="识别记录分页"
            >
              <span class="pager-info">第 {{ recognitionPage }} / {{ recognitionPageCount }} 页</span>
              <div class="pager-actions">
                <button
                  type="button"
                  class="btn btn-soft btn-sm"
                  :disabled="recognitionsLoading || !hasPrevRecognitionPage"
                  @click="goRecognitionPage(-1)"
                >
                  上一页
                </button>
                <button
                  type="button"
                  class="btn btn-soft btn-sm"
                  :disabled="recognitionsLoading || !hasNextRecognitionPage"
                  @click="goRecognitionPage(1)"
                >
                  下一页
                </button>
              </div>
            </nav>
          </div>

          <div v-if="editError" class="form-alert form-alert-error" role="alert">
            <AppIcon name="alert" :size="18" />
            <div>
              <strong>保存失败</strong>
              <p>{{ editError }}</p>
            </div>
          </div>
        </form>
        <template #footer>
          <button type="button" class="btn btn-ghost" :disabled="editSaving" @click="closeEdit">取消</button>
          <button
            type="submit"
            form="edit-assignment-form"
            class="btn btn-primary"
            :disabled="editSaving || studentsLoading || recognitionsLoading"
          >
            <span v-if="editSaving" class="spinner spinner-sm spinner-light" aria-hidden="true"></span>
            <AppIcon v-else name="save" :size="16" />
            {{ editSaving ? '保存中…' : '保存作业信息' }}
          </button>
        </template>
      </Modal>

      <!-- 新增 / 编辑错点弹窗 -->
      <Modal
        :open="errorModalOpen"
        :title="errorEditing ? '编辑错点记录' : '新增错点记录'"
        :eyebrow="errorForm.category === 'system' ? '系统识别问题' : '学生书写问题'"
        width="620px"
        :close-on-backdrop="!errorSaving"
        @close="closeErrorModal"
      >
        <form id="error-form" class="form-stack" novalidate @submit.prevent="submitErrorForm">
          <div v-if="errorForm.category === 'system'" class="notice notice-warn">
            <AppIcon name="info" :size="18" />
            <div>
              系统识别问题用于标记模型误识、漏检或转写/译写等系统侧问题，<strong>不计入学生错点</strong>。
            </div>
          </div>
          <div v-else class="notice">
            <AppIcon name="info" :size="18" />
            <div>学生书写问题会计入作业的学生错点统计；系统侧问题请选择“系统识别问题”。</div>
          </div>

          <div class="field-row">
            <label class="field">
              <span>问题归属 <em>*</em></span>
              <select v-model="errorForm.category" :disabled="errorSaving" @change="onErrorCategoryChange">
                <option value="student">{{ ERROR_SOURCE_LABELS.student }}</option>
                <option value="system">{{ ERROR_SOURCE_LABELS.system }}</option>
              </select>
            </label>
            <label class="field">
              <span>错误类型 <em>*</em></span>
              <select v-model="errorForm.error_type" :disabled="errorSaving">
                <option v-for="item in errorTypeOptions" :key="item.code" :value="item.code">
                  {{ item.label }}
                </option>
              </select>
            </label>
          </div>

          <div class="field-row">
            <label class="field">
              <span>所属页面</span>
              <select v-model="errorForm.recognition_id" :disabled="errorSaving" @change="onErrorPageChange">
                <option :value="null">不指定页面</option>
                <option v-for="(page, index) in pages" :key="page.id" :value="page.id">
                  第 {{ index + 1 }} 页 · {{ page.title || `识别记录 #${page.id}` }}
                </option>
              </select>
            </label>
            <label class="field">
              <span>行号</span>
              <select
                v-if="errorLineChoices.length"
                v-model="errorForm.line_no"
                :disabled="errorSaving || !errorForm.recognition_id"
              >
                <option value="">不指定行</option>
                <option v-for="choice in errorLineChoices" :key="choice.line" :value="String(choice.line)">
                  第 {{ choice.line }} 行 · {{ choice.text }}
                </option>
              </select>
              <input
                v-else
                v-model="errorForm.line_no"
                type="text"
                inputmode="numeric"
                pattern="[0-9]*"
                placeholder="例如 3（可留空）"
                :disabled="errorSaving"
              />
              <small v-if="!errorForm.recognition_id">先选择所属页面，才能指定行号。</small>
            </label>
          </div>

          <div class="field-row">
            <label class="field">
              <span>{{ errorForm.category === 'system' ? '应为（正确转写 / 内容）' : '正确内容' }}</span>
              <input
                v-model="errorForm.expected"
                type="text"
                maxlength="500"
                :placeholder="
                  errorForm.category === 'system'
                    ? '填写正确的盲文点位、字词或句子…'
                    : '填写学生应写出的正确内容…'
                "
                :disabled="errorSaving"
              />
            </label>
            <label class="field">
              <span>{{ errorForm.category === 'system' ? '实际识别为' : '实际内容' }}</span>
              <input
                v-model="errorForm.actual"
                type="text"
                maxlength="500"
                :placeholder="
                  errorForm.category === 'system'
                    ? '填写模型实际输出的转写结果…'
                    : '填写学生实际书写的内容…'
                "
                :disabled="errorSaving"
              />
            </label>
          </div>

          <label class="field">
            <span>说明</span>
            <textarea
              v-model="errorForm.note"
              rows="3"
              maxlength="1000"
              placeholder="补充说明错点位置、原因或批改建议…"
              :disabled="errorSaving"
            ></textarea>
            <small>{{ errorForm.note.length }} / 1000</small>
          </label>

          <p class="required-hint"><em>*</em> 为必填项；正确内容、实际内容、说明至少填写一项。</p>

          <div v-if="errorFormError" class="form-alert form-alert-error" role="alert">
            <AppIcon name="alert" :size="18" />
            <div>
              <strong>无法保存错点</strong>
              <p>{{ errorFormError }}</p>
            </div>
          </div>
        </form>
        <template #footer>
          <button type="button" class="btn btn-ghost" :disabled="errorSaving" @click="closeErrorModal">取消</button>
          <button type="submit" form="error-form" class="btn btn-primary" :disabled="errorSaving">
            <span v-if="errorSaving" class="spinner spinner-sm spinner-light" aria-hidden="true"></span>
            <AppIcon v-else name="check" :size="16" />
            {{ errorSaving ? '保存中…' : errorEditing ? '保存修改' : '保存错点' }}
          </button>
        </template>
      </Modal>

      <!-- 删除作业确认 -->
      <ConfirmModal
        :open="deleteOpen"
        title="删除作业"
        :message="`确定删除作业「${detail.title}」吗？作业的批改结果与错点记录将一并删除，识别记录本身会保留，此操作无法撤销。`"
        confirm-text="删除作业"
        :busy="deleting"
        @close="closeDelete"
        @confirm="confirmDelete"
      />

      <!-- 删除错点确认 -->
      <ConfirmModal
        :open="errorDeleteOpen"
        title="删除错点记录"
        :message="
          errorDeleteTarget
            ? `确定删除错点「${errorTypeLabel(errorDeleteTarget)}」吗？删除后统计数字会同步更新，此操作无法撤销。`
            : ''
        "
        confirm-text="删除错点"
        :busy="errorDeleting"
        @close="closeDeleteError"
        @confirm="confirmDeleteError"
      />

      <!-- 未保存批改离开确认 -->
      <ConfirmModal
        :open="leaveConfirmOpen"
        title="未保存的批改"
        message="批改区有未保存的修改，离开后这些修改将丢失。确定离开吗？"
        confirm-text="放弃修改并离开"
        tone="primary"
        @close="resolveLeave(false)"
        @confirm="resolveLeave(true)"
      />
    </template>
  </div>
</template>

<style scoped>
.assignment-detail {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding-bottom: 24px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

/* 返回行 -------------------------------------------------------------- */
.back-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: -6px;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px 6px 6px;
  margin-left: -6px;
  border: none;
  border-radius: 10px;
  background: transparent;
  color: var(--ink-2);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.18s ease, color 0.18s ease;
}

.back-link:hover {
  background: rgba(23, 38, 31, 0.06);
  color: var(--green);
}

.back-link:focus-visible,
.refresh-link:focus-visible,
.page-tab:focus-visible,
.media-tab:focus-visible,
.format-input:focus-visible {
  outline: 2px solid var(--gold);
  outline-offset: 2px;
}

.refresh-link {
  padding: 6px 10px;
  border-radius: 10px;
  cursor: pointer;
}

.refresh-link:hover:not(:disabled) {
  background: rgba(23, 38, 31, 0.06);
}

.refresh-link:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* 顶部概览 ------------------------------------------------------------ */
.hero {
  position: relative;
  overflow: hidden;
  padding: 24px 26px 20px;
  background:
    radial-gradient(circle at 94% 0%, rgba(177, 122, 44, 0.13), transparent 38%),
    radial-gradient(circle at 0% 100%, rgba(27, 77, 61, 0.08), transparent 42%),
    var(--surface);
}

.hero::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 4px;
  background: linear-gradient(180deg, var(--green), var(--gold));
  opacity: 0.85;
}

.hero-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}

.hero-main {
  min-width: 0;
  flex: 1 1 420px;
}

.hero-title-row {
  display: flex;
  align-items: center;
  gap: 10px 12px;
  flex-wrap: wrap;
}

.hero-title-row .page-title {
  overflow-wrap: anywhere;
}

.hero-badges {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.hero-meta {
  display: flex;
  align-items: center;
  gap: 8px 10px;
  flex-wrap: wrap;
  margin-top: 14px;
}

.meta-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.5;
}

.meta-chip .app-icon {
  color: var(--green);
  flex-shrink: 0;
}

.hero-note {
  margin-top: 12px;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.75;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.hero-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.hero-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-top: 20px;
  padding-top: 18px;
  border-top: 1px dashed var(--line-strong);
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.stat-label {
  font-size: 12px;
  color: var(--muted);
  font-weight: 600;
  letter-spacing: 0.02em;
}

.stat-value {
  font-family: var(--font-serif);
  font-size: 26px;
  line-height: 1.2;
  color: var(--ink);
  font-weight: 700;
}

.stat-value small {
  font-family: var(--font-sans);
  font-size: 12px;
  font-weight: 500;
  color: var(--muted);
  margin-left: 2px;
}

.stat-sub {
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.55;
}

.stat-student {
  background: linear-gradient(160deg, var(--gold-soft), var(--surface-soft) 72%);
  border-color: rgba(177, 122, 44, 0.22);
}

.stat-student .stat-value {
  color: var(--gold-deep);
}

.stat-system {
  background: linear-gradient(160deg, var(--green-soft), var(--surface-soft) 72%);
  border-color: rgba(27, 77, 61, 0.16);
}

.stat-system .stat-value {
  color: var(--green);
}

.hero-foot {
  margin: 12px 0 0;
  color: var(--faint);
  font-size: 12px;
  line-height: 1.6;
}

/* 主体两列 ------------------------------------------------------------ */
.detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.06fr) minmax(0, 0.94fr);
  gap: 18px;
  align-items: start;
}

.work-pane {
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-width: 0;
}

/* 识别页面板 ---------------------------------------------------------- */
.page-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 22px;
  min-width: 0;
}

.panel-head {
  align-items: flex-start;
  flex-wrap: wrap;
  margin-bottom: 0;
}

.empty-wrap {
  padding: 14px 0 8px;
}

.page-tabs {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding: 2px 2px 8px;
  scrollbar-width: thin;
}

.page-tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: 0 0 auto;
  max-width: 240px;
  padding: 8px 12px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  color: var(--ink-2);
  font-size: 12.5px;
  cursor: pointer;
  transition: border-color 0.18s ease, background 0.18s ease, color 0.18s ease, box-shadow 0.18s ease;
}

.page-tab:hover {
  border-color: var(--line-strong);
  background: var(--surface-warm);
}

.page-tab.is-active {
  background: var(--green);
  border-color: var(--green);
  color: #f7f3e8;
  box-shadow: 0 6px 16px rgba(27, 77, 61, 0.2);
}

.page-tab-no {
  font-weight: 700;
  white-space: nowrap;
}

.page-tab-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0.9;
}

.page-tab-warn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--gold);
  color: #fff8e8;
  font-size: 11px;
  font-weight: 700;
}

.page-tab-ok {
  flex-shrink: 0;
  color: var(--green);
  font-size: 12px;
}

.page-tab.is-active .page-tab-ok {
  color: #b9e0c8;
}

.page-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.page-info-main {
  min-width: 0;
}

.page-name {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 17px;
  font-weight: 700;
  color: var(--ink);
  overflow-wrap: anywhere;
}

.page-badges {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  margin-top: 6px;
}

.page-count-note {
  color: var(--muted);
  font-size: 12px;
}

.student-mismatch {
  margin: 0;
}

.student-mismatch p {
  margin: 2px 0 0;
  overflow-wrap: anywhere;
}

.media-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.media-tabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  border-radius: 12px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  flex-wrap: wrap;
}

.media-tab {
  padding: 6px 12px;
  border: none;
  border-radius: 9px;
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.18s ease, color 0.18s ease;
}

.media-tab:hover {
  color: var(--ink);
}

.media-tab.is-active {
  background: var(--surface);
  color: var(--green);
  box-shadow: 0 2px 8px rgba(23, 38, 31, 0.1);
}

.page-stage {
  position: relative;
  height: 430px;
  border-radius: 16px;
  border: 1px solid var(--line);
  overflow: hidden;
  background: #eee8db;
}

.page-stage.is-zoomed {
  height: 460px;
  overflow: auto;
}

.stage-inner {
  width: 100%;
  height: 100%;
}

.page-stage.is-zoomed .stage-inner {
  width: 200%;
  height: 760px;
}

.stage-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 100%;
  padding: 20px;
  color: var(--muted);
  font-size: 13px;
  text-align: center;
}

.stage-hint {
  margin: -4px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}

/* 转写行预览 ---------------------------------------------------------- */
.lines-block {
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--surface-soft);
  overflow: hidden;
}

.lines-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 11px 14px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-warm);
}

.lines-title {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.02em;
}

.lines-sub {
  color: var(--muted);
  font-size: 12px;
}

.lines-empty {
  padding: 18px 14px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
  text-align: center;
}

.line-list {
  list-style: none;
  margin: 0;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 330px;
  overflow-y: auto;
}

.line-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 8px 9px;
  border-radius: 10px;
  border: 1px solid transparent;
}

.line-row.is-suspicious {
  background: var(--gold-soft);
  border-color: rgba(177, 122, 44, 0.16);
}

.line-no {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 22px;
  padding: 0 4px;
  border-radius: 7px;
  background: rgba(23, 38, 31, 0.06);
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.line-main {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.line-text {
  color: var(--ink);
  font-size: 13.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.line-original {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.line-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.susp-chip {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 999px;
  background: rgba(177, 122, 44, 0.14);
  color: var(--gold-deep);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.7;
}

.susp-chip.is-changed {
  background: var(--green-soft);
  color: var(--green);
}

.token-chip {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 8px;
  background: var(--surface);
  border: 1px solid var(--line);
  color: var(--ink-2);
  font-size: 11px;
  line-height: 1.7;
}

.lines-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 12px;
  border-top: 1px solid var(--line);
  background: var(--surface);
}

/* 批改区 -------------------------------------------------------------- */
.grading-card .section-head,
.errors-card .section-head,
.export-card .section-head {
  align-items: flex-start;
  flex-wrap: wrap;
}

.grading-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 2px;
}

.grading-audit {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.grading-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

/* 错点记录 ------------------------------------------------------------ */
.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.errors-empty {
  padding: 6px 0 2px;
}

.meta-warn {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin: 0 0 12px;
  padding: 8px 11px;
  border-radius: 10px;
  background: var(--gold-soft);
  color: #77521a;
  font-size: 12px;
  line-height: 1.6;
}

.meta-warn .app-icon {
  flex-shrink: 0;
}

.error-groups {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.error-group {
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: 14px;
  background: var(--surface-soft);
}

.error-group-system {
  background: linear-gradient(180deg, rgba(229, 239, 232, 0.55), var(--surface-soft) 120px);
  border-color: rgba(27, 77, 61, 0.14);
}

.error-group-student {
  background: linear-gradient(180deg, rgba(247, 236, 215, 0.6), var(--surface-soft) 120px);
  border-color: rgba(177, 122, 44, 0.18);
}

.error-group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.error-group-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.error-group-title h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-family: var(--font-serif);
  font-size: 15.5px;
  font-weight: 700;
  color: var(--ink);
}

.error-group-title .count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  height: 20px;
  padding: 0 7px;
  border-radius: 999px;
  background: rgba(23, 38, 31, 0.07);
  color: var(--ink-2);
  font-family: var(--font-sans);
  font-size: 11px;
  font-weight: 600;
}

.group-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}

.group-dot.is-system {
  background: var(--green);
  box-shadow: 0 0 0 3px rgba(27, 77, 61, 0.12);
}

.group-dot.is-student {
  background: var(--gold);
  box-shadow: 0 0 0 3px rgba(177, 122, 44, 0.15);
}

.error-group-desc {
  margin: 8px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.group-empty {
  margin-top: 10px;
  padding: 12px;
  border-radius: 11px;
  border: 1px dashed var(--line-strong);
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.6;
  text-align: center;
  background: rgba(255, 253, 248, 0.55);
}

.error-list {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.error-item {
  border: 1px solid var(--line);
  border-radius: 13px;
  background: var(--surface);
  padding: 11px 12px;
}

.error-item.is-system {
  border-left: 3px solid rgba(27, 77, 61, 0.55);
}

.error-item.is-student {
  border-left: 3px solid rgba(177, 122, 44, 0.7);
}

.error-item-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.error-item-tags {
  display: flex;
  align-items: center;
  gap: 6px 8px;
  flex-wrap: wrap;
  min-width: 0;
}

.error-loc {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.error-loc.is-muted {
  color: var(--faint);
}

.error-item-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}

.error-item-actions .icon-btn {
  width: 30px;
  height: 30px;
  border-radius: 9px;
}

.error-item-actions .link-btn {
  margin-right: 4px;
  font-size: 12px;
  white-space: nowrap;
}

.error-line-preview {
  margin: 8px 0 0;
  padding: 6px 9px;
  border-radius: 8px;
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.error-fields {
  margin: 9px 0 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.error-field {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12.5px;
  line-height: 1.7;
}

.error-field dt {
  flex: 0 0 auto;
  min-width: 54px;
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  text-align: center;
  white-space: nowrap;
}

.error-field dd {
  margin: 0;
  min-width: 0;
  flex: 1;
  color: var(--ink-2);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.error-item-foot {
  margin: 8px 0 0;
  color: var(--faint);
  font-size: 11px;
  line-height: 1.6;
}

/* 导出区 -------------------------------------------------------------- */
.export-formats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.format-option {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 9px;
  min-width: 0;
  padding: 11px 12px;
  border: 1px solid var(--line);
  border-radius: 13px;
  background: var(--surface-soft);
  cursor: pointer;
  transition: border-color 0.18s ease, background 0.18s ease, box-shadow 0.18s ease;
}

.format-option:hover {
  border-color: var(--line-strong);
}

.format-option.is-checked {
  background: var(--green-soft);
  border-color: rgba(27, 77, 61, 0.35);
  box-shadow: inset 0 0 0 1px rgba(27, 77, 61, 0.07);
}

.format-option.is-disabled {
  cursor: not-allowed;
  opacity: 0.7;
}

.format-input {
  flex: 0 0 auto;
  width: 16px;
  height: 16px;
  margin: 2px 0 0;
  accent-color: var(--green);
  cursor: pointer;
}

.format-input:disabled {
  cursor: not-allowed;
}

.format-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.format-text strong {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.format-text small {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.export-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 14px;
}

.export-note {
  color: var(--muted);
  font-size: 12px;
}

.export-alert {
  margin-top: 12px;
}

.export-result {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px dashed var(--line-strong);
}

.export-result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 9px;
}

.export-result-title {
  margin: 0;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--ink);
}

.export-result-time {
  color: var(--muted);
  font-size: 12px;
}

.export-files {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.export-file {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-soft);
}

.export-file-main {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex: 1 1 220px;
}

.file-type {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 56px;
  padding: 4px 8px;
  border-radius: 8px;
  background: var(--green-soft);
  color: var(--green);
  font-size: 11.5px;
  font-weight: 700;
  white-space: nowrap;
}

.file-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.file-name {
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.file-size {
  color: var(--muted);
  font-size: 11.5px;
}

.download-error {
  margin: 10px 0 0;
  color: var(--danger);
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

/* 骨架与状态态 -------------------------------------------------------- */
.skeleton-hero {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.skel-line {
  height: 14px;
  border-radius: 8px;
}

.skel-w-30 {
  width: 30%;
}

.skel-w-60 {
  width: 60%;
}

.skel-title {
  width: 55%;
  height: 30px;
  border-radius: 10px;
}

.skel-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-top: 14px;
}

.skel-stat {
  height: 84px;
  border-radius: 14px;
}

.skel-card {
  height: 460px;
  border-radius: var(--radius-lg);
}

.skel-card-sm {
  height: 210px;
  border-radius: var(--radius-lg);
}

.skel-col {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.state-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 52px 24px;
  text-align: center;
}

.state-card.is-error {
  border-color: rgba(176, 69, 56, 0.22);
  background: linear-gradient(180deg, rgba(250, 232, 227, 0.45), var(--surface) 60%);
}

.state-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 62px;
  height: 62px;
  margin-bottom: 8px;
  border-radius: 50%;
  background: var(--danger-soft);
  color: var(--danger);
}

.state-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 23px;
  font-weight: 700;
  color: var(--ink);
}

.state-desc {
  margin: 0;
  max-width: 560px;
  color: var(--muted);
  font-size: 13.5px;
  line-height: 1.8;
  overflow-wrap: anywhere;
}

.state-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 16px;
}

/* 弹窗内辅助 ---------------------------------------------------------- */
.page-picker-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.picker-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.picker-head em,
.required-hint em {
  color: var(--danger);
  font-style: normal;
  margin-left: 2px;
}

.picker-desc {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
}

.required-hint {
  margin: -4px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
}

.retry-link {
  margin-top: 4px;
}

.catalog-toolbar {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.catalog-search {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.catalog-search input {
  flex: 1 1 220px;
  min-width: 0;
  height: 36px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid var(--line-strong);
  background: #fffdf8;
  color: var(--ink);
  font-size: 12.5px;
}

.catalog-search input:focus {
  outline: none;
  border-color: var(--green);
  background: #fff;
  box-shadow: 0 0 0 3px rgba(27, 77, 61, 0.12);
}

.catalog-search input:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.catalog-meta {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.catalog-alert {
  margin: 0;
}

.catalog-error {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  margin-top: 4px;
  padding: 8px 10px;
  border-radius: 9px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 11.5px;
  line-height: 1.65;
}

.catalog-warn {
  display: inline-flex;
  align-items: flex-start;
  gap: 4px;
  margin-top: 2px;
  color: #8a5a12;
  font-size: 11.5px;
  line-height: 1.65;
}

.catalog-empty {
  margin: 0;
  padding: 14px 10px;
  border-radius: 10px;
  border: 1px dashed var(--line-strong);
  background: rgba(255, 253, 248, 0.65);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  text-align: center;
}

.catalog-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.pager-info {
  color: var(--muted);
  font-size: 11.5px;
}

.pager-actions {
  display: inline-flex;
  gap: 6px;
}

/* 分页与关键词搜索由外层统一提供，隐藏 PagePicker 内部的本地搜索与总数，避免与分页结果不一致 */
.catalog-picker :deep(.picker-search) {
  display: none;
}

.catalog-picker :deep(.page-picker > .picker-block:nth-child(2) > .picker-head > span) {
  display: none;
}

.catalog-picker.is-empty-override :deep(.page-picker > .picker-block:nth-child(2) > .picker-empty) {
  display: none;
}

/* 响应式 -------------------------------------------------------------- */
@media (max-width: 1180px) {
  .detail-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .hero-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .page-stage {
    height: 400px;
  }

  .page-stage.is-zoomed {
    height: 430px;
  }
}

@media (max-width: 720px) {
  .assignment-detail {
    gap: 14px;
  }

  .hero {
    padding: 18px 16px 16px;
  }

  .hero-actions {
    width: 100%;
  }

  .hero-actions .btn {
    flex: 1 1 auto;
    justify-content: center;
  }

  .page-panel {
    padding: 16px;
  }

  .grading-card,
  .errors-card,
  .export-card {
    padding: 16px;
  }

  .page-stage {
    height: 300px;
  }

  .page-stage.is-zoomed {
    height: 360px;
  }

  .export-formats {
    grid-template-columns: minmax(0, 1fr);
  }

  .skel-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .grading-foot {
    align-items: stretch;
  }

  .grading-actions {
    width: 100%;
  }

  .grading-actions .btn {
    flex: 1 1 auto;
    justify-content: center;
  }

  .head-actions {
    width: 100%;
  }

  .head-actions .btn {
    flex: 1 1 auto;
    justify-content: center;
  }

  .hero-title-row .page-title {
    font-size: 25px;
  }

  .error-item-actions {
    width: 100%;
    justify-content: flex-end;
  }

  .error-item-actions .icon-btn {
    width: 34px;
    height: 34px;
  }

  .line-list {
    max-height: 280px;
  }

  .state-card {
    padding: 36px 16px;
  }
}

@media (max-width: 420px) {
  .hero-stats {
    gap: 8px;
  }

  .stat {
    padding: 10px;
  }

  .stat-value {
    font-size: 22px;
  }

  .media-tab {
    padding: 6px 9px;
    font-size: 12px;
  }

  .meta-chip {
    font-size: 12px;
    padding: 4px 9px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .page-tab,
  .media-tab,
  .format-option,
  .back-link {
    transition: none;
  }
}
</style>
