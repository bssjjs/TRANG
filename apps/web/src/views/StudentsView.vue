<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import { isAdmin } from '../auth'
import AppIcon from '../components/AppIcon.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import EmptyState from '../components/EmptyState.vue'
import Modal from '../components/Modal.vue'
import type { Page, Student } from '../types'
import { toast } from '../ui'
import { debounce, formatDateTime, initialOf } from '../util'

const PAGE_SIZE = 20
const NAME_MAX = 50
const CLASS_MAX = 50
const STUDENT_NO_MAX = 50
const NOTE_MAX = 500

const admin = computed(() => isAdmin())

const loading = ref(true)
const loadError = ref('')
const loadErrorHint = ref('')
const items = ref<Student[]>([])
const total = ref(0)
const offset = ref(0)

const filters = reactive({
  q: '',
  class_name: '',
  created_from: '',
  created_to: '',
})
const classOptions = ref<string[]>([])

const formOpen = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const formError = ref('')
const formErrorHint = ref('')
const form = reactive({
  name: '',
  class_name: '',
  student_no: '',
  note: '',
})

const deleteTarget = ref<Student | null>(null)
const deleting = ref(false)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const currentPage = computed(() => Math.floor(offset.value / PAGE_SIZE) + 1)
const hasActiveFilters = computed(() =>
  Boolean(filters.q.trim() || filters.class_name || filters.created_from || filters.created_to),
)
const isEditing = computed(() => editingId.value !== null)
const loadErrorDescription = computed(() =>
  loadErrorHint.value ? `${loadError.value}（${loadErrorHint.value}）` : loadError.value,
)
const deleteMessage = computed(() => {
  const target = deleteTarget.value
  if (!target) return ''
  const label = target.class_name ? `${target.name}（${target.class_name}）` : target.name
  return `确定删除学生「${label}」吗？删除后无法恢复；如果该学生已有作业或批改记录，系统会拒绝删除并保留档案。`
})

function charLength(value: string): number {
  return Array.from(value).length
}

function errorText(error: unknown): string {
  const message = errorMessage(error)
  const hint = errorHint(error)
  return hint ? `${message}（${hint}）` : message
}

function buildQuery(): string {
  const params = new URLSearchParams()
  params.set('limit', String(PAGE_SIZE))
  params.set('offset', String(offset.value))
  const keyword = filters.q.trim()
  if (keyword) params.set('q', keyword)
  if (filters.class_name) params.set('class_name', filters.class_name)
  if (filters.created_from) params.set('created_from', filters.created_from)
  if (filters.created_to) params.set('created_to', filters.created_to)
  return params.toString()
}

function mergeClassOptions(extra: string[] = []): void {
  const names = new Set<string>(classOptions.value)
  for (const value of extra) {
    if (value) names.add(value)
  }
  if (filters.class_name) names.add(filters.class_name)
  classOptions.value = Array.from(names).sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'))
}

let loadSeq = 0

async function loadStudents(): Promise<void> {
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  loadErrorHint.value = ''
  try {
    const result = await api.get<Page<Student>>(`/students?${buildQuery()}`)
    if (seq !== loadSeq) return
    items.value = result.items
    total.value = typeof result.total === 'number' ? result.total : result.items.length
    if (total.value > 0 && offset.value >= total.value && result.items.length === 0) {
      offset.value = Math.max(0, Math.floor((total.value - 1) / PAGE_SIZE) * PAGE_SIZE)
      await loadStudents()
      return
    }
    mergeClassOptions(result.items.map((student) => student.class_name))
  } catch (error) {
    if (seq !== loadSeq) return
    items.value = []
    total.value = 0
    loadError.value = errorMessage(error)
    loadErrorHint.value = errorHint(error)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

let optionsLoading = false

async function loadClassOptions(): Promise<void> {
  if (optionsLoading) return
  optionsLoading = true
  try {
    // 后端没有独立的班级列表接口，最多扫描 5 页（2500 名学生）汇总班级选项
    const limit = 500
    let nextOffset = 0
    const names: string[] = []
    for (let page = 0; page < 5; page += 1) {
      const result = await api.get<Page<Student>>(`/students?limit=${limit}&offset=${nextOffset}`)
      for (const student of result.items) {
        if (student.class_name) names.push(student.class_name)
      }
      nextOffset += result.items.length
      if (result.items.length === 0 || nextOffset >= result.total) break
    }
    mergeClassOptions(names)
  } catch {
    /* 班级选项加载失败不影响搜索与列表；筛选仍会保留已选值 */
  } finally {
    optionsLoading = false
  }
}

const debouncedSearch = debounce(() => {
  offset.value = 0
  void loadStudents()
}, 280)

function onSearchInput(): void {
  debouncedSearch()
}

function applyFilters(): void {
  offset.value = 0
  void loadStudents()
}

function clearFilters(): void {
  filters.q = ''
  filters.class_name = ''
  filters.created_from = ''
  filters.created_to = ''
  offset.value = 0
  void loadStudents()
}

async function refreshAll(): Promise<void> {
  await Promise.all([loadStudents(), loadClassOptions()])
}

function goPage(delta: number): void {
  const next = offset.value + delta * PAGE_SIZE
  if (next < 0 || next >= total.value) return
  offset.value = next
  void loadStudents()
}

function resetForm(): void {
  form.name = ''
  form.class_name = filters.class_name || ''
  form.student_no = ''
  form.note = ''
  formError.value = ''
  formErrorHint.value = ''
}

function openCreate(): void {
  if (!admin.value) return
  editingId.value = null
  resetForm()
  formOpen.value = true
}

function openEdit(student: Student): void {
  if (!admin.value) return
  editingId.value = student.id
  form.name = student.name
  form.class_name = student.class_name || ''
  form.student_no = student.student_no || ''
  form.note = student.note || ''
  formError.value = ''
  formErrorHint.value = ''
  formOpen.value = true
}

function closeForm(): void {
  if (saving.value) return
  formOpen.value = false
}

function validateForm(): string {
  const name = form.name.trim()
  if (!name) return '请填写学生姓名。'
  if (charLength(name) > NAME_MAX) return `学生姓名不能超过 ${NAME_MAX} 个字符。`
  if (charLength(form.class_name.trim()) > CLASS_MAX) return `班级不能超过 ${CLASS_MAX} 个字符。`
  if (charLength(form.student_no.trim()) > STUDENT_NO_MAX) return `学号不能超过 ${STUDENT_NO_MAX} 个字符。`
  if (charLength(form.note.trim()) > NOTE_MAX) return `备注不能超过 ${NOTE_MAX} 个字符。`
  return ''
}

function matchesCurrentFilters(student: Student): boolean {
  if (filters.class_name && student.class_name !== filters.class_name) return false
  if (filters.created_from || filters.created_to) {
    const createdKey = localDateKey(student.created_at || new Date().toISOString())
    if (filters.created_from && createdKey < filters.created_from) return false
    if (filters.created_to && createdKey > filters.created_to) return false
  }
  const keyword = filters.q.trim().toLowerCase()
  if (!keyword) return true
  return [student.name, student.student_no, student.class_name, student.note || ''].some((value) =>
    value.toLowerCase().includes(keyword),
  )
}

function localDateKey(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

async function submitForm(): Promise<void> {
  if (saving.value || !admin.value) return
  formError.value = ''
  formErrorHint.value = ''
  const invalid = validateForm()
  if (invalid) {
    formError.value = invalid
    return
  }
  const payload = {
    name: form.name.trim(),
    class_name: form.class_name.trim(),
    student_no: form.student_no.trim(),
    note: form.note.trim(),
  }
  const wasEditing = editingId.value !== null
  saving.value = true
  try {
    if (editingId.value === null) {
      const created = await api.post<Student>('/students', payload)
      if (hasActiveFilters.value && !matchesCurrentFilters(created)) {
        filters.q = ''
        filters.class_name = ''
        filters.created_from = ''
        filters.created_to = ''
        offset.value = 0
        toast('学生已添加，已清除筛选以便查看', 'success')
      } else {
        toast('学生已添加', 'success')
      }
    } else {
      await api.patch<Student>(`/students/${editingId.value}`, payload)
      toast('学生资料已更新', 'success')
    }
    formOpen.value = false
    await loadStudents()
    void loadClassOptions()
  } catch (error) {
    formError.value = errorMessage(error)
    formErrorHint.value = errorHint(error)
    // 记录已被删除时保持弹窗展示错误，同时刷新列表，避免继续编辑不存在的学生
    if (wasEditing && typeof error === 'object' && error !== null && 'status' in error && (error as { status?: number }).status === 404) {
      void loadStudents()
    }
  } finally {
    saving.value = false
  }
}

function askDelete(student: Student): void {
  if (!admin.value) return
  deleteTarget.value = student
}

function closeDelete(): void {
  if (deleting.value) return
  deleteTarget.value = null
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleting.value || !admin.value) return
  deleting.value = true
  try {
    await api.delete<{ deleted: boolean; id: number }>(`/students/${target.id}`)
    deleteTarget.value = null
    if (items.value.length === 1 && offset.value > 0) {
      offset.value = Math.max(0, offset.value - PAGE_SIZE)
    }
    toast(`已删除学生「${target.name}」`, 'success')
    await Promise.all([loadStudents(), loadClassOptions()])
  } catch (error) {
    deleteTarget.value = null
    toast(`删除失败：${errorText(error)}`, 'error', 6000)
  } finally {
    deleting.value = false
  }
}

watch(admin, (value) => {
  if (!value) {
    formOpen.value = false
    deleteTarget.value = null
  }
})

onMounted(() => {
  void loadStudents()
  void loadClassOptions()
})
</script>

<template>
  <div class="page students-page">
    <div class="page-head">
      <div class="page-head-main">
        <p class="eyebrow">学生档案</p>
        <h1 class="page-title">学生管理，<em>让每份作业都有归处</em></h1>
        <p class="page-desc">
          学生仅作为作业与批改记录中的归属信息，不登录系统。这里维护姓名、班级、学号与备注；布置作业、批改与统计都会引用这份档案。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" :disabled="loading" @click="refreshAll">
          <AppIcon name="refresh" :size="16" />
          刷新
        </button>
        <button v-if="admin" class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="17" />
          新增学生
        </button>
      </div>
    </div>

    <div v-if="!admin" class="readonly-note">
      <span class="readonly-icon">
        <AppIcon name="lock" :size="16" />
      </span>
      <div>
        <strong>教师只读视图</strong>
        <p>你可以查看、搜索学生档案；新增、编辑与删除学生仅管理员可操作。如需更正学生信息，请联系管理员处理。</p>
      </div>
    </div>

    <div class="card filter-card">
      <div class="search-box filter-search">
        <AppIcon name="search" :size="16" />
        <input
          v-model="filters.q"
          type="search"
          placeholder="搜索姓名、学号、班级或备注…"
          aria-label="搜索学生"
          @input="onSearchInput"
        />
      </div>
      <label class="filter-select">
        <span>班级</span>
        <select v-model="filters.class_name" class="select-sm" aria-label="按班级筛选" @change="applyFilters">
          <option value="">全部班级</option>
          <option v-for="name in classOptions" :key="name" :value="name">{{ name }}</option>
        </select>
      </label>
      <label class="filter-date">
        <span>建档开始</span>
        <input
          v-model="filters.created_from"
          type="date"
          :max="filters.created_to || undefined"
          aria-label="建档开始日期"
          @change="applyFilters"
        />
      </label>
      <label class="filter-date">
        <span>建档结束</span>
        <input
          v-model="filters.created_to"
          type="date"
          :min="filters.created_from || undefined"
          aria-label="建档结束日期"
          @change="applyFilters"
        />
      </label>
      <button v-if="hasActiveFilters" class="btn btn-sm btn-ghost clear-btn" type="button" @click="clearFilters">
        <AppIcon name="close" :size="14" />
        清除筛选
      </button>
    </div>

    <div class="list-meta">
      <span v-if="loading && items.length === 0">正在加载学生档案…</span>
      <span v-else-if="loadError">学生档案暂时无法加载</span>
      <span v-else-if="total > 0">
        共 <strong>{{ total }}</strong> 名学生 · 第 {{ currentPage }} / {{ totalPages }} 页
      </span>
      <span v-else-if="hasActiveFilters">没有符合条件的学生</span>
      <span v-else>还没有学生档案</span>
      <span v-if="total > 0 && !loadError" class="list-meta-range">
        当前显示第 {{ offset + 1 }}–{{ Math.min(offset + items.length, total) }} 条
      </span>
    </div>

    <div v-if="loadError" class="card card-pad">
      <EmptyState icon="alert" title="学生列表加载失败" :description="loadErrorDescription">
        <button class="btn btn-primary" type="button" @click="loadStudents">
          <AppIcon name="refresh" :size="16" />
          重新加载
        </button>
      </EmptyState>
    </div>

    <div v-else class="card table-card">
      <div v-if="loading && items.length === 0" class="list-loading">
        <span class="spinner"></span>
        正在加载学生档案…
      </div>

      <EmptyState
        v-else-if="items.length === 0"
        icon="students"
        :title="hasActiveFilters ? '没有符合条件的学生' : '还没有学生档案'"
        :description="
          hasActiveFilters
            ? '换一个关键词或班级筛选试试，也可以清空筛选查看全部学生。'
            : admin
              ? '先登记学生姓名和班级，布置作业时就能直接选择。学生只作为作业记录字段，不会获得登录账号。'
              : '管理员尚未登记学生档案，请联系管理员添加后再来查看。'
        "
      >
        <template v-if="hasActiveFilters">
          <button class="btn btn-ghost" type="button" @click="clearFilters">清除筛选</button>
          <button v-if="admin" class="btn btn-primary" type="button" @click="openCreate">
            <AppIcon name="plus" :size="16" />
            新增学生
          </button>
        </template>
        <button v-else-if="admin" class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="16" />
          新增学生
        </button>
      </EmptyState>

      <div v-else class="table-wrap" :class="{ 'is-refreshing': loading }">
        <table class="data-table student-table" :class="{ 'is-readonly': !admin }">
          <thead>
            <tr>
              <th>学生</th>
              <th>班级</th>
              <th>学号</th>
              <th>备注</th>
              <th>更新时间</th>
              <th v-if="admin" class="th-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="student in items" :key="student.id">
              <td>
                <div class="student-cell">
                  <span class="mini-avatar">{{ initialOf(student.name) }}</span>
                  <div class="student-cell-text">
                    <div class="cell-strong">{{ student.name }}</div>
                    <div class="cell-sub">档案 #{{ student.id }}</div>
                  </div>
                </div>
              </td>
              <td>
                <span v-if="student.class_name" class="class-pill">{{ student.class_name }}</span>
                <span v-else class="muted-dash">未填班级</span>
              </td>
              <td>
                <span v-if="student.student_no" class="mono-no">{{ student.student_no }}</span>
                <span v-else class="muted-dash">—</span>
              </td>
              <td>
                <div v-if="student.note" class="note-cell" :title="student.note">{{ student.note }}</div>
                <span v-else class="muted-dash">—</span>
              </td>
              <td>
                <div class="cell-strong time-main">{{ formatDateTime(student.updated_at || student.created_at) }}</div>
                <div v-if="student.created_at" class="cell-sub">创建于 {{ formatDateTime(student.created_at) }}</div>
              </td>
              <td v-if="admin" class="td-actions">
                <button class="btn btn-sm btn-soft" type="button" :aria-label="`编辑学生 ${student.name}`" @click="openEdit(student)">
                  <AppIcon name="edit" :size="14" />
                  编辑
                </button>
                <button
                  class="btn btn-sm btn-ghost icon-danger"
                  type="button"
                  :aria-label="`删除学生 ${student.name}`"
                  title="删除学生"
                  @click="askDelete(student)"
                >
                  <AppIcon name="trash" :size="14" />
                  删除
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

    <Modal
      :open="formOpen"
      :title="isEditing ? '编辑学生' : '新增学生'"
      eyebrow="学生档案"
      width="620px"
      :close-on-backdrop="!saving"
      @close="closeForm"
    >
      <form class="form-stack" novalidate @submit.prevent="submitForm">
        <p class="form-note">
          <AppIcon name="info" :size="16" />
          <span>学生只作为作业记录字段，不会获得登录账号；如需登录系统，请由管理员在「账号管理」中创建教师或管理员账号。</span>
        </p>

        <label class="field">
          <span>姓名 <em>*</em></span>
          <input
            v-model="form.name"
            type="text"
            :maxlength="NAME_MAX"
            placeholder="例如：李小明"
            autocomplete="off"
            :disabled="saving"
          />
          <small>同一班级内不能有同名学生；如学生已存在，请直接选择已有档案。</small>
        </label>

        <div class="field-row">
          <label class="field">
            <span>班级（可选）</span>
            <input
              v-model="form.class_name"
              type="text"
              :maxlength="CLASS_MAX"
              placeholder="例如：三年级二班"
              autocomplete="off"
              :disabled="saving"
            />
          </label>
          <label class="field">
            <span>学号（可选）</span>
            <input
              v-model="form.student_no"
              type="text"
              :maxlength="STUDENT_NO_MAX"
              placeholder="例如：20250301"
              autocomplete="off"
              :disabled="saving"
            />
          </label>
        </div>

        <label class="field">
          <span>备注（可选）</span>
          <textarea
            v-model="form.note"
            rows="3"
            :maxlength="NOTE_MAX"
            placeholder="例如：低视力，需要大字号试卷；或家长联系方式等。"
            :disabled="saving"
          ></textarea>
          <small class="char-count">{{ charLength(form.note) }} / {{ NOTE_MAX }}</small>
        </label>

        <div v-if="formError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>{{ isEditing ? '无法保存修改' : '无法添加学生' }}</strong>
            <p>{{ formError }}</p>
            <p v-if="formErrorHint" class="form-hint">{{ formErrorHint }}</p>
          </div>
        </div>

        <button class="visually-hidden" type="submit" tabindex="-1" aria-hidden="true">保存</button>
      </form>
      <template #footer>
        <button class="btn btn-ghost" type="button" :disabled="saving" @click="closeForm">取消</button>
        <button class="btn btn-primary" type="button" :disabled="saving" @click="submitForm">
          <span v-if="saving" class="spinner spinner-sm spinner-light"></span>
          <AppIcon v-else :name="isEditing ? 'check' : 'plus'" :size="16" />
          {{ saving ? '正在保存…' : isEditing ? '保存修改' : '添加学生' }}
        </button>
      </template>
    </Modal>

    <ConfirmModal
      :open="deleteTarget !== null"
      title="删除学生"
      :message="deleteMessage"
      confirm-text="删除学生"
      :busy="deleting"
      @close="closeDelete"
      @confirm="confirmDelete"
    />
  </div>
</template>

<style scoped>
.readonly-note {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 13px 16px;
  margin-bottom: 14px;
  border-radius: 14px;
  background: var(--blue-soft);
  border: 1px solid rgba(57, 106, 119, 0.16);
  color: #2f5b66;
  font-size: 12.5px;
  line-height: 1.75;
}

.readonly-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.62);
  color: var(--blue);
  flex-shrink: 0;
  margin-top: 1px;
}

.readonly-note strong {
  display: block;
  color: #234a54;
  font-size: 13px;
}

.readonly-note p {
  margin: 1px 0 0;
}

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
  min-width: 150px;
}

.filter-select > span {
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0.02em;
  padding-left: 2px;
}

.filter-select .select-sm {
  min-width: 150px;
}

.filter-date {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 150px;
}

.filter-date > span {
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0.02em;
  padding-left: 2px;
}

.filter-date input {
  height: 42px;
  max-width: 100%;
  padding: 0 14px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: var(--surface);
  font-family: inherit;
  font-size: 13px;
  color: var(--ink-2);
}

.filter-date input:focus {
  outline: none;
  border-color: var(--green);
  box-shadow: 0 0 0 3px rgba(27, 77, 61, 0.1);
}

.clear-btn {
  color: var(--muted);
}

.list-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  color: var(--muted);
  font-size: 12px;
  margin: 0 2px 8px;
}

.list-meta strong {
  color: var(--ink);
  font-weight: 600;
}

.list-meta-range {
  color: var(--faint);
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

.student-table {
  min-width: 900px;
}

.student-table.is-readonly {
  min-width: 720px;
}

.student-table th,
.student-table td {
  vertical-align: middle;
}

.student-cell {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.student-cell-text {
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

.class-pill {
  display: inline-flex;
  align-items: center;
  max-width: 180px;
  padding: 3px 9px;
  border-radius: 8px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--ink-2);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.6;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.mono-no {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12.5px;
  color: var(--ink-2);
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.note-cell {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  max-width: 250px;
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.65;
  word-break: break-word;
  white-space: pre-wrap;
}

.time-main {
  white-space: nowrap;
  font-size: 12.5px;
}

.muted-dash {
  color: var(--faint);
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

.form-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0;
  padding: 10px 12px;
  border-radius: 11px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.form-note .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--green);
}

.char-count {
  align-self: flex-end;
  margin-top: -2px;
  color: var(--faint);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.form-hint {
  margin-top: 3px;
  opacity: 0.9;
}

.visually-hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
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
  }

  .student-table th,
  .student-table td {
    padding: 10px 8px;
  }

  .list-meta-range {
    display: none;
  }
}
</style>
