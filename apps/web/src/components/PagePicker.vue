<script setup lang="ts">
import { computed, ref } from 'vue'
import { formatDateTime } from '../util'
import AppIcon from './AppIcon.vue'

export interface PickerItem {
  id: number
  title: string
  student_id?: number | null
  student_name?: string
  created_at?: string
  review_status?: string
}

const props = withDefaults(
  defineProps<{
    modelValue: number[]
    catalog: PickerItem[]
    known?: Record<number, PickerItem>
    loading?: boolean
    disabled?: boolean
    /** 远程分页/搜索模式：catalog 只是当前页，父组件响应 search/page/retry 事件重新加载。 */
    remote?: boolean
    error?: string
    total?: number | null
    offset?: number
    limit?: number
    /** 仅显示该学生或未关联学生的识别记录；为 null / undefined 时显示全部。 */
    studentId?: number | null
  }>(),
  {
    known: () => ({}),
    loading: false,
    disabled: false,
    remote: false,
    error: '',
    total: null,
    offset: 0,
    limit: 50,
    studentId: null,
  },
)

const emit = defineEmits<{
  (event: 'update:modelValue', value: number[]): void
  (event: 'search', keyword: string): void
  (event: 'page', delta: number): void
  (event: 'retry'): void
}>()

const keyword = ref('')

const itemMap = computed<Record<number, PickerItem>>(() => {
  const map: Record<number, PickerItem> = {}
  for (const item of props.catalog) map[item.id] = item
  for (const [key, item] of Object.entries(props.known || {})) map[Number(key)] = item
  return map
})

const selectedItems = computed<PickerItem[]>(() =>
  props.modelValue.map((id) => itemMap.value[id] || { id, title: `识别记录 #${id}`, student_name: '未关联学生' }),
)

const hasStudentFilter = computed(() => props.studentId !== null && props.studentId !== undefined)
const studentFilterValue = computed<number | null>(() => {
  if (!hasStudentFilter.value) return null
  const sid = Number(props.studentId)
  return Number.isFinite(sid) ? sid : null
})

function matchesStudent(item: PickerItem): boolean {
  const sid = studentFilterValue.value
  if (sid === null) return true
  if (item.student_id === null || item.student_id === undefined) return true
  return item.student_id === sid
}

const visibleCatalog = computed<PickerItem[]>(() => props.catalog.filter(matchesStudent))

const pageSize = computed(() =>
  Number.isFinite(props.limit) && props.limit > 0 ? Math.floor(props.limit) : 50,
)
const currentOffset = computed(() =>
  Number.isFinite(props.offset) ? Math.max(0, Math.floor(props.offset)) : 0,
)
const serverTotal = computed(() => {
  if (typeof props.total === 'number' && Number.isFinite(props.total) && props.total >= 0) {
    return Math.floor(props.total)
  }
  return props.catalog.length
})
const totalPages = computed(() => Math.max(1, Math.ceil(serverTotal.value / pageSize.value)))
const currentPage = computed(() =>
  Math.min(totalPages.value, Math.floor(currentOffset.value / pageSize.value) + 1),
)
const displayTotal = computed(() => (props.remote ? serverTotal.value : visibleCatalog.value.length))
const showPager = computed(
  () => props.remote && !props.loading && !props.error && (serverTotal.value > pageSize.value || currentOffset.value > 0),
)
const headerTotalText = computed(() => {
  const base = `共 ${displayTotal.value} 份已完成识别`
  if (props.remote && hasStudentFilter.value) return `${base}（仅显示该学生或未关联学生的记录）`
  return base
})

const availableItems = computed<PickerItem[]>(() => {
  const query = keyword.value.trim().toLowerCase()
  return visibleCatalog.value.filter((item) => {
    if (props.modelValue.includes(item.id)) return false
    // 远程模式的关键词由服务端筛选，不能再按当前页字段二次过滤，否则会误删服务端匹配项。
    if (props.remote) return true
    if (!query) return true
    return `${item.title} ${item.student_name || ''} ${item.id}`.toLowerCase().includes(query)
  })
})

const emptyMessage = computed<string>(() => {
  const trimmed = keyword.value.trim()
  if (props.remote && props.catalog.length === 0 && trimmed) {
    return '没有匹配的识别记录，换个关键词试试。'
  }
  if (props.catalog.length === 0) {
    if (hasStudentFilter.value) return '当前页没有该学生或未关联学生的识别记录，请翻页或更换关键词。'
    return '还没有已完成的识别记录。请先到“盲文识别”上传并完成一份作业。'
  }
  if (visibleCatalog.value.length === 0) {
    return '当前页没有该学生或未关联学生的识别记录，请翻页或更换关键词。'
  }
  if (trimmed) return '没有匹配的识别记录，换个关键词试试。'
  if (hasStudentFilter.value) return '当前页没有该学生或未关联学生的识别记录，请翻页或更换关键词。'
  return '所有可用的识别记录都已添加到作业中。'
})

function update(ids: number[]) {
  emit('update:modelValue', ids)
}

function add(id: number) {
  if (props.disabled || props.modelValue.includes(id)) return
  update([...props.modelValue, id])
}

function remove(index: number) {
  if (props.disabled) return
  const next = [...props.modelValue]
  next.splice(index, 1)
  update(next)
}

function move(index: number, delta: number) {
  if (props.disabled) return
  const target = index + delta
  if (target < 0 || target >= props.modelValue.length) return
  const next = [...props.modelValue]
  const [item] = next.splice(index, 1)
  if (item === undefined) return
  next.splice(target, 0, item)
  update(next)
}

function onKeywordInput(): void {
  if (props.remote) emit('search', keyword.value)
}

function goPage(delta: number): void {
  if (!showPager.value || props.disabled || props.loading) return
  const next = currentOffset.value + delta * pageSize.value
  if (next < 0 || next >= serverTotal.value) return
  emit('page', delta)
}

function retry(): void {
  if (props.loading) return
  emit('retry')
}
</script>

<template>
  <div class="page-picker">
    <div class="picker-block">
      <div class="picker-head">
        <strong><AppIcon name="assignments" :size="15" /> 已选页面</strong>
        <span>{{ modelValue.length }} 页 · 按下方顺序展示与导出</span>
      </div>
      <div v-if="selectedItems.length === 0" class="picker-empty">
        还没有选择识别页。请从下方“可添加的识别记录”中添加，至少需要 1 页。
      </div>
      <ol v-else class="selected-list">
        <li v-for="(item, index) in selectedItems" :key="item.id">
          <span class="order-no">{{ index + 1 }}</span>
          <div class="sel-main">
            <strong>{{ item.title }}</strong>
            <small>
              #{{ item.id }} · {{ item.student_name || '未关联学生' }}
              <template v-if="item.review_status"> · {{ item.review_status === 'reviewed' ? '已人工校对' : '待人工校对' }}</template>
            </small>
          </div>
          <div class="sel-actions">
            <button
              type="button"
              class="order-btn"
              :disabled="disabled || index === 0"
              :aria-label="`第 ${index + 1} 页上移`"
              @click="move(index, -1)"
            >
              ↑
            </button>
            <button
              type="button"
              class="order-btn"
              :disabled="disabled || index === modelValue.length - 1"
              :aria-label="`第 ${index + 1} 页下移`"
              @click="move(index, 1)"
            >
              ↓
            </button>
            <button
              type="button"
              class="remove-btn"
              :disabled="disabled"
              :aria-label="`移除第 ${index + 1} 页`"
              @click="remove(index)"
            >
              <AppIcon name="trash" :size="15" />
            </button>
          </div>
        </li>
      </ol>
    </div>

    <div class="picker-block">
      <div class="picker-head">
        <strong><AppIcon name="scan" :size="15" /> 可添加的识别记录</strong>
        <span>{{ headerTotalText }}</span>
      </div>
      <div class="search-box picker-search">
        <AppIcon name="search" :size="15" />
        <input
          v-model="keyword"
          type="search"
          placeholder="搜索标题、学生或编号…"
          aria-label="搜索可添加的识别记录"
          @input="onKeywordInput"
        />
      </div>
      <div v-if="loading" class="picker-loading">
        <span class="spinner spinner-sm"></span>
        正在加载识别记录…
      </div>
      <div v-else-if="error" class="picker-error" role="alert">
        <span class="picker-error-icon"><AppIcon name="alert" :size="16" /></span>
        <div class="picker-error-main">
          <strong>识别记录加载失败</strong>
          <p>{{ error }}</p>
        </div>
        <button type="button" class="btn btn-sm btn-ghost picker-retry" :disabled="loading || disabled" @click="retry">
          <AppIcon name="refresh" :size="14" />
          重试
        </button>
      </div>
      <div v-else-if="availableItems.length === 0" class="picker-empty">
        {{ emptyMessage }}
      </div>
      <div v-else class="available-list">
        <button
          v-for="item in availableItems"
          :key="item.id"
          type="button"
          class="avail-item"
          :disabled="disabled"
          @click="add(item.id)"
        >
          <div class="avail-main">
            <strong>{{ item.title }}</strong>
            <small>
              #{{ item.id }} · {{ item.student_name || '未关联学生' }}
              <template v-if="item.created_at"> · {{ formatDateTime(item.created_at) }}</template>
            </small>
          </div>
          <span class="avail-add">
            <AppIcon name="plus" :size="14" />
            添加
          </span>
        </button>
      </div>
      <div v-if="showPager" class="picker-pager">
        <button
          type="button"
          class="btn btn-sm btn-ghost"
          :disabled="disabled || loading || currentPage <= 1"
          @click="goPage(-1)"
        >
          <AppIcon name="back" :size="14" />
          上一页
        </button>
        <span>第 {{ currentPage }} / {{ totalPages }} 页 · 每页 {{ pageSize }} 条</span>
        <button
          type="button"
          class="btn btn-sm btn-ghost"
          :disabled="disabled || loading || currentPage >= totalPages"
          @click="goPage(1)"
        >
          下一页
          <AppIcon name="arrowRight" :size="14" />
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-picker {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.picker-block {
  border-radius: 13px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  padding: 12px;
}

.picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-bottom: 9px;
}

.picker-head strong {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 600;
}

.picker-head strong .app-icon {
  color: var(--gold-deep);
}

.picker-head > span {
  color: var(--muted);
  font-size: 11px;
}

.picker-empty {
  padding: 16px 10px;
  border-radius: 10px;
  border: 1px dashed var(--line-strong);
  background: rgba(255, 253, 248, 0.65);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  text-align: center;
}

.picker-error {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid rgba(176, 68, 54, 0.25);
  background: var(--red-soft);
  color: #9c3b2e;
  font-size: 12px;
  line-height: 1.6;
}

.picker-error-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.picker-error-main {
  flex: 1;
  min-width: 0;
}

.picker-error-main strong {
  display: block;
  font-size: 12px;
}

.picker-error-main p {
  margin: 2px 0 0;
  word-break: break-word;
}

.picker-retry {
  flex-shrink: 0;
  gap: 4px;
}

.picker-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 11px;
}

.picker-pager .btn {
  gap: 4px;
}

.selected-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 216px;
  overflow-y: auto;
  scrollbar-width: thin;
}

.selected-list li {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: #fffdf8;
}

.order-no {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 7px;
  background: var(--green-deep);
  color: #fffaf0;
  font-size: 10.5px;
  font-weight: 600;
  flex-shrink: 0;
}

.sel-main {
  flex: 1;
  min-width: 0;
}

.sel-main strong {
  display: block;
  color: var(--ink);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sel-main small {
  display: block;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sel-actions {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex-shrink: 0;
}

.order-btn,
.remove-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 27px;
  height: 27px;
  border-radius: 7px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  color: var(--ink-soft);
  font-size: 12px;
  cursor: pointer;
  line-height: 1;
}

.order-btn:hover:not(:disabled) {
  border-color: var(--green);
  color: var(--green-deep);
}

.remove-btn {
  color: #a0503f;
}

.remove-btn:hover:not(:disabled) {
  background: var(--red-soft);
  border-color: rgba(176, 68, 54, 0.25);
  color: #9c3b2e;
}

.order-btn:disabled,
.remove-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.picker-search {
  margin-bottom: 8px;
  background: #fffdf8;
}

.picker-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 18px 10px;
  color: var(--muted);
  font-size: 12px;
}

.available-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  max-height: 190px;
  overflow-y: auto;
  scrollbar-width: thin;
  padding-right: 2px;
}

.avail-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  text-align: left;
  padding: 7px 9px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: #fffdf8;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease;
}

.avail-item:hover:not(:disabled) {
  border-color: rgba(27, 77, 61, 0.35);
  background: #fff;
}

.avail-main {
  min-width: 0;
  flex: 1;
}

.avail-main strong {
  display: block;
  color: var(--ink);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.avail-main small {
  display: block;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.avail-add {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 4px 8px;
  border-radius: 7px;
  background: var(--green-soft);
  color: var(--green-deep);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
}

.avail-item:hover:not(:disabled) .avail-add {
  background: var(--green);
  color: #fffaf0;
}
</style>
