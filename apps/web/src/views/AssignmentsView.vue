<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import { navigate, route } from '../router'
import AppIcon from '../components/AppIcon.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import EmptyState from '../components/EmptyState.vue'
import Modal from '../components/Modal.vue'
import PagePicker, { type PickerItem } from '../components/PagePicker.vue'
import {
  gradeTone,
  gradingStatusLabel,
  gradingStatusTone,
} from '../labels'
import type {
  AssignmentSummary,
  Page,
  RecognitionDetail,
  RecognitionSummary,
  Student,
} from '../types'
import { toast } from '../ui'
import {
  debounce,
  emptyToNull,
  formatDate,
  formatDateTime,
  formatScore,
  initialOf,
  todayString,
} from '../util'

const PAGE_SIZE = 12
const STUDENT_OPTION_LIMIT = 500
const RECOGNITION_PAGE_SIZE = 50

const loading = ref(false)
const loadError = ref('')
const items = ref<AssignmentSummary[]>([])
const total = ref(0)
const offset = ref(0)

const filters = reactive({
  q: '',
  grading_status: '',
  student_id: '' as number | '',
  date_from: '',
  date_to: '',
})

const dateError = ref('')

const students = ref<Student[]>([])
const studentsTotal = ref(0)
const studentsLoading = ref(false)
const studentsError = ref('')
const studentsTruncated = computed(
  () => students.value.length >= STUDENT_OPTION_LIMIT && studentsTotal.value > students.value.length,
)

const createOpen = ref(false)
const saving = ref(false)
const formError = ref('')
const prefill = ref<PickerItem | null>(null)
const recognitionCatalog = ref<PickerItem[]>([])
const recognitionTotal = ref(0)
const recognitionOffset = ref(0)
const recognitionQuery = ref('')
const recognitionsLoading = ref(false)
const recognitionsError = ref('')
const known = ref<Record<number, PickerItem>>({})
const selectedIds = ref<number[]>([])
let recognitionSeq = 0
let recognitionRetryOffset = 0
let recognitionRetryQuery = ''

const form = reactive({
  title: '',
  student_id: '' as number | '',
  assigned_date: todayString(),
  due_date: '',
  note: '',
})

const deleteTarget = ref<AssignmentSummary | null>(null)
const deleting = ref(false)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const currentPage = computed(() => Math.floor(offset.value / PAGE_SIZE) + 1)
const pickerStudentId = computed<number | null>(() =>
  form.student_id === '' ? null : Number(form.student_id),
)
const hasActiveFilters = computed(() =>
  Boolean(
    filters.q.trim() ||
      filters.grading_status ||
      filters.student_id !== '' ||
      filters.date_from ||
      filters.date_to,
  ),
)

function toPickerItem(record: RecognitionSummary | RecognitionDetail): PickerItem {
  const student = record.student
  return {
    id: record.id,
    title: record.title,
    student_id: student?.id ?? null,
    student_name: student ? `${student.name}${student.class_name ? ` · ${student.class_name}` : ''}` : '未关联学生',
    created_at: record.created_at,
    review_status: record.review_status,
  }
}

function buildQuery(): string {
  const params = new URLSearchParams()
  params.set('limit', String(PAGE_SIZE))
  params.set('offset', String(offset.value))
  if (filters.q.trim()) params.set('q', filters.q.trim())
  if (filters.grading_status) params.set('grading_status', filters.grading_status)
  if (filters.student_id !== '') params.set('student_id', String(filters.student_id))
  if (filters.date_from) params.set('date_from', filters.date_from)
  if (filters.date_to) params.set('date_to', filters.date_to)
  return params.toString()
}

function validateDateRange(): string {
  if (filters.date_from && filters.date_to && filters.date_from > filters.date_to) {
    return '布置日期区间有误：开始日期不能晚于结束日期，请调整后再查询'
  }
  return ''
}

let loadSeq = 0

async function loadAssignments(): Promise<void> {
  const seq = ++loadSeq
  const rangeError = validateDateRange()
  dateError.value = rangeError
  if (rangeError) {
    loading.value = false
    loadError.value = ''
    return
  }
  loading.value = true
  loadError.value = ''
  try {
    const result = await api.get<Page<AssignmentSummary>>(`/assignments?${buildQuery()}`)
    if (seq !== loadSeq) return
    items.value = result.items
    total.value = result.total
    if (result.total > 0 && offset.value >= result.total && result.items.length === 0) {
      offset.value = Math.max(0, Math.floor((result.total - 1) / PAGE_SIZE) * PAGE_SIZE)
      await loadAssignments()
    }
  } catch (error) {
    if (seq !== loadSeq) return
    loadError.value = errorMessage(error)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function loadStudents(force = false): Promise<void> {
  if (studentsLoading.value) return
  if (!force && students.value.length > 0 && !studentsError.value) return
  studentsLoading.value = true
  studentsError.value = ''
  try {
    const result = await api.get<Page<Student>>(`/students?limit=${STUDENT_OPTION_LIMIT}&offset=0`)
    students.value = Array.isArray(result?.items) ? result.items : []
    studentsTotal.value = typeof result?.total === 'number' ? result.total : students.value.length
  } catch (error) {
    const hint = errorHint(error)
    studentsError.value = hint ? `${errorMessage(error)}：${hint}` : errorMessage(error)
  } finally {
    studentsLoading.value = false
  }
}

const debouncedSearch = debounce(() => {
  offset.value = 0
  void loadAssignments()
}, 280)

function onSearchInput(): void {
  debouncedSearch()
}

function applyFilters(): void {
  offset.value = 0
  void loadAssignments()
}

function clearFilters(): void {
  filters.q = ''
  filters.grading_status = ''
  filters.student_id = ''
  filters.date_from = ''
  filters.date_to = ''
  dateError.value = ''
  offset.value = 0
  void loadAssignments()
}

function goPage(delta: number): void {
  if (validateDateRange()) return
  const next = offset.value + delta * PAGE_SIZE
  if (next < 0 || next >= total.value) return
  offset.value = next
  void loadAssignments()
}

function buildRecognitionQuery(targetOffset: number, query: string): string {
  const params = new URLSearchParams()
  params.set('limit', String(RECOGNITION_PAGE_SIZE))
  params.set('offset', String(targetOffset))
  params.set('status', 'completed')
  const trimmed = query.trim()
  if (trimmed) params.set('q', trimmed)
  return params.toString()
}

function mergeKnownItems(items: PickerItem[]): void {
  if (!items.length) return
  const nextKnown: Record<number, PickerItem> = { ...known.value }
  for (const item of items) nextKnown[item.id] = item
  known.value = nextKnown
}

function resetRecognitionCatalog(): void {
  recognitionCatalog.value = []
  recognitionTotal.value = 0
  recognitionOffset.value = 0
  recognitionQuery.value = ''
  recognitionsError.value = ''
  recognitionsLoading.value = false
  recognitionRetryOffset = 0
  recognitionRetryQuery = ''
}

async function loadRecognitionCatalog(targetOffset: number, query: string): Promise<void> {
  const seq = ++recognitionSeq
  const trimmed = query.trim()
  recognitionRetryOffset = targetOffset
  recognitionRetryQuery = query
  recognitionsLoading.value = true
  recognitionsError.value = ''
  try {
    const result = await api.get<Page<RecognitionSummary>>(
      `/recognitions?${buildRecognitionQuery(targetOffset, query)}`,
    )
    if (seq !== recognitionSeq) return
    let entries = Array.isArray(result?.items) ? result.items : []
    let total = typeof result?.total === 'number' ? result.total : entries.length
    let loadedOffset = targetOffset
    if (total > 0 && loadedOffset >= total && entries.length === 0) {
      // 记录减少导致当前页越界时回退到最后一页，避免停在空页。
      const lastOffset = Math.max(0, Math.floor((total - 1) / RECOGNITION_PAGE_SIZE) * RECOGNITION_PAGE_SIZE)
      if (lastOffset !== loadedOffset) {
        recognitionRetryOffset = lastOffset
        const fallback = await api.get<Page<RecognitionSummary>>(
          `/recognitions?${buildRecognitionQuery(lastOffset, query)}`,
        )
        if (seq !== recognitionSeq) return
        entries = Array.isArray(fallback?.items) ? fallback.items : []
        total = typeof fallback?.total === 'number' ? fallback.total : total
        loadedOffset = lastOffset
      }
    }
    const mapped = entries.map(toPickerItem)
    recognitionCatalog.value = mapped
    recognitionTotal.value = total
    recognitionOffset.value = loadedOffset
    recognitionQuery.value = trimmed
    mergeKnownItems(mapped)
  } catch (error) {
    if (seq !== recognitionSeq) return
    const hint = errorHint(error)
    recognitionsError.value = hint ? `${errorMessage(error)}（${hint}）` : errorMessage(error)
  } finally {
    if (seq === recognitionSeq) recognitionsLoading.value = false
  }
}

function onRecognitionSearch(keyword: string): void {
  recognitionQuery.value = keyword
  recognitionOffset.value = 0
  void loadRecognitionCatalog(0, keyword)
}

function onRecognitionPage(delta: number): void {
  const next = recognitionOffset.value + delta * RECOGNITION_PAGE_SIZE
  if (next < 0 || (recognitionTotal.value > 0 && next >= recognitionTotal.value)) return
  void loadRecognitionCatalog(next, recognitionQuery.value)
}

function retryRecognitionCatalog(): void {
  void loadRecognitionCatalog(recognitionRetryOffset, recognitionRetryQuery)
}

function resetForm(): void {
  prefill.value = null
  known.value = {}
  resetRecognitionCatalog()
  form.title = ''
  form.student_id = ''
  form.assigned_date = todayString()
  form.due_date = ''
  form.note = ''
  selectedIds.value = []
  formError.value = ''
}

async function openCreate(): Promise<void> {
  resetForm()
  createOpen.value = true
  await Promise.all([loadStudents(), loadRecognitionCatalog(0, '')])
}

async function openCreateWithRecognition(recognitionId: number): Promise<void> {
  createOpen.value = true
  prefill.value = null
  known.value = {}
  selectedIds.value = []
  formError.value = ''
  resetRecognitionCatalog()
  await Promise.all([loadStudents(), loadRecognitionCatalog(0, '')])
  try {
    const detail = await api.get<RecognitionDetail>(`/recognitions/${recognitionId}`)
    if (detail.status !== 'completed') {
      createOpen.value = false
      toast('该识别记录尚未完成，暂不能加入作业', 'warning')
      navigate('/assignments', {}, { replace: true })
      return
    }
    const item = toPickerItem(detail)
    prefill.value = item
    known.value = { ...known.value, [item.id]: item }
    form.title = detail.title || `盲文识别 #${detail.id}`
    form.assigned_date = todayString()
    form.due_date = ''
    form.note = ''
    form.student_id = detail.student?.id ?? ''
    selectedIds.value = [detail.id]
  } catch (error) {
    createOpen.value = false
    toast(errorMessage(error), 'error')
    navigate('/assignments', {}, { replace: true })
  }
}

function closeCreate(): void {
  if (saving.value) return
  createOpen.value = false
  if (route.query.recognition_id) {
    navigate('/assignments', {}, { replace: true })
  }
}

watch(
  () => form.student_id,
  (value) => {
    if (!createOpen.value || value === '') return
    const sid = Number(value)
    const map: Record<number, PickerItem> = {}
    for (const item of recognitionCatalog.value) map[item.id] = item
    for (const [key, item] of Object.entries(known.value)) map[Number(key)] = item
    selectedIds.value = selectedIds.value.filter((id) => {
      const item = map[id]
      return !item || item.student_id === null || item.student_id === undefined || item.student_id === sid
    })
  },
)

function validateForm(): string {
  if (!form.title.trim()) return '请填写作业标题'
  if (form.title.trim().length > 120) return '作业标题最多 120 个字'
  if (form.student_id === '') return '请选择学生'
  if (!form.assigned_date) return '请选择布置日期'
  if (form.due_date && form.due_date < form.assigned_date) return '截止日期不能早于布置日期'
  if (selectedIds.value.length === 0) return '请至少选择 1 个识别页'
  return ''
}

async function submitCreate(): Promise<void> {
  if (saving.value) return
  formError.value = validateForm()
  if (formError.value) return
  saving.value = true
  try {
    const created = await api.post<AssignmentSummary>('/assignments', {
      title: form.title.trim(),
      student_id: Number(form.student_id),
      assigned_date: form.assigned_date,
      due_date: emptyToNull(form.due_date),
      note: form.note.trim(),
      recognition_ids: [...selectedIds.value],
    })
    createOpen.value = false
    toast('作业已创建，可以开始逐页批改', 'success')
    navigate(`/assignments/${created.id}`)
  } catch (error) {
    const hint = errorHint(error)
    formError.value = hint ? `${errorMessage(error)}（${hint}）` : errorMessage(error)
  } finally {
    saving.value = false
  }
}

function openDetail(id: number): void {
  navigate(`/assignments/${id}`)
}

function askDelete(item: AssignmentSummary): void {
  deleteTarget.value = item
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await api.delete(`/assignments/${target.id}`)
    deleteTarget.value = null
    toast(`已删除作业「${target.title}」`, 'success')
    if (items.value.length === 1 && offset.value > 0) offset.value = Math.max(0, offset.value - PAGE_SIZE)
    await loadAssignments()
  } catch (error) {
    toast(errorMessage(error), 'error')
  } finally {
    deleting.value = false
  }
}

onMounted(async () => {
  void loadStudents()
  await loadAssignments()
  const raw = route.query.recognition_id
  const rid = typeof raw === 'string' ? Number(raw) : NaN
  if (Number.isInteger(rid) && rid > 0) {
    await openCreateWithRecognition(rid)
  }
})
</script>

<template>
  <div class="page assignments-page">
    <div class="page-head">
      <div class="page-head-main">
        <p class="eyebrow">作业批改</p>
        <h1 class="page-title">布置作业，<em>逐页核对</em></h1>
        <p class="page-desc">从已完成的盲文识别记录中选择页面组成作业，核对转写内容并记录学生错点，完成后导出批改成果。</p>
      </div>
      <div class="page-actions">
        <a class="btn btn-ghost" href="#/recognitions" @click.prevent="navigate('/recognitions')">
          <AppIcon name="scan" :size="16" />
          识别记录
        </a>
        <button class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="17" />
          新建作业
        </button>
      </div>
    </div>

    <div class="card filter-card">
      <div class="search-box filter-search">
        <AppIcon name="search" :size="16" />
        <input
          v-model="filters.q"
          type="search"
          placeholder="搜索作业标题、学生姓名、班级或备注…"
          aria-label="搜索作业"
          @input="onSearchInput"
        />
      </div>
      <label class="filter-select">
        <span>批改状态</span>
        <select v-model="filters.grading_status" class="select-sm" @change="applyFilters">
          <option value="">全部状态</option>
          <option value="ungraded">未批改</option>
          <option value="in_progress">批改中</option>
          <option value="graded">已批改</option>
        </select>
      </label>
      <label class="filter-select">
        <span>学生</span>
        <select v-model="filters.student_id" class="select-sm" :disabled="studentsLoading" @change="applyFilters">
          <option value="">{{ studentsLoading ? '正在加载学生…' : '全部学生' }}</option>
          <option v-for="student in students" :key="student.id" :value="student.id">
            {{ student.name }} · {{ student.class_name || '未填班级' }}
          </option>
        </select>
      </label>
      <label class="filter-select filter-date">
        <span>布置日期从</span>
        <input
          v-model="filters.date_from"
          type="date"
          class="filter-date-input"
          :class="{ 'is-invalid': Boolean(dateError) }"
          :max="filters.date_to || undefined"
          aria-label="布置日期从"
          :aria-invalid="dateError ? 'true' : undefined"
          @change="applyFilters"
        />
      </label>
      <label class="filter-select filter-date">
        <span>布置日期至</span>
        <input
          v-model="filters.date_to"
          type="date"
          class="filter-date-input"
          :class="{ 'is-invalid': Boolean(dateError) }"
          :min="filters.date_from || undefined"
          aria-label="布置日期至"
          :aria-invalid="dateError ? 'true' : undefined"
          @change="applyFilters"
        />
      </label>
      <button v-if="hasActiveFilters" class="btn btn-sm btn-ghost clear-btn" type="button" @click="clearFilters">
        <AppIcon name="close" :size="14" />
        清除筛选
      </button>
      <div v-if="dateError" class="form-alert form-alert-error filter-date-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>布置日期范围有误</strong>
          <p>{{ dateError }}</p>
        </div>
      </div>
      <div v-if="studentsError" class="form-alert form-alert-error filter-student-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>学生列表加载失败</strong>
          <p>{{ studentsError }}。学生筛选暂时不可用，仍可按关键词、状态或日期查询作业。</p>
          <button type="button" class="link-btn retry-link" :disabled="studentsLoading" @click="loadStudents(true)">
            {{ studentsLoading ? '正在重试…' : '重试加载学生' }}
          </button>
        </div>
      </div>
      <p v-else-if="studentsTruncated" class="filter-hint filter-student-hint">
        <AppIcon name="info" :size="14" />
        仅显示前 {{ students.length }} 名学生（共 {{ studentsTotal }} 人），更多学生请到“学生管理”查看。
      </p>
    </div>

    <div class="list-meta">
      <span v-if="loading && items.length === 0">正在加载作业…</span>
      <span v-else-if="total > 0">共 <strong>{{ total }}</strong> 份作业 · 第 {{ currentPage }} / {{ totalPages }} 页</span>
      <span v-else-if="!loadError">还没有作业记录</span>
    </div>

    <div v-if="loadError" class="card card-pad">
      <EmptyState icon="alert" title="作业列表加载失败" :description="loadError">
        <button class="btn btn-primary" type="button" @click="loadAssignments">
          <AppIcon name="refresh" :size="16" />
          重新加载
        </button>
      </EmptyState>
    </div>

    <div v-else class="card table-card">
      <div v-if="loading && items.length === 0" class="list-loading">
        <span class="spinner"></span>
        正在加载作业…
      </div>
      <EmptyState
        v-else-if="items.length === 0"
        icon="assignments"
        :title="hasActiveFilters ? '没有符合条件的作业' : '还没有作业'"
        :description="hasActiveFilters ? '换一个关键词或清空筛选条件再试试。' : '先完成一份盲文识别，再把识别页加入作业开始批改。'"
      >
        <button v-if="hasActiveFilters" class="btn btn-ghost" type="button" @click="clearFilters">清除筛选</button>
        <template v-else>
          <a class="btn btn-ghost" href="#/recognitions" @click.prevent="navigate('/recognitions')">查看识别记录</a>
          <button class="btn btn-primary" type="button" @click="openCreate">
            <AppIcon name="plus" :size="16" />
            新建作业
          </button>
        </template>
      </EmptyState>

      <div v-else class="table-wrap" :class="{ 'is-refreshing': loading }">
        <table class="data-table assignment-table">
          <thead>
            <tr>
              <th>作业</th>
              <th>学生</th>
              <th>布置 / 截止</th>
              <th>页面</th>
              <th>错点</th>
              <th>批改</th>
              <th class="th-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id" class="row-click" @click="openDetail(item.id)">
              <td>
                <div class="cell-strong">{{ item.title }}</div>
                <div class="cell-sub">#{{ item.id }} · {{ formatDateTime(item.created_at) }}</div>
              </td>
              <td>
                <div class="student-cell">
                  <span class="mini-avatar">{{ initialOf(item.student.name) }}</span>
                  <div>
                    <div class="cell-strong">{{ item.student.name }}</div>
                    <div class="cell-sub">
                      {{ item.student.class_name || '未填班级' }}
                      <template v-if="item.student.student_no"> · {{ item.student.student_no }}</template>
                    </div>
                  </div>
                </div>
              </td>
              <td>
                <div class="cell-strong">{{ formatDate(item.assigned_date) }}</div>
                <div class="cell-sub">{{ item.due_date ? `截止 ${formatDate(item.due_date)}` : '未设截止' }}</div>
              </td>
              <td>
                <span class="count-pill">
                  <AppIcon name="image" :size="14" />
                  {{ item.page_count }} 页
                </span>
              </td>
              <td>
                <span v-if="(item.error_count ?? 0) > 0" class="error-pill">
                  {{ item.error_count }} 处
                </span>
                <span v-else class="muted-dash">—</span>
              </td>
              <td>
                <div class="status-stack">
                  <span class="badge" :class="`badge-${gradingStatusTone(item.grading.grading_status)}`">
                    <span class="badge-dot"></span>
                    {{ gradingStatusLabel(item.grading.grading_status) }}
                  </span>
                  <div v-if="item.grading.grade" class="grade-line">
                    <span class="badge" :class="`badge-${gradeTone(item.grading.grade)}`">{{ item.grading.grade }}</span>
                    <small v-if="item.grading.score !== null">{{ formatScore(item.grading.score) }} 分</small>
                  </div>
                </div>
              </td>
              <td class="td-actions">
                <button class="btn btn-sm btn-primary" type="button" @click.stop="openDetail(item.id)">
                  查看批改
                  <AppIcon name="arrowRight" :size="14" />
                </button>
                <button class="icon-btn icon-danger" type="button" aria-label="删除作业" title="删除作业" @click.stop="askDelete(item)">
                  <AppIcon name="trash" :size="16" />
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="totalPages > 1" class="pagination">
        <button class="btn btn-sm btn-ghost" type="button" :disabled="currentPage <= 1 || loading" @click="goPage(-1)">
          <AppIcon name="back" :size="15" />
          上一页
        </button>
        <span>第 {{ currentPage }} / {{ totalPages }} 页</span>
        <button class="btn btn-sm btn-ghost" type="button" :disabled="currentPage >= totalPages || loading" @click="goPage(1)">
          下一页
          <AppIcon name="arrowRight" :size="15" />
        </button>
      </div>
    </div>

    <Modal :open="createOpen" title="新建作业" eyebrow="作业批改" width="720px" :close-on-backdrop="!saving" @close="closeCreate">
      <div class="form-stack">
        <div v-if="prefill" class="form-alert form-alert-info">
          <AppIcon name="info" :size="18" />
          <div>
            <strong>已带入识别记录 #{{ prefill.id }}</strong>
            <p>《{{ prefill.title }}》{{ prefill.student_name ? ` · ${prefill.student_name}` : ' · 未关联学生' }}。已自动加入作业页面，你可以继续添加其它识别页或调整顺序。</p>
          </div>
        </div>
        <div v-if="studentsError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>学生列表加载失败</strong>
            <p>{{ studentsError }}</p>
            <button type="button" class="link-btn retry-link" :disabled="studentsLoading" @click="loadStudents(true)">
              {{ studentsLoading ? '正在重试…' : '重试加载学生' }}
            </button>
          </div>
        </div>
        <div v-else-if="!studentsLoading && students.length === 0" class="form-alert form-alert-error">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>还没有学生档案</strong>
            <p>创建作业前需要先登记学生信息。<a class="inline-link" href="#/students" @click.prevent="closeCreate(); navigate('/students')">前往学生管理</a></p>
          </div>
        </div>

        <label class="field">
          <span>作业标题 <em>*</em></span>
          <input v-model="form.title" type="text" maxlength="120" placeholder="例如：第三单元盲文摸读练习" autocomplete="off" />
        </label>

        <div class="field-row">
          <label class="field">
            <span>学生 <em>*</em></span>
            <select v-model="form.student_id" :disabled="studentsLoading">
              <option value="" disabled>{{ studentsLoading ? '正在加载学生…' : '请选择学生' }}</option>
              <option v-for="student in students" :key="student.id" :value="student.id">
                {{ student.name }} · {{ student.class_name || '未填班级' }}{{ student.student_no ? ` · ${student.student_no}` : '' }}
              </option>
            </select>
            <small v-if="studentsLoading">正在加载学生列表…</small>
            <small v-else-if="studentsTruncated">
              仅显示前 {{ students.length }} 名学生（共 {{ studentsTotal }} 人），更多学生请到“学生管理”查看。
            </small>
          </label>
          <label class="field">
            <span>布置日期 <em>*</em></span>
            <input v-model="form.assigned_date" type="date" />
          </label>
        </div>

        <div class="field-row">
          <label class="field">
            <span>截止日期（可选）</span>
            <input v-model="form.due_date" type="date" :min="form.assigned_date" />
          </label>
          <label class="field">
            <span>备注（可选）</span>
            <input v-model="form.note" type="text" maxlength="2000" placeholder="例如：第 3 页需要重点关注" autocomplete="off" />
          </label>
        </div>

        <div class="field">
          <span>作业页面 <em>*</em></span>
          <PagePicker
            v-model="selectedIds"
            remote
            :catalog="recognitionCatalog"
            :known="known"
            :loading="recognitionsLoading"
            :error="recognitionsError"
            :total="recognitionTotal"
            :offset="recognitionOffset"
            :limit="RECOGNITION_PAGE_SIZE"
            :student-id="pickerStudentId"
            :disabled="saving"
            @search="onRecognitionSearch"
            @page="onRecognitionPage"
            @retry="retryRecognitionCatalog"
          />
          <small v-if="form.student_id !== ''">
            搜索与分页由服务端按当前条件加载，已选页面跨页、跨搜索保留；当前仅显示该学生或未关联学生的识别记录，切换学生会自动移除不匹配的已选页面。
          </small>
          <small v-else>搜索与分页由服务端加载，已选页面跨页保留；先选择学生可缩小可选范围，完成后还可到作业详情里调整页面。</small>
        </div>

        <div v-if="formError" class="form-alert form-alert-error">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>无法创建作业</strong>
            <p>{{ formError }}</p>
          </div>
        </div>
      </div>
      <template #footer>
        <button class="btn btn-ghost" type="button" :disabled="saving" @click="closeCreate">取消</button>
        <button class="btn btn-primary" type="button" :disabled="saving || students.length === 0" @click="submitCreate">
          <span v-if="saving" class="spinner spinner-sm spinner-light"></span>
          <AppIcon v-else name="check" :size="16" />
          {{ saving ? '正在创建…' : '创建作业' }}
        </button>
      </template>
    </Modal>

    <ConfirmModal
      :open="deleteTarget !== null"
      title="删除作业"
      :message="deleteTarget ? `确定删除作业「${deleteTarget.title}」吗？作业的批改与错点记录将一并删除，识别记录本身会保留。` : ''"
      confirm-text="删除作业"
      :busy="deleting"
      @close="deleteTarget = null"
      @confirm="confirmDelete"
    />
  </div>
</template>

<style scoped>
.filter-card {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 10px 14px;
  padding: 14px 16px;
  margin-bottom: 14px;
}

.filter-search {
  flex: 1 1 260px;
  min-width: 220px;
  background: #fffdf8;
}

.filter-select {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 140px;
}

.filter-select > span {
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0.02em;
  padding-left: 2px;
}

.filter-select .select-sm {
  min-width: 140px;
}

.filter-date {
  flex: 0 1 156px;
  min-width: 140px;
}

.filter-date-input {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  height: 42px;
  padding: 0 12px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink-2);
  font-size: 13px;
  transition: border-color 0.18s ease, box-shadow 0.18s ease;
}

.filter-date-input:hover {
  border-color: rgba(23, 38, 31, 0.34);
}

.filter-date-input:focus {
  outline: none;
  border-color: var(--green);
  box-shadow: 0 0 0 3px rgba(27, 77, 61, 0.1);
}

.filter-date-input.is-invalid {
  border-color: var(--danger);
}

.filter-date-error {
  flex: 1 1 100%;
  margin: 0;
}

.filter-student-error {
  flex: 1 1 100%;
  margin: 0;
}

.filter-student-error .link-btn,
.retry-link {
  margin-top: 4px;
  font-size: 12px;
}

.filter-student-hint {
  flex: 1 1 100%;
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--amber);
  font-size: 11.5px;
  line-height: 1.6;
}

.clear-btn {
  color: var(--muted);
}

.list-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--muted);
  font-size: 12px;
  margin: 0 2px 8px;
}

.list-meta strong {
  color: var(--ink);
  font-weight: 600;
}

.list-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 64px 16px;
  color: var(--muted);
  font-size: 13px;
}

.table-wrap.is-refreshing {
  opacity: 0.62;
  transition: opacity 0.16s ease;
}

.assignment-table th,
.assignment-table td {
  vertical-align: middle;
}

.assignment-table tbody tr.row-click {
  cursor: pointer;
}

.th-actions {
  text-align: right;
  white-space: nowrap;
}

.td-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  white-space: nowrap;
}

.td-actions .btn {
  gap: 4px;
}

.icon-danger {
  color: #a0503f;
}

.icon-danger:hover {
  background: var(--danger-soft);
  color: var(--danger);
}

.student-cell {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.mini-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  background: linear-gradient(145deg, #eef5ef, #dfece2);
  border: 1px solid rgba(27, 77, 61, 0.12);
  color: var(--green-deep);
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
}

.count-pill,
.error-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}

.count-pill {
  background: var(--green-soft);
  color: var(--green-deep);
}

.error-pill {
  background: var(--amber-soft);
  color: var(--amber);
}

.muted-dash {
  color: var(--faint);
}

.status-stack {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
}

.grade-line {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.grade-line small {
  color: var(--muted);
  font-size: 11px;
}

.pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 13px 16px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 12px;
}

.pagination .btn {
  gap: 4px;
}

.inline-link {
  color: var(--green-deep);
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 2px;
}

@media (max-width: 760px) {
  .filter-card {
    padding: 12px;
  }

  .filter-select {
    flex: 1 1 140px;
  }

  .filter-date {
    flex: 1 1 140px;
    min-width: 0;
  }

  .filter-date-input {
    min-height: 46px;
    font-size: 16px;
  }

  .filter-date-error {
    padding: 10px 12px;
  }

  .assignment-table th,
  .assignment-table td {
    padding: 10px 8px;
  }
}
</style>
