<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import { gradeTone, gradingStatusLabel, gradingStatusTone } from '../labels'
import { navigate } from '../router'
import type { GradingStatus, Page, Student } from '../types'
import { toast } from '../ui'
import {
  clamp,
  formatBytes,
  formatDate,
  formatDateTime,
  formatPercent,
  formatScore,
  initialOf,
  todayString,
} from '../util'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'

type ErrorCategory = 'system' | 'student'
type ExportFormat = 'txt' | 'docx'
type StudentSortKey =
  | 'name'
  | 'class_name'
  | 'assignment_count'
  | 'graded_count'
  | 'average_score'
  | 'error_count'
  | 'system_errors'
  | 'student_errors'

interface StatsFilterEcho {
  date_from: string | null
  date_to: string | null
  student_id: number | null
  class_name: string | null
}

interface StatsSummary {
  assignment_count: number
  graded_count: number
  in_progress_count: number
  ungraded_count: number
  page_count: number
  reviewed_page_count: number
  average_score: number | null
  error_count: number
  system_errors: number
  student_errors: number
  system_error_ratio: number
  student_error_ratio: number
}

interface ErrorTypeStat {
  code: string
  label: string
  category: ErrorCategory | string
  count: number
}

interface ClassStat {
  class_name: string
  assignment_count: number
  graded_count: number
  average_score: number | null
  error_count: number
  system_errors: number
  student_errors: number
}

interface StudentStat {
  student_id: number
  name: string
  class_name: string
  assignment_count: number
  graded_count: number
  average_score: number | null
  error_count: number
  system_errors: number
  student_errors: number
}

interface AssignmentStat {
  id: number
  title: string
  student: {
    id: number
    name: string
    class_name: string
    student_no: string
  }
  assigned_date: string
  due_date: string | null
  page_count: number
  reviewed_pages: number
  error_count: number
  grade: string | null
  score: number | null
  grading_status: GradingStatus
  graded_at: string | null
}

interface StatisticsPayload {
  filters?: StatsFilterEcho
  summary: StatsSummary
  error_types: ErrorTypeStat[]
  by_class: ClassStat[]
  by_student: StudentStat[]
  assignments: AssignmentStat[]
}

interface ExportFile {
  format: string
  filename: string
  size: number
  mime?: string
  path?: string
  download_url?: string
}

interface StatsExportRecord {
  id: number
  assignment_id?: number | null
  kind?: string
  formats?: string[]
  files: ExportFile[]
  created_by?: number
  created_at?: string
}

interface ErrorTypeGroup {
  category: ErrorCategory
  title: string
  badgeClass: string
  description: string
  items: ErrorTypeStat[]
  total: number
}

interface StatusStatItem {
  key: 'graded' | 'in_progress' | 'ungraded'
  label: string
  count: number
  ratio: number
}

interface StudentColumn {
  key: StudentSortKey
  label: string
  numeric: boolean
}

const EMPTY_SUMMARY: StatsSummary = {
  assignment_count: 0,
  graded_count: 0,
  in_progress_count: 0,
  ungraded_count: 0,
  page_count: 0,
  reviewed_page_count: 0,
  average_score: null,
  error_count: 0,
  system_errors: 0,
  student_errors: 0,
  system_error_ratio: 0,
  student_error_ratio: 0,
}

const STUDENT_COLUMNS: StudentColumn[] = [
  { key: 'name', label: '学生', numeric: false },
  { key: 'class_name', label: '班级', numeric: false },
  { key: 'assignment_count', label: '作业数', numeric: true },
  { key: 'graded_count', label: '已批改', numeric: true },
  { key: 'average_score', label: '平均分', numeric: true },
  { key: 'error_count', label: '错点总数', numeric: true },
  { key: 'system_errors', label: '系统识别问题', numeric: true },
  { key: 'student_errors', label: '学生错点', numeric: true },
]

// 学生接口单页最多返回 500 条；循环分页取全量，并设置页数上限避免异常数据导致死循环。
const STUDENT_PAGE_LIMIT = 500
const STUDENT_MAX_PAGES = 40

/* ------------------------------ 筛选条件 ------------------------------ */

const filters = reactive({
  date_from: '',
  date_to: '',
  student_id: '' as number | '',
  class_name: '',
})

const applied = reactive({
  date_from: '',
  date_to: '',
  student_id: null as number | null,
  class_name: '',
})

const dateError = ref('')

const students = ref<Student[]>([])
const studentsTotal = ref(0)
const studentsLoading = ref(false)
const studentsError = ref('')
let studentsSeq = 0

const classOptions = computed<string[]>(() => {
  const names = new Set<string>()
  for (const student of students.value) {
    const name = (student.class_name || '').trim()
    if (name) names.add(name)
  }
  for (const row of stats.value?.by_class ?? []) {
    const name = (row.class_name || '').trim()
    if (name && name !== '未填写班级') names.add(name)
  }
  if (filters.class_name) names.add(filters.class_name)
  return Array.from(names).sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'))
})

const studentGroups = computed<{ label: string; items: Student[] }[]>(() => {
  const groups = new Map<string, Student[]>()
  for (const student of students.value) {
    const key = (student.class_name || '').trim() || '未填写班级'
    const list = groups.get(key)
    if (list) list.push(student)
    else groups.set(key, [student])
  }
  return Array.from(groups.entries()).map(([label, items]) => ({ label, items }))
})

const hasActiveFilter = computed<boolean>(
  () =>
    Boolean(applied.date_from) ||
    Boolean(applied.date_to) ||
    applied.student_id !== null ||
    Boolean(applied.class_name),
)

const appliedScopeLabel = computed<string>(() => {
  const parts: string[] = []
  if (applied.date_from && applied.date_to) parts.push(`${applied.date_from} 至 ${applied.date_to}`)
  else if (applied.date_from) parts.push(`${applied.date_from} 起`)
  else if (applied.date_to) parts.push(`截至 ${applied.date_to}`)
  else parts.push('全部日期')

  if (applied.student_id !== null) {
    const fromStats = byStudent.value.find((row) => row.student_id === applied.student_id)
    const fromStudents = students.value.find((item) => item.id === applied.student_id)
    if (fromStats) {
      parts.push(`学生：${fromStats.name}${fromStats.class_name ? `（${fromStats.class_name}）` : ''}`)
    } else if (fromStudents) {
      parts.push(`学生：${fromStudents.name}${fromStudents.class_name ? `（${fromStudents.class_name}）` : ''}`)
    } else {
      parts.push(`学生编号 #${applied.student_id}`)
    }
  } else if (applied.class_name) {
    parts.push(`班级：${applied.class_name}`)
  } else {
    parts.push('全部班级与学生')
  }
  return parts.join(' · ')
})

const activeQuickRange = computed<string>(() => {
  if (!filters.date_from && !filters.date_to) return 'all'
  const now = new Date()
  const today = todayString()
  if (filters.date_to !== today) return ''
  const monthStart = toDateString(new Date(now.getFullYear(), now.getMonth(), 1))
  const recentStart = toDateString(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 29))
  if (filters.date_from === monthStart) return 'month'
  if (filters.date_from === recentStart) return '30d'
  return ''
})

function toDateString(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function validateFilters(): string {
  if (filters.date_from && filters.date_to && filters.date_from > filters.date_to) {
    return '开始日期不能晚于结束日期，请调整后再查询'
  }
  return ''
}

function commitFilters(): void {
  applied.date_from = filters.date_from
  applied.date_to = filters.date_to
  applied.student_id = filters.student_id === '' ? null : Number(filters.student_id)
  applied.class_name = filters.class_name.trim()
}

function filtersDirty(): boolean {
  return (
    applied.date_from !== filters.date_from ||
    applied.date_to !== filters.date_to ||
    applied.student_id !== (filters.student_id === '' ? null : Number(filters.student_id)) ||
    applied.class_name !== filters.class_name.trim()
  )
}

function applyFilters(): void {
  const error = validateFilters()
  dateError.value = error
  if (error) return
  commitFilters()
  void loadStatistics()
}

function resetFilters(): void {
  filters.date_from = ''
  filters.date_to = ''
  filters.student_id = ''
  filters.class_name = ''
  dateError.value = ''
  commitFilters()
  void loadStatistics()
}

function onClassChange(event?: Event): void {
  if (event?.target instanceof HTMLSelectElement) {
    filters.class_name = event.target.value
    if (filters.class_name) filters.student_id = ''
  } else if (filters.class_name) {
    filters.student_id = ''
  }
  applyFilters()
}

function onStudentChange(event?: Event): void {
  if (event?.target instanceof HTMLSelectElement) {
    const raw = event.target.value
    filters.student_id = raw === '' ? '' : Number(raw)
    if (filters.student_id !== '') filters.class_name = ''
  } else if (filters.student_id !== '') {
    filters.class_name = ''
  }
  applyFilters()
}

function setThisMonth(): void {
  const now = new Date()
  filters.date_from = toDateString(new Date(now.getFullYear(), now.getMonth(), 1))
  filters.date_to = todayString()
  applyFilters()
}

function setRecent30Days(): void {
  const now = new Date()
  filters.date_from = toDateString(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 29))
  filters.date_to = todayString()
  applyFilters()
}

function setAllDates(): void {
  filters.date_from = ''
  filters.date_to = ''
  applyFilters()
}

/* ------------------------------ 数据加载 ------------------------------ */

const stats = ref<StatisticsPayload | null>(null)
const loading = ref(true)
const loadError = ref('')
const loadErrorHint = ref('')
let loadSeq = 0

const summary = computed<StatsSummary>(() => ({
  ...EMPTY_SUMMARY,
  ...(stats.value?.summary ?? {}),
}))

const errorTypes = computed<ErrorTypeStat[]>(() => stats.value?.error_types ?? [])
const byClass = computed<ClassStat[]>(() => stats.value?.by_class ?? [])
const byStudent = computed<StudentStat[]>(() => stats.value?.by_student ?? [])
const assignments = computed<AssignmentStat[]>(() => stats.value?.assignments ?? [])

const initialLoading = computed<boolean>(() => loading.value && !stats.value && !loadError.value)
const refreshing = computed<boolean>(() => loading.value || studentsLoading.value)

function buildFilterQuery(): string {
  const params = new URLSearchParams()
  if (applied.date_from) params.set('date_from', applied.date_from)
  if (applied.date_to) params.set('date_to', applied.date_to)
  if (applied.student_id !== null) params.set('student_id', String(applied.student_id))
  if (applied.class_name) params.set('class_name', applied.class_name)
  return params.toString()
}

function buildExportPayload(format: ExportFormat): {
  format: ExportFormat
  date_from?: string
  date_to?: string
  student_id?: number
  class_name?: string
} {
  const payload: {
    format: ExportFormat
    date_from?: string
    date_to?: string
    student_id?: number
    class_name?: string
  } = { format }
  if (applied.date_from) payload.date_from = applied.date_from
  if (applied.date_to) payload.date_to = applied.date_to
  if (applied.student_id !== null) payload.student_id = applied.student_id
  if (applied.class_name) payload.class_name = applied.class_name
  return payload
}

async function loadStatistics(): Promise<void> {
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  loadErrorHint.value = ''
  try {
    const query = buildFilterQuery()
    const data = await api.get<StatisticsPayload>(`/statistics${query ? `?${query}` : ''}`)
    if (seq !== loadSeq) return
    stats.value = {
      filters: data.filters,
      summary: { ...EMPTY_SUMMARY, ...(data.summary ?? {}) },
      error_types: Array.isArray(data.error_types) ? data.error_types : [],
      by_class: Array.isArray(data.by_class) ? data.by_class : [],
      by_student: Array.isArray(data.by_student) ? data.by_student : [],
      assignments: Array.isArray(data.assignments) ? data.assignments : [],
    }
  } catch (error) {
    if (seq !== loadSeq) return
    loadError.value = errorMessage(error)
    loadErrorHint.value = errorHint(error)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function loadStudents(): Promise<void> {
  const seq = ++studentsSeq
  studentsLoading.value = true
  studentsError.value = ''
  try {
    const collected: Student[] = []
    let total = 0
    let offset = 0
    for (let page = 0; page < STUDENT_MAX_PAGES; page += 1) {
      const data = await api.get<Page<Student>>(
        `/students?limit=${STUDENT_PAGE_LIMIT}&offset=${offset}`,
      )
      if (seq !== studentsSeq) return
      const items = Array.isArray(data.items) ? data.items : []
      total =
        typeof data.total === 'number' && Number.isFinite(data.total)
          ? data.total
          : collected.length + items.length
      collected.push(...items)
      offset += items.length
      if (items.length === 0 || collected.length >= total) break
    }
    if (seq !== studentsSeq) return
    students.value = collected
    studentsTotal.value = Math.max(total, collected.length)
  } catch (error) {
    if (seq !== studentsSeq) return
    const hint = errorHint(error)
    studentsError.value = `${errorMessage(error)}${hint ? `：${hint}` : ''}`
  } finally {
    if (seq === studentsSeq) studentsLoading.value = false
  }
}

async function refreshAll(): Promise<void> {
  const [studentsResult, statsResult] = await Promise.allSettled([loadStudents(), loadStatistics()])
  if (studentsResult.status === 'rejected') {
    const hint = errorHint(studentsResult.reason)
    studentsError.value = `${errorMessage(studentsResult.reason)}${hint ? `：${hint}` : ''}`
  }
  if (statsResult.status === 'rejected') {
    loadError.value = errorMessage(statsResult.reason)
    loadErrorHint.value = errorHint(statsResult.reason)
  }
}

onMounted(() => {
  void refreshAll()
})

onBeforeUnmount(() => {
  studentsSeq += 1
  loadSeq += 1
})

/* ------------------------------ 总览与错点 ------------------------------ */

function ratioOf(part: number | null | undefined, total: number | null | undefined): number {
  const p = typeof part === 'number' && Number.isFinite(part) ? part : 0
  const t = typeof total === 'number' && Number.isFinite(total) ? total : 0
  return t > 0 ? clamp(p / t, 0, 1) : 0
}

function ratioWidth(ratio: number | null | undefined): string {
  const value = typeof ratio === 'number' && Number.isFinite(ratio) ? ratio : 0
  return `${clamp(value * 100, 0, 100)}%`
}

function hasScore(value: number | null | undefined): boolean {
  return typeof value === 'number' && Number.isFinite(value)
}

const statusStats = computed<StatusStatItem[]>(() => {
  const current = summary.value
  const total = current.assignment_count
  return [
    {
      key: 'graded',
      label: '已批改',
      count: current.graded_count,
      ratio: ratioOf(current.graded_count, total),
    },
    {
      key: 'in_progress',
      label: '批改中',
      count: current.in_progress_count,
      ratio: ratioOf(current.in_progress_count, total),
    },
    {
      key: 'ungraded',
      label: '未批改',
      count: current.ungraded_count,
      ratio: ratioOf(current.ungraded_count, total),
    },
  ]
})

const errorTypeGroups = computed<ErrorTypeGroup[]>(() => {
  const all = errorTypes.value
  const build = (
    category: ErrorCategory,
    title: string,
    badgeClass: string,
    description: string,
  ): ErrorTypeGroup => {
    const items = all
      .map((item, index) => ({ item, index }))
      .filter(({ item }) => item.category === category)
      .sort((a, b) => (Number(b.item.count) || 0) - (Number(a.item.count) || 0) || a.index - b.index)
      .map(({ item }) => item)
    return {
      category,
      title,
      badgeClass,
      description,
      items,
      total: items.reduce((sum, item) => sum + (Number(item.count) || 0), 0),
    }
  }
  return [
    build('system', '系统识别问题', 'badge-blue', '漏检、误识、转写或译写、标点等识别侧问题'),
    build('student', '学生错点', 'badge-gold', '漏写漏答、多写、点位书写、错字错词等学生书写侧问题'),
  ]
})

const maxTypeCount = computed<number>(() => {
  const counts = errorTypes.value.map((item) => Number(item.count) || 0)
  return Math.max(1, ...counts)
})

const hasAnyErrorType = computed<boolean>(() =>
  errorTypes.value.some((item) => (Number(item.count) || 0) > 0),
)

function typeBarWidth(count: number): string {
  const value = Number(count) || 0
  if (value <= 0) return '0%'
  return `${Math.max(3, clamp((value / maxTypeCount.value) * 100, 0, 100))}%`
}

/* ------------------------------ 学生表排序 ------------------------------ */

const studentSort = reactive<{ key: StudentSortKey | null; dir: 'asc' | 'desc' }>({
  key: null,
  dir: 'asc',
})

const sortedStudents = computed<StudentStat[]>(() => {
  const rows = [...byStudent.value]
  const key = studentSort.key
  if (!key) return rows
  const dir: 1 | -1 = studentSort.dir === 'asc' ? 1 : -1
  rows.sort((a, b) => {
    if (key === 'average_score') {
      const av = a.average_score
      const bv = b.average_score
      if (av === null && bv === null) return 0
      if (av === null) return 1
      if (bv === null) return -1
      return (av - bv) * dir
    }
    if (key === 'name' || key === 'class_name') {
      return a[key].localeCompare(b[key], 'zh-Hans-CN') * dir
    }
    return (a[key] - b[key]) * dir
  })
  return rows
})

function toggleStudentSort(key: StudentSortKey): void {
  if (studentSort.key === key) {
    studentSort.dir = studentSort.dir === 'asc' ? 'desc' : 'asc'
    return
  }
  studentSort.key = key
  studentSort.dir = 'asc'
}

function resetStudentSort(): void {
  studentSort.key = null
  studentSort.dir = 'asc'
}

function studentAriaSort(key: StudentSortKey): 'ascending' | 'descending' | 'none' {
  if (studentSort.key !== key) return 'none'
  return studentSort.dir === 'asc' ? 'ascending' : 'descending'
}

/* ------------------------------ 导出与下载 ------------------------------ */

const exporting = ref<ExportFormat | null>(null)
const exportError = ref('')
const exportErrorHint = ref('')
const exportHistory = ref<StatsExportRecord[]>([])
const downloadingKey = ref('')

const exportBlockedReason = computed<string>(() => {
  if (studentsError.value) {
    return '学生筛选条件加载失败，暂不能导出；请先重试加载学生列表，筛选条件恢复后再导出。'
  }
  if (loadError.value) {
    return '当前筛选条件下的统计数据加载失败，暂不能导出；请先重试加载统计数据后再导出。'
  }
  return ''
})

const exportDisabled = computed<boolean>(
  () =>
    exporting.value !== null ||
    loading.value ||
    studentsLoading.value ||
    Boolean(exportBlockedReason.value),
)

interface ExportEntry {
  key: string
  record: StatsExportRecord
  file: ExportFile
}

const exportEntries = computed<ExportEntry[]>(() =>
  exportHistory.value.flatMap((record) =>
    (record.files ?? []).map((file) => ({
      key: exportFileKey(record.id, file),
      record,
      file,
    })),
  ),
)

function exportFileKey(recordId: number, file: ExportFile): string {
  return `${recordId}:${file.format}`
}

function formatLabel(format: string): string {
  if (format === 'txt') return 'TXT 文本'
  if (format === 'docx') return 'Word 文档'
  return format.toUpperCase()
}

async function exportStatistics(format: ExportFormat): Promise<void> {
  if (exporting.value) return
  const error = validateFilters()
  if (error) {
    dateError.value = error
    exportError.value = error
    exportErrorHint.value = '请先把日期范围调整为起始日期不晚于结束日期，再导出统计报告'
    toast(error, 'error')
    return
  }
  if (exportBlockedReason.value) {
    exportError.value = exportBlockedReason.value
    exportErrorHint.value = ''
    toast(exportBlockedReason.value, 'error')
    return
  }
  exporting.value = format
  exportError.value = ''
  exportErrorHint.value = ''
  try {
    if (filtersDirty()) {
      commitFilters()
      await loadStatistics()
      if (loadError.value) {
        exportError.value = `当前筛选条件加载失败，未执行导出：${loadError.value}`
        exportErrorHint.value = loadErrorHint.value
        toast('筛选条件加载失败，未执行导出', 'error')
        return
      }
    }
    const record = await api.post<StatsExportRecord>('/statistics/export', buildExportPayload(format))
    exportHistory.value = [record, ...exportHistory.value].slice(0, 6)
    const filename = record.files?.[0]?.filename
    toast(`统计报告已生成${filename ? `：${filename}` : ''}`, 'success')
  } catch (err) {
    exportError.value = errorMessage(err)
    exportErrorHint.value = errorHint(err)
    toast(exportError.value, 'error')
  } finally {
    exporting.value = null
  }
}

async function downloadExportFile(record: StatsExportRecord, file: ExportFile): Promise<void> {
  if (downloadingKey.value) return
  const key = exportFileKey(record.id, file)
  downloadingKey.value = key
  try {
    const fallback = file.filename || `statistics-${record.id}.${file.format}`
    await api.download(`/exports/${record.id}/files/${file.format}`, fallback)
    toast(`已开始下载 ${fallback}`, 'success')
  } catch (error) {
    const hint = errorHint(error)
    toast(`${errorMessage(error)}${hint ? `：${hint}` : ''}`, 'error')
  } finally {
    if (downloadingKey.value === key) downloadingKey.value = ''
  }
}

function openAssignment(id: number): void {
  navigate(`/assignments/${id}`)
}
</script>

<template>
  <section class="page statistics-page">
    <header class="page-head">
      <div class="page-head-main">
        <p class="eyebrow">TEACHING ANALYTICS</p>
        <h1 class="page-title">批改统计与<em>学情分析</em></h1>
        <p class="page-desc">
          按日期、班级或学生汇总作业批改情况，分开统计系统识别问题与学生错点，并按当前筛选条件导出 TXT 或 Word 统计报告。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" :disabled="refreshing" @click="refreshAll">
          <span v-if="refreshing" class="spinner spinner-sm"></span>
          <AppIcon v-else name="refresh" :size="16" />
          {{ refreshing ? '正在刷新…' : '刷新数据' }}
        </button>
      </div>
    </header>

    <!-- 筛选条件 -->
    <section class="card filter-card" aria-label="统计筛选条件">
      <div class="filter-head">
        <div>
          <h2 class="section-title">筛选条件</h2>
          <p class="section-sub">筛选变化后自动重新统计，也可以点击“查询”手动刷新当前结果</p>
        </div>
        <div class="quick-ranges" role="group" aria-label="快捷日期范围">
          <span class="quick-label">快捷范围</span>
          <button
            type="button"
            class="range-btn"
            :class="{ 'is-active': activeQuickRange === 'month' }"
            @click="setThisMonth"
          >
            本月
          </button>
          <button
            type="button"
            class="range-btn"
            :class="{ 'is-active': activeQuickRange === '30d' }"
            @click="setRecent30Days"
          >
            近30天
          </button>
          <button
            type="button"
            class="range-btn"
            :class="{ 'is-active': activeQuickRange === 'all' }"
            @click="setAllDates"
          >
            全部
          </button>
        </div>
      </div>

      <div class="filter-grid">
        <label class="field" for="stats-date-from">
          <span>起始日期</span>
          <input
            id="stats-date-from"
            v-model="filters.date_from"
            type="date"
            :max="filters.date_to || undefined"
            @change="applyFilters"
          />
        </label>
        <label class="field" for="stats-date-to">
          <span>结束日期</span>
          <input
            id="stats-date-to"
            v-model="filters.date_to"
            type="date"
            :min="filters.date_from || undefined"
            @change="applyFilters"
          />
        </label>
        <label class="field" for="stats-class">
          <span>班级</span>
          <select id="stats-class" v-model="filters.class_name" @change="onClassChange">
            <option value="">全部班级</option>
            <option v-for="name in classOptions" :key="name" :value="name">{{ name }}</option>
          </select>
        </label>
        <label class="field" for="stats-student">
          <span>学生</span>
          <select
            id="stats-student"
            v-model="filters.student_id"
            :disabled="studentsLoading || Boolean(studentsError)"
            @change="onStudentChange"
          >
            <option value="">{{ studentsLoading ? '正在加载学生…' : '全部学生' }}</option>
            <optgroup v-for="group in studentGroups" :key="group.label" :label="group.label">
              <option v-for="student in group.items" :key="student.id" :value="student.id">
                {{ student.name }}{{ student.student_no ? ` · ${student.student_no}` : '' }}
              </option>
            </optgroup>
          </select>
        </label>
      </div>

      <p v-if="dateError" class="filter-error" role="alert">
        <AppIcon name="alert" :size="15" />
        {{ dateError }}
      </p>
      <p v-if="studentsError" class="filter-error filter-error-soft" role="alert">
        <AppIcon name="alert" :size="15" />
        学生列表加载失败：{{ studentsError }}。学生筛选暂不可用，班级筛选可能不完整；导出已暂时禁用。
        <button class="link-btn" type="button" :disabled="studentsLoading" @click="loadStudents">
          {{ studentsLoading ? '正在重试…' : '重试加载学生' }}
        </button>
      </p>
      <p v-if="!studentsError && studentsTotal > students.length" class="filter-hint">
        <AppIcon name="info" :size="14" />
        当前仅加载前 {{ students.length }} 名学生（共 {{ studentsTotal }} 人），其余学生请到学生管理查看；班级列表可能不完整。
      </p>

      <div class="filter-actions">
        <div class="applied-scope">
          <span class="scope-label">当前统计范围</span>
          <span class="chip">{{ appliedScopeLabel }}</span>
          <span v-if="loading" class="scope-loading">
            <span class="spinner spinner-sm"></span>
            更新中…
          </span>
        </div>
        <div class="filter-buttons">
          <button class="btn btn-ghost" type="button" :disabled="loading" @click="resetFilters">重置</button>
          <button class="btn btn-primary" type="button" :disabled="loading" @click="applyFilters">
            <span v-if="loading" class="spinner spinner-sm spinner-light"></span>
            <AppIcon v-else name="search" :size="16" />
            查询
          </button>
        </div>
      </div>
      <p class="filter-hint">
        <AppIcon name="info" :size="14" />
        班级与学生筛选互斥，选择其一会清空另一个；日期按作业布置日期筛选，起止日期均包含在范围内。
      </p>
    </section>

    <!-- 首次加载 -->
    <div v-if="initialLoading" class="card state-card">
      <div class="loading-block">
        <span class="spinner"></span>
        <span>正在汇总批改数据…</span>
      </div>
    </div>

    <template v-else>
      <div v-if="loadError" class="form-alert form-alert-error error-banner" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ stats ? '统计刷新失败，以下展示的是上次成功加载的数据' : '统计数据加载失败' }}</strong>
          <p>{{ loadError }}<template v-if="loadErrorHint">：{{ loadErrorHint }}</template></p>
        </div>
        <button class="btn btn-sm btn-ghost banner-btn" type="button" :disabled="loading" @click="loadStatistics">
          重试
        </button>
      </div>

      <template v-if="stats">
        <div class="stats-results" :class="{ 'is-refreshing': loading }">
          <!-- 总览指标卡 -->
          <div class="stat-grid">
            <article class="card stat-card">
              <div class="stat-head">
                <span class="stat-icon tone-green"><AppIcon name="assignments" :size="19" /></span>
                <span class="stat-label">作业总数</span>
              </div>
              <p class="stat-value"><strong>{{ summary.assignment_count }}</strong><span>份</span></p>
              <p class="stat-note">
                已批改 {{ summary.graded_count }} 份 · 批改中 {{ summary.in_progress_count }} 份 · 未批改
                {{ summary.ungraded_count }} 份
              </p>
            </article>

            <article class="card stat-card">
              <div class="stat-head">
                <span class="stat-icon tone-gold"><AppIcon name="chart" :size="19" /></span>
                <span class="stat-label">平均分</span>
              </div>
              <p class="stat-value">
                <strong>{{ formatScore(summary.average_score) }}</strong>
                <span v-if="hasScore(summary.average_score)">分</span>
              </p>
              <p class="stat-note">按当前范围内已录入分数的作业计算，暂无分数时显示 —</p>
            </article>

            <article class="card stat-card">
              <div class="stat-head">
                <span class="stat-icon tone-blue"><AppIcon name="alert" :size="19" /></span>
                <span class="stat-label">错点总数</span>
              </div>
              <p class="stat-value"><strong>{{ summary.error_count }}</strong><span>处</span></p>
              <p class="stat-note">
                系统识别问题 {{ summary.system_errors }} 处 · 学生错点 {{ summary.student_errors }} 处
              </p>
            </article>

            <article class="card stat-card">
              <div class="stat-head">
                <span class="stat-icon tone-green"><AppIcon name="image" :size="19" /></span>
                <span class="stat-label">页数 / 已校对</span>
              </div>
              <p class="stat-value"><strong>{{ summary.page_count }}</strong><span>页</span></p>
              <p class="stat-note">
                已人工校对 {{ summary.reviewed_page_count }} 页 · 校对率
                {{ formatPercent(ratioOf(summary.reviewed_page_count, summary.page_count), 1) }}
              </p>
            </article>
          </div>

          <!-- 批改情况 与 错点来源构成 -->
          <div class="breakdown-grid">
            <section class="card card-pad">
              <div class="section-head">
                <div>
                  <h2 class="section-title">批改情况</h2>
                  <p class="section-sub">按作业份数统计当前批改进度</p>
                </div>
                <span class="badge badge-green">共 {{ summary.assignment_count }} 份</span>
              </div>
              <div
                class="segment-bar"
                role="img"
                :aria-label="`已批改 ${summary.graded_count} 份，批改中 ${summary.in_progress_count} 份，未批改 ${summary.ungraded_count} 份`"
              >
                <span
                  v-for="item in statusStats"
                  :key="item.key"
                  class="segment"
                  :class="`segment-${item.key}`"
                  :style="{ width: ratioWidth(item.ratio) }"
                ></span>
              </div>
              <ul class="legend-list">
                <li v-for="item in statusStats" :key="item.key">
                  <span class="legend-dot" :class="`segment-${item.key}`"></span>
                  <span class="legend-label">{{ item.label }}</span>
                  <strong class="legend-count">{{ item.count }} 份</strong>
                  <span class="legend-pct">{{ formatPercent(item.ratio, 1) }}</span>
                </li>
              </ul>
              <p class="breakdown-note">批改进度按作业当前批改状态汇总；未批改作业也可能已经生成识别结果。</p>
            </section>

            <section class="card card-pad">
              <div class="section-head">
                <div>
                  <h2 class="section-title">错点来源构成</h2>
                  <p class="section-sub">系统识别问题与学生错点分开统计</p>
                </div>
                <span class="badge" :class="summary.error_count ? 'badge-gold' : 'badge-gray'">
                  共 {{ summary.error_count }} 处
                </span>
              </div>
              <div
                class="segment-bar"
                role="img"
                :aria-label="`系统识别问题 ${summary.system_errors} 处，学生错点 ${summary.student_errors} 处`"
              >
                <span
                  class="segment segment-system"
                  :style="{ width: ratioWidth(summary.system_error_ratio) }"
                ></span>
                <span
                  class="segment segment-student"
                  :style="{ width: ratioWidth(summary.student_error_ratio) }"
                ></span>
              </div>
              <ul class="source-list">
                <li class="source-item">
                  <span class="legend-dot segment-system"></span>
                  <div class="source-copy">
                    <strong>系统识别问题</strong>
                    <span>漏检、误识、转写或译写、标点等识别侧问题</span>
                  </div>
                  <div class="source-numbers">
                    <strong>{{ summary.system_errors }} <small>处</small></strong>
                    <span>占全部错点 {{ formatPercent(summary.system_error_ratio, 1) }}</span>
                  </div>
                </li>
                <li class="source-item">
                  <span class="legend-dot segment-student"></span>
                  <div class="source-copy">
                    <strong>学生错点</strong>
                    <span>漏写漏答、多写、点位书写、错字错词等学生书写侧问题</span>
                  </div>
                  <div class="source-numbers">
                    <strong>{{ summary.student_errors }} <small>处</small></strong>
                    <span>占全部错点 {{ formatPercent(summary.student_error_ratio, 1) }}</span>
                  </div>
                </li>
              </ul>
              <p class="breakdown-note">占比以全部错点数为分母；无错点时占比显示 0.0%，系统识别问题单独归入识别侧。</p>
            </section>
          </div>

          <!-- 错点类型分布 -->
          <section class="card card-pad">
            <div class="section-head">
              <div>
                <h2 class="section-title">错点类型分布</h2>
                <p class="section-sub">按系统识别问题与学生错点分组展示各类型处数，条形长度按两类中的最大处数归一</p>
              </div>
              <div class="type-legend">
                <span class="badge badge-blue"><span class="badge-dot"></span>系统识别问题</span>
                <span class="badge badge-gold"><span class="badge-dot"></span>学生错点</span>
              </div>
            </div>

            <div v-if="hasAnyErrorType" class="error-group-grid">
              <div
                v-for="group in errorTypeGroups"
                :key="group.category"
                class="error-group"
                :class="`is-${group.category}`"
              >
                <div class="error-group-head">
                  <span class="badge badge-dot" :class="group.badgeClass">
                    <AppIcon :name="group.category === 'system' ? 'scan' : 'edit'" :size="13" />
                    {{ group.title }}
                  </span>
                  <span class="group-total">合计 {{ group.total }} 处</span>
                </div>
                <p class="group-desc">{{ group.description }}</p>
                <ul v-if="group.items.length && group.total > 0" class="type-list">
                  <li v-for="item in group.items" :key="item.code" class="type-item">
                    <div class="type-meta">
                      <span class="type-label">{{ item.label }}</span>
                      <span class="type-count">{{ item.count }} 处</span>
                    </div>
                    <div class="type-track">
                      <span class="type-fill" :style="{ width: typeBarWidth(item.count) }"></span>
                    </div>
                  </li>
                </ul>
                <p v-else class="type-group-empty">该分类在当前筛选范围内暂无错点记录。</p>
              </div>
            </div>
            <div v-else class="type-empty">
              <AppIcon name="check" :size="26" />
              <p>当前筛选范围内暂无错点记录，系统识别问题与学生错点均为 0 处。</p>
            </div>
          </section>

          <!-- 导出区 -->
          <section class="card card-pad export-card">
            <div class="section-head export-head">
              <div>
                <h2 class="section-title">导出统计报告</h2>
                <p class="section-sub">
                  导出内容与当前统计筛选条件一致：<strong class="scope-strong">{{ appliedScopeLabel }}</strong>
                </p>
              </div>
              <span class="chip export-chip"><AppIcon name="filter" :size="13" /> {{ appliedScopeLabel }}</span>
            </div>

            <div class="export-bar">
              <div class="export-buttons">
                <button
                  class="btn btn-primary"
                  type="button"
                  :disabled="exportDisabled"
                  @click="exportStatistics('txt')"
                >
                  <span v-if="exporting === 'txt'" class="spinner spinner-sm spinner-light"></span>
                  <AppIcon v-else name="download" :size="16" />
                  {{ exporting === 'txt' ? '正在生成 TXT…' : '导出 TXT' }}
                </button>
                <button
                  class="btn btn-gold"
                  type="button"
                  :disabled="exportDisabled"
                  @click="exportStatistics('docx')"
                >
                  <span v-if="exporting === 'docx'" class="spinner spinner-sm"></span>
                  <AppIcon v-else name="download" :size="16" />
                  {{ exporting === 'docx' ? '正在生成 Word…' : '导出 Word' }}
                </button>
              </div>
              <p class="export-note">
                <AppIcon name="info" :size="14" />
                每次导出都会按当前筛选条件重新统计并生成快照文件；生成与下载请求期间按钮会禁用。
              </p>
            </div>
            <p v-if="exportBlockedReason" class="filter-error filter-error-soft export-blocked" role="status">
              <AppIcon name="alert" :size="15" />
              {{ exportBlockedReason }}
            </p>

            <div v-if="exportError" class="form-alert form-alert-error export-error" role="alert">
              <AppIcon name="alert" :size="17" />
              <div>
                <strong>导出失败</strong>
                <p>
                  {{ exportError }}<template v-if="exportErrorHint">：{{ exportErrorHint }}</template>
                </p>
              </div>
            </div>

            <div v-if="exportEntries.length" class="export-history">
              <h3 class="export-history-title">本次会话生成的导出文件</h3>
              <ul class="export-list">
                <li v-for="entry in exportEntries" :key="entry.key" class="export-item">
                  <span class="export-file-icon">
                    <AppIcon :name="entry.file.format === 'docx' ? 'bookOpen' : 'assignments'" :size="18" />
                  </span>
                  <div class="export-file-info">
                    <strong class="export-filename">{{ entry.file.filename }}</strong>
                    <span class="cell-sub">
                      {{ formatLabel(entry.file.format) }} · {{ formatBytes(entry.file.size) }} · 导出编号 #{{
                        entry.record.id
                      }}
                      · 生成于 {{ formatDateTime(entry.record.created_at) }}
                    </span>
                  </div>
                  <button
                    class="btn btn-sm btn-soft"
                    type="button"
                    :disabled="downloadingKey !== ''"
                    @click="downloadExportFile(entry.record, entry.file)"
                  >
                    <span v-if="downloadingKey === entry.key" class="spinner spinner-sm"></span>
                    <AppIcon v-else name="download" :size="15" />
                    {{ downloadingKey === entry.key ? '下载中…' : '下载文件' }}
                  </button>
                </li>
              </ul>
            </div>
          </section>

          <!-- 班级汇总 -->
          <section class="card table-card">
            <header class="table-card-head">
              <h2 class="section-title">班级汇总 <span class="count">{{ byClass.length }}</span></h2>
              <p class="section-sub">按学生所在班级聚合当前筛选范围内的作业与错点；未填写班级的学生归入“未填写班级”</p>
            </header>
            <div v-if="byClass.length" class="table-wrap">
              <table class="data-table class-table">
                <thead>
                  <tr>
                    <th>班级</th>
                    <th class="num">作业数</th>
                    <th class="num">已批改</th>
                    <th class="num">平均分</th>
                    <th class="num">错点总数</th>
                    <th class="num">系统识别问题</th>
                    <th class="num">学生错点</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in byClass" :key="row.class_name">
                    <td>
                      <span class="cell-strong">{{ row.class_name || '未填写班级' }}</span>
                    </td>
                    <td class="num">{{ row.assignment_count }} 份</td>
                    <td class="num">{{ row.graded_count }} 份</td>
                    <td class="num">
                      <strong>{{ formatScore(row.average_score) }}</strong>
                      <template v-if="hasScore(row.average_score)"> 分</template>
                    </td>
                    <td class="num">{{ row.error_count }} 处</td>
                    <td class="num">
                      <span class="count-pill is-system">{{ row.system_errors }}</span>
                    </td>
                    <td class="num">
                      <span class="count-pill is-student">{{ row.student_errors }}</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-else class="table-empty">当前筛选范围内暂无班级汇总数据。</p>
          </section>

          <!-- 学生汇总 -->
          <section class="card table-card">
            <header class="table-card-head">
              <div class="table-card-head-row">
                <div>
                  <h2 class="section-title">学生汇总 <span class="count">{{ byStudent.length }}</span></h2>
                  <p class="section-sub">点击表头可排序；平均分按已录入分数的作业计算，未录入分数的学生排在最后</p>
                </div>
                <button
                  v-if="studentSort.key"
                  class="btn btn-sm btn-ghost"
                  type="button"
                  @click="resetStudentSort"
                >
                  <AppIcon name="refresh" :size="13" />
                  恢复默认排序
                </button>
              </div>
            </header>
            <div v-if="byStudent.length" class="table-wrap">
              <table class="data-table student-table">
                <thead>
                  <tr>
                    <th
                      v-for="column in STUDENT_COLUMNS"
                      :key="column.key"
                      :class="{ num: column.numeric }"
                      :aria-sort="studentAriaSort(column.key)"
                      scope="col"
                    >
                      <button
                        type="button"
                        class="sort-btn"
                        :class="{ 'is-active': studentSort.key === column.key }"
                        :title="`按${column.label}排序`"
                        @click="toggleStudentSort(column.key)"
                      >
                        {{ column.label }}
                        <span class="sort-arrow" aria-hidden="true">
                          {{ studentSort.key === column.key ? (studentSort.dir === 'asc' ? '↑' : '↓') : '↕' }}
                        </span>
                      </button>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in sortedStudents" :key="row.student_id">
                    <td>
                      <div class="student-cell">
                        <span class="mini-avatar" aria-hidden="true">{{ initialOf(row.name) }}</span>
                        <span class="cell-strong">{{ row.name || '未命名学生' }}</span>
                      </div>
                    </td>
                    <td>{{ row.class_name || '未填写班级' }}</td>
                    <td class="num">{{ row.assignment_count }} 份</td>
                    <td class="num">{{ row.graded_count }} 份</td>
                    <td class="num">
                      <strong>{{ formatScore(row.average_score) }}</strong>
                      <template v-if="hasScore(row.average_score)"> 分</template>
                    </td>
                    <td class="num">{{ row.error_count }} 处</td>
                    <td class="num">
                      <span class="count-pill is-system">{{ row.system_errors }}</span>
                    </td>
                    <td class="num">
                      <span class="count-pill is-student">{{ row.student_errors }}</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-else class="table-empty">当前筛选范围内暂无学生汇总数据。</p>
          </section>

          <!-- 作业明细 -->
          <section class="card table-card">
            <header class="table-card-head">
              <h2 class="section-title">作业明细 <span class="count">{{ assignments.length }}</span></h2>
              <p class="section-sub">当前筛选范围内的作业批改记录，点击“查看”进入作业详情核对错点与批改内容</p>
            </header>
            <div v-if="assignments.length" class="table-wrap">
              <table class="data-table assignment-table">
                <thead>
                  <tr>
                    <th>作业标题</th>
                    <th>学生 / 班级</th>
                    <th>布置日期</th>
                    <th class="num">页数 / 已校对</th>
                    <th class="num">错点数</th>
                    <th>等级 / 分数</th>
                    <th>批改状态</th>
                    <th class="col-action">操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in assignments" :key="row.id">
                    <td class="title-cell">
                      <span class="cell-strong">{{ row.title || '未命名作业' }}</span>
                      <span class="cell-sub">作业编号 #{{ row.id }}</span>
                    </td>
                    <td>
                      <span class="cell-strong">{{ row.student?.name || '未命名学生' }}</span>
                      <span class="cell-sub">
                        {{ row.student?.class_name || '未填写班级' }}
                        <template v-if="row.student?.student_no"> · {{ row.student.student_no }}</template>
                      </span>
                    </td>
                    <td>
                      <span class="cell-strong">{{ formatDate(row.assigned_date) }}</span>
                      <span v-if="row.due_date" class="cell-sub">截止 {{ formatDate(row.due_date) }}</span>
                    </td>
                    <td class="num">
                      <span class="cell-strong">{{ row.page_count }} 页</span>
                      <span class="cell-sub">已校对 {{ row.reviewed_pages }} 页</span>
                    </td>
                    <td class="num">
                      <span class="error-count" :class="{ 'is-zero': row.error_count === 0 }">{{ row.error_count }}</span>
                      <small> 处</small>
                    </td>
                    <td>
                      <template v-if="row.grade || hasScore(row.score)">
                        <span v-if="row.grade" class="badge" :class="`badge-${gradeTone(row.grade)}`">{{ row.grade }}</span>
                        <span v-if="hasScore(row.score)" class="grade-score">{{ formatScore(row.score) }} 分</span>
                      </template>
                      <span v-else class="muted">—</span>
                    </td>
                    <td>
                      <span class="badge badge-dot" :class="`badge-${gradingStatusTone(row.grading_status)}`">
                        {{ gradingStatusLabel(row.grading_status) }}
                      </span>
                      <span v-if="row.graded_at" class="cell-sub">批改于 {{ formatDateTime(row.graded_at) }}</span>
                    </td>
                    <td class="col-action">
                      <button class="link-btn" type="button" @click="openAssignment(row.id)">
                        查看
                        <AppIcon name="arrowRight" :size="14" />
                      </button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <EmptyState
              v-else
              icon="assignments"
              title="当前范围内暂无作业记录"
              :description="
                hasActiveFilter
                  ? '当前筛选条件下没有作业记录，可以调整或重置筛选条件后再查看。'
                  : '还没有登记任何作业，可先前往批改记录创建学生作业。'
              "
            >
              <button v-if="hasActiveFilter" class="btn btn-primary btn-sm" type="button" @click="resetFilters">
                <AppIcon name="refresh" :size="15" />
                重置筛选
              </button>
              <button v-else class="btn btn-primary btn-sm" type="button" @click="navigate('/assignments')">
                <AppIcon name="assignments" :size="15" />
                前往批改记录
              </button>
            </EmptyState>
          </section>
        </div>
      </template>

      <section v-else-if="loadError" class="card state-card">
        <EmptyState
          icon="alert"
          title="暂时无法加载统计数据"
          :description="`${loadError}${loadErrorHint ? `：${loadErrorHint}` : ''}`"
        >
          <button class="btn btn-primary btn-sm" type="button" :disabled="loading" @click="loadStatistics">
            <AppIcon name="refresh" :size="15" />
            重新加载
          </button>
        </EmptyState>
      </section>
    </template>
  </section>
</template>

<style scoped>
.statistics-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.statistics-page > .page-head {
  margin-bottom: 4px;
}

/* 筛选卡 */
.filter-card {
  padding: 21px 24px 19px;
}

.filter-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px 20px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}

.filter-head .section-title {
  margin-bottom: 4px;
}

.quick-ranges {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.quick-label {
  color: var(--muted);
  font-size: 12px;
  margin-right: 2px;
}

.range-btn {
  height: 32px;
  padding: 0 13px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  transition: color 0.18s ease, border-color 0.18s ease, background 0.18s ease, box-shadow 0.18s ease;
}

.range-btn:hover {
  border-color: var(--green);
  color: var(--green-deep);
}

.range-btn.is-active {
  color: #fdf9ef;
  background: linear-gradient(135deg, #215a47, #173f33);
  border-color: transparent;
  box-shadow: 0 8px 16px -12px rgba(18, 54, 43, 0.9);
}

.filter-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.filter-grid .field select:disabled {
  opacity: 0.62;
  background-color: var(--surface-soft);
}

.filter-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px dashed var(--line);
}

.applied-scope {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}

.scope-label {
  color: var(--muted);
  font-size: 12px;
  flex-shrink: 0;
}

.applied-scope .chip {
  max-width: 100%;
  overflow-wrap: anywhere;
  line-height: 1.55;
}

.scope-loading {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 12px;
}

.filter-buttons {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.filter-error {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  margin-top: 12px;
  color: var(--danger);
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.6;
}

.filter-error .app-icon {
  flex-shrink: 0;
}

.filter-error-soft {
  color: var(--amber);
}

.filter-hint {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 10px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
}

.filter-hint .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--gold-deep);
}

/* 加载与结果 */
.state-card {
  padding: 8px;
}

.error-banner {
  align-items: center;
}

.error-banner > div {
  flex: 1;
  min-width: 0;
}

.banner-btn {
  flex-shrink: 0;
}

.stats-results {
  display: flex;
  flex-direction: column;
  gap: 18px;
  transition: opacity 0.2s ease;
}

.stats-results.is-refreshing {
  opacity: 0.68;
}

/* 指标卡 */
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}

.stat-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 19px 21px 18px;
}

.stat-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}

.stat-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  border-radius: 12px;
}

.tone-green {
  color: var(--green);
  background: var(--green-soft);
}

.tone-gold {
  color: var(--gold-deep);
  background: var(--gold-soft);
}

.tone-blue {
  color: var(--blue);
  background: var(--blue-soft);
}

.stat-label {
  color: var(--ink-2);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.stat-value {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-bottom: 8px;
  color: var(--ink);
  line-height: 1.1;
}

.stat-value strong {
  font-family: var(--font-serif);
  font-size: clamp(26px, 2.4vw, 34px);
  font-weight: 700;
  letter-spacing: -0.01em;
}

.stat-value span {
  color: var(--muted);
  font-size: 12.5px;
}

.stat-note {
  margin-top: auto;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
}

/* 批改与来源构成 */
.breakdown-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.breakdown-grid .section-head {
  align-items: flex-start;
  margin-bottom: 18px;
}

.segment-bar {
  display: flex;
  width: 100%;
  height: 12px;
  border-radius: 999px;
  overflow: hidden;
  background: #efe8da;
  border: 1px solid var(--line);
}

.segment {
  display: block;
  height: 100%;
  min-width: 0;
  transition: width 0.35s cubic-bezier(0.22, 0.8, 0.3, 1);
}

.segment + .segment {
  border-left: 2px solid var(--surface);
}

.segment-graded {
  background: linear-gradient(90deg, #2f7059, #1b4d3d);
}

.segment-in_progress {
  background: linear-gradient(90deg, #5a8c99, #396a77);
}

.segment-ungraded {
  background: #cbbfa8;
}

.segment-system {
  background: linear-gradient(90deg, #5a8c99, #396a77);
}

.segment-student {
  background: linear-gradient(90deg, #d6a860, #b17a2c);
}

.legend-list {
  display: grid;
  gap: 10px;
  margin-top: 16px;
}

.legend-list li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}

.legend-dot {
  width: 9px;
  height: 9px;
  flex-shrink: 0;
  border-radius: 50%;
}

.legend-label {
  flex: 1;
  min-width: 0;
  color: var(--ink-2);
}

.legend-count {
  color: var(--ink);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.legend-pct {
  width: 54px;
  text-align: right;
  color: var(--muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.source-list {
  display: grid;
  gap: 10px;
  margin-top: 16px;
}

.source-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 12px;
  border-radius: 13px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.source-item .legend-dot {
  margin-top: 6px;
}

.source-copy {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.source-copy strong {
  color: var(--ink);
  font-size: 13.5px;
  font-weight: 600;
}

.source-copy span {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
}

.source-numbers {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex-shrink: 0;
  text-align: right;
}

.source-numbers strong {
  font-family: var(--font-serif);
  font-size: 20px;
  line-height: 1.2;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.source-numbers strong small {
  font-family: var(--font-sans);
  font-size: 11px;
  font-weight: 500;
  color: var(--muted);
}

.source-numbers span {
  color: var(--muted);
  font-size: 11.5px;
  white-space: nowrap;
}

.breakdown-note {
  margin-top: 14px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

/* 错点类型 */
.type-legend {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.error-group-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.error-group {
  min-width: 0;
  padding: 15px 17px 18px;
  border-radius: var(--radius);
  border: 1px solid var(--line);
  background: var(--surface-soft);
}

.error-group.is-system {
  border-top: 3px solid var(--blue);
}

.error-group.is-student {
  border-top: 3px solid var(--gold);
}

.error-group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.error-group-head .badge .app-icon {
  margin-left: -2px;
}

.group-total {
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.group-desc {
  margin-top: 9px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.type-list {
  display: grid;
  gap: 11px;
  margin-top: 14px;
}

.type-meta {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 5px;
}

.type-label {
  color: var(--ink-2);
  font-size: 12.5px;
  font-weight: 500;
}

.type-count {
  color: var(--ink);
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.type-track {
  height: 8px;
  border-radius: 999px;
  overflow: hidden;
  background: rgba(23, 38, 31, 0.07);
}

.type-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  transition: width 0.35s cubic-bezier(0.22, 0.8, 0.3, 1);
}

.is-system .type-fill {
  background: linear-gradient(90deg, #5a8c99, #396a77);
}

.is-student .type-fill {
  background: linear-gradient(90deg, #d6a860, #b17a2c);
}

.type-group-empty {
  margin-top: 14px;
  padding: 14px 0 4px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.type-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 26px 16px 18px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}

.type-empty .app-icon {
  color: var(--green);
}

/* 导出 */
.export-card {
  background:
    linear-gradient(135deg, rgba(247, 236, 215, 0.62), rgba(255, 253, 248, 0.96) 48%),
    var(--surface);
}

.export-head {
  align-items: flex-start;
  margin-bottom: 16px;
}

.export-head .section-sub {
  line-height: 1.7;
}

.scope-strong {
  color: var(--ink-2);
  font-weight: 600;
}

.export-chip {
  max-width: 100%;
  overflow-wrap: anywhere;
  background: rgba(255, 253, 248, 0.82);
  line-height: 1.55;
}

.export-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px 20px;
  flex-wrap: wrap;
}

.export-buttons {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.export-note {
  display: inline-flex;
  align-items: flex-start;
  gap: 6px;
  max-width: 540px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
}

.export-note .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--gold-deep);
}

.export-error {
  margin-top: 14px;
}

.export-blocked {
  margin: 12px 0 0;
}

.export-history {
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px dashed var(--line);
}

.export-history-title {
  margin-bottom: 10px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 14.5px;
  font-weight: 700;
  letter-spacing: 0.01em;
}

.export-list {
  display: grid;
  gap: 9px;
}

.export-item {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 11px 13px;
  border-radius: 14px;
  background: var(--surface);
  border: 1px solid var(--line);
}

.export-file-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: 11px;
  background: var(--green-soft);
  color: var(--green-deep);
}

.export-file-info {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.export-filename {
  color: var(--ink);
  font-size: 13px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.export-file-info .cell-sub {
  margin-top: 0;
  line-height: 1.55;
}

.export-item .btn {
  flex-shrink: 0;
}

/* 表格 */
.table-card-head {
  padding: 21px 24px 14px;
}

.table-card-head .section-title {
  margin-bottom: 4px;
}

.table-card-head .section-sub {
  margin-top: 0;
  line-height: 1.65;
}

.table-card-head-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.class-table {
  min-width: 760px;
}

.student-table {
  min-width: 900px;
}

.assignment-table {
  min-width: 1000px;
}

.data-table th.num,
.data-table td.num {
  text-align: right;
}

.data-table td.num {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.data-table th.col-action,
.data-table td.col-action {
  text-align: right;
}

.sort-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  white-space: nowrap;
  transition: color 0.18s ease;
}

.sort-btn:hover {
  color: var(--green);
}

.sort-btn.is-active {
  color: var(--green-deep);
}

.sort-arrow {
  font-size: 11px;
  line-height: 1;
  opacity: 0.5;
}

.sort-btn.is-active .sort-arrow {
  color: var(--gold-deep);
  opacity: 1;
}

.data-table th.num .sort-btn {
  width: 100%;
  justify-content: flex-end;
}

.count-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 36px;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.6;
}

.count-pill.is-system {
  color: var(--blue);
  background: var(--blue-soft);
}

.count-pill.is-student {
  color: var(--gold-deep);
  background: var(--gold-soft);
}

.mini-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  border-radius: 9px;
  background: var(--green-soft);
  color: var(--green-deep);
  font-family: var(--font-serif);
  font-size: 12.5px;
  font-weight: 700;
}

.student-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.title-cell {
  min-width: 180px;
}

.error-count {
  color: var(--ink);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.error-count.is-zero {
  color: var(--muted);
  font-weight: 500;
}

.grade-score {
  margin-left: 6px;
  color: var(--ink);
  font-weight: 600;
  white-space: nowrap;
}

.link-btn .app-icon {
  transition: transform 0.18s ease;
}

.link-btn:hover .app-icon {
  transform: translateX(2px);
}

@media (max-width: 1180px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 1024px) {
  .filter-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .breakdown-grid,
  .error-group-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .statistics-page {
    gap: 14px;
  }

  .filter-card {
    padding: 16px;
  }

  .filter-head {
    margin-bottom: 12px;
  }

  .quick-ranges {
    width: 100%;
  }

  .filter-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }

  .filter-actions {
    margin-top: 12px;
    padding-top: 12px;
  }

  .filter-buttons {
    width: 100%;
  }

  .filter-buttons .btn {
    flex: 1;
  }

  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }

  .stat-card {
    padding: 14px 13px;
  }

  .stat-head {
    gap: 8px;
    margin-bottom: 11px;
  }

  .stat-icon {
    width: 32px;
    height: 32px;
    border-radius: 10px;
  }

  .stat-label {
    font-size: 12.5px;
  }

  .stat-value strong {
    font-size: 26px;
  }

  .stat-note {
    font-size: 11.5px;
  }

  .breakdown-grid {
    gap: 14px;
  }

  .breakdown-grid .card-pad {
    padding: 17px 15px;
  }

  .breakdown-grid .section-head {
    margin-bottom: 14px;
  }

  .source-item {
    gap: 8px;
    padding: 10px;
  }

  .source-numbers strong {
    font-size: 18px;
  }

  .error-group {
    padding: 14px;
  }

  .table-card-head {
    padding: 17px 16px 12px;
  }

  .export-head {
    margin-bottom: 14px;
  }

  .export-buttons {
    width: 100%;
  }

  .export-buttons .btn {
    flex: 1;
    min-width: 140px;
  }

  .export-item {
    flex-wrap: wrap;
  }

  .export-file-info {
    flex-basis: calc(100% - 52px);
  }

  .export-item .btn {
    width: 100%;
  }

  .error-banner {
    align-items: flex-start;
    flex-wrap: wrap;
  }
}

@media (max-width: 380px) {
  .stat-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
