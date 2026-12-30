<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ApiError, api, errorHint, errorMessage } from '../api'
import { isAdmin } from '../auth'
import { navigate, route } from '../router'
import { toast } from '../ui'
import { formatDateTime } from '../util'
import type { ReferenceEntry, Textbook } from '../types'
import AppIcon from '../components/AppIcon.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import EmptyState from '../components/EmptyState.vue'
import Modal from '../components/Modal.vue'

type PageTab = 'library' | 'reference'
type FormMode = 'create' | 'edit'

interface TextbookListPayload {
  items: Textbook[]
  total: number
}

interface ReferencePayload {
  items: ReferenceEntry[]
  total: number
}

interface FavoritePayload {
  textbook_id: number
  favorite: boolean
}

interface DeletePayload {
  deleted: boolean
  id: number
}

interface TextbookPayload {
  title: string
  description: string
  source: string
  content: string
  is_active: boolean
}

interface ReferenceRow extends ReferenceEntry {
  pattern: boolean[]
  hasPattern: boolean
}

const TITLE_MAX = 120
const DESCRIPTION_MAX = 500
const SOURCE_MAX = 200
const CONTENT_MAX = 20000
const LIBRARY_PAGE_SIZE = 12
const REF_PAGE_SIZE = 20
const SEARCH_DEBOUNCE_MS = 280
// 盲符 2×3 点位顺序：左列 1、2、3，右列 4、5、6（点号 1..6 对应 mask 的 bit 0..5）
const BRAILLE_LAYOUT = [1, 4, 2, 5, 3, 6] as const
const REFERENCE_CATEGORY_ORDER = ['声母', '韵母', '声调', '标点', '数字', '标记', '缩写']

const activeTab = ref<PageTab>('library')
const isAdminUser = computed(() => isAdmin())

function formatError(error: unknown): string {
  const message = errorMessage(error)
  const hint = errorHint(error)
  return hint ? `${message}（${hint}）` : message
}

function textbookSource(book: Textbook): string {
  return book.source?.trim() || '来源未记录'
}

function textbookSourceLabel(book: Textbook): string {
  const source = book.source?.trim()
  return source ? `来源：${source}` : '来源未记录'
}

/* ------------------------------------------------------------------ */
/* 教材库                                                              */
/* ------------------------------------------------------------------ */

const filters = reactive({
  q: '',
  favorite_only: false,
  include_inactive: false,
})

const items = ref<Textbook[]>([])
const libraryTotal = ref(0)
const libraryLoaded = ref(false)
const libraryLoading = ref(false)
const libraryRefreshing = ref(false)
const libraryError = ref('')
const libraryErrorHint = ref('')
const libraryLimit = ref(LIBRARY_PAGE_SIZE)
const highlightId = ref<number | null>(null)
const pendingScrollId = ref<number | null>(null)
const favoritePendingIds = ref<number[]>([])
const togglingIds = ref<number[]>([])
const deleteTarget = ref<Textbook | null>(null)
const deleting = ref(false)

let booksSeq = 0
let librarySearchTimer: number | undefined
let highlightTimer: number | undefined

const libraryBusy = computed(() => libraryLoading.value || libraryRefreshing.value)
const showLibrarySkeleton = computed(() => libraryBusy.value && items.value.length === 0)
const pagedBooks = computed(() => items.value.slice(0, libraryLimit.value))
const hasMoreBooks = computed(() => items.value.length > pagedBooks.value.length)
const hasLibraryFilters = computed(() =>
  Boolean(filters.q.trim() || filters.favorite_only || (isAdminUser.value && filters.include_inactive)),
)
const libraryTabCount = computed(() => (libraryLoaded.value && !hasLibraryFilters.value ? libraryTotal.value : null))
const libraryEmptyDescription = computed(() => {
  if (hasLibraryFilters.value) return '没有匹配的教材，试试更换关键词或清除筛选条件。'
  if (isAdminUser.value) return '还没有教材，点击“新增教材”创建第一篇自编课文。'
  return '还没有可用的教材，请联系管理员添加或启用教材。'
})

function excerpt(text: string): string {
  const compact = String(text || '').replace(/\s+/g, ' ').trim()
  return compact.length > 64 ? `${compact.slice(0, 64)}…` : compact
}

function isFavoritePending(id: number): boolean {
  return favoritePendingIds.value.includes(id)
}

function isTogglingActive(id: number): boolean {
  return togglingIds.value.includes(id)
}

function clearLibrarySearchTimer(): void {
  if (librarySearchTimer !== undefined) {
    window.clearTimeout(librarySearchTimer)
    librarySearchTimer = undefined
  }
}

function applyFavoriteLocal(id: number, favorite: boolean): void {
  const index = items.value.findIndex((item) => item.id === id)
  const current = index >= 0 ? items.value[index] : undefined
  if (index >= 0 && current) items.value[index] = { ...current, favorite }
  if (detail.value && detail.value.id === id) detail.value = { ...detail.value, favorite }
}

function upsertBook(updated: Textbook): void {
  const index = items.value.findIndex((item) => item.id === updated.id)
  if (index >= 0) items.value[index] = updated
  if (detail.value && detail.value.id === updated.id) detail.value = updated
}

async function scrollToBook(id: number): Promise<boolean> {
  const index = items.value.findIndex((item) => item.id === id)
  if (index < 0) return false
  if (index >= libraryLimit.value) {
    libraryLimit.value = Math.ceil((index + 1) / LIBRARY_PAGE_SIZE) * LIBRARY_PAGE_SIZE
  }
  await nextTick()
  const element = document.querySelector<HTMLElement>(`[data-book-id="${id}"]`)
  if (!element) return false
  element.scrollIntoView({ behavior: 'smooth', block: 'center' })
  highlightId.value = id
  if (highlightTimer !== undefined) window.clearTimeout(highlightTimer)
  highlightTimer = window.setTimeout(() => {
    if (highlightId.value === id) highlightId.value = null
  }, 3600)
  return true
}

async function loadBooks(options: { silent?: boolean } = {}): Promise<void> {
  const seq = ++booksSeq
  const silent = options.silent === true
  if (silent) {
    libraryRefreshing.value = true
  } else {
    libraryLoading.value = true
    libraryError.value = ''
    libraryErrorHint.value = ''
    libraryLimit.value = LIBRARY_PAGE_SIZE
  }
  try {
    const params = new URLSearchParams()
    const keyword = filters.q.trim()
    if (keyword) params.set('q', keyword)
    if (filters.favorite_only) params.set('favorite_only', 'true')
    // include_inactive 仅管理员可传；教师请求会 403
    if (isAdminUser.value && filters.include_inactive) params.set('include_inactive', 'true')
    const query = params.toString()
    const payload = await api.get<TextbookListPayload>(`/textbooks${query ? `?${query}` : ''}`)
    if (seq !== booksSeq) return
    items.value = payload.items
    libraryTotal.value = payload.total
    libraryLoaded.value = true
    libraryError.value = ''
    libraryErrorHint.value = ''
  } catch (error) {
    if (seq !== booksSeq) return
    if (silent && items.value.length > 0) {
      toast(`刷新教材列表失败：${formatError(error)}`, 'error')
    } else {
      items.value = []
      libraryTotal.value = 0
      libraryError.value = errorMessage(error)
      libraryErrorHint.value = errorHint(error)
    }
  } finally {
    if (seq === booksSeq) {
      libraryLoading.value = false
      libraryRefreshing.value = false
    }
  }
  if (seq !== booksSeq) return
  if (pendingScrollId.value !== null) {
    const pendingId = pendingScrollId.value
    if (await scrollToBook(pendingId)) {
      if (pendingScrollId.value === pendingId) pendingScrollId.value = null
    } else if (libraryLoaded.value && items.value.length > 0) {
      if (pendingScrollId.value === pendingId) pendingScrollId.value = null
    }
  }
}

function reloadLibrary(): void {
  clearLibrarySearchTimer()
  void loadBooks()
}

function onLibrarySearchInput(): void {
  pendingScrollId.value = null
  clearLibrarySearchTimer()
  librarySearchTimer = window.setTimeout(() => {
    librarySearchTimer = undefined
    void loadBooks()
  }, SEARCH_DEBOUNCE_MS)
}

function applyLibrarySearchNow(): void {
  pendingScrollId.value = null
  clearLibrarySearchTimer()
  void loadBooks()
}

function clearLibrarySearch(): void {
  pendingScrollId.value = null
  clearLibrarySearchTimer()
  if (!filters.q) return
  filters.q = ''
  void loadBooks()
}

function toggleFavoriteFilter(): void {
  pendingScrollId.value = null
  clearLibrarySearchTimer()
  filters.favorite_only = !filters.favorite_only
  void loadBooks()
}

function toggleInactiveFilter(): void {
  if (!isAdminUser.value) return
  pendingScrollId.value = null
  clearLibrarySearchTimer()
  filters.include_inactive = !filters.include_inactive
  void loadBooks()
}

function clearLibraryFilters(): void {
  pendingScrollId.value = null
  clearLibrarySearchTimer()
  filters.q = ''
  filters.favorite_only = false
  filters.include_inactive = false
  void loadBooks()
}

function showMoreBooks(): void {
  libraryLimit.value += LIBRARY_PAGE_SIZE
}

/* ------------------------------------------------------------------ */
/* 收藏                                                                */
/* ------------------------------------------------------------------ */

async function toggleFavorite(book: Textbook): Promise<void> {
  const id = book.id
  if (favoritePendingIds.value.includes(id)) return
  const previous = Boolean(book.favorite)
  const next = !previous
  favoritePendingIds.value = [...favoritePendingIds.value, id]
  applyFavoriteLocal(id, next)
  try {
    const payload = next
      ? await api.post<FavoritePayload>(`/textbooks/${id}/favorite`)
      : await api.delete<FavoritePayload>(`/textbooks/${id}/favorite`)
    const confirmed = typeof payload.favorite === 'boolean' ? payload.favorite : next
    applyFavoriteLocal(id, confirmed)
    if (filters.favorite_only) await loadBooks({ silent: true })
    toast(confirmed ? `已收藏《${book.title}》` : `已取消收藏《${book.title}》`, 'success')
  } catch (error) {
    applyFavoriteLocal(id, previous)
    toast(`收藏操作失败：${formatError(error)}`, 'error')
    if (error instanceof ApiError && error.status === 404) await loadBooks({ silent: true })
  } finally {
    favoritePendingIds.value = favoritePendingIds.value.filter((item) => item !== id)
  }
}

/* ------------------------------------------------------------------ */
/* 教材详情                                                            */
/* ------------------------------------------------------------------ */

const detailOpen = ref(false)
const detail = ref<Textbook | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const detailErrorHint = ref('')

let detailSeq = 0
let detailRequestId: number | null = null

async function openDetailById(id: number, options: { fromQuery?: boolean } = {}): Promise<void> {
  const seq = ++detailSeq
  detailRequestId = id
  detailOpen.value = true
  detailLoading.value = true
  detailError.value = ''
  detailErrorHint.value = ''
  detail.value = null
  try {
    const book = await api.get<Textbook>(`/textbooks/${id}`)
    if (seq !== detailSeq) return
    detail.value = book
  } catch (error) {
    if (seq !== detailSeq) return
    detailError.value = errorMessage(error)
    detailErrorHint.value = errorHint(error)
    if (options.fromQuery) {
      toast(`无法打开教材：${formatError(error)}`, 'error')
      clearQueryId()
    }
  } finally {
    if (seq === detailSeq) detailLoading.value = false
  }
}

function openDetail(book: Textbook): void {
  void openDetailById(book.id)
}

function retryDetail(): void {
  if (detailRequestId !== null) void openDetailById(detailRequestId)
}

function closeDetail(): void {
  detailSeq += 1
  detailOpen.value = false
  detailLoading.value = false
  detailError.value = ''
  detailErrorHint.value = ''
  detail.value = null
  detailRequestId = null
  clearQueryId()
}

async function openReferenceFromDetail(): Promise<void> {
  closeDetail()
  activeTab.value = 'reference'
  if (!referenceLoaded.value && !referenceLoading.value) void loadReference()
  await nextTick()
  document.getElementById('textbook-tabs')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function clearQueryId(): void {
  if (route.path !== '/textbooks') return
  if (route.query.id === undefined || route.query.id === '') return
  navigate('/textbooks', {}, { replace: true })
}

async function handleQueryBookId(): Promise<void> {
  if (route.path !== '/textbooks') return
  const raw = route.query.id
  if (raw === undefined || raw === '') return
  const id = Number(raw)
  if (!Number.isInteger(id) || id <= 0) {
    toast('教材编号无效，已返回教材库', 'warning')
    clearQueryId()
    return
  }
  activeTab.value = 'library'
  pendingScrollId.value = id
  await openDetailById(id, { fromQuery: true })
  if (pendingScrollId.value !== id) return
  if (await scrollToBook(id)) {
    if (pendingScrollId.value === id) pendingScrollId.value = null
  } else if (libraryLoaded.value && !libraryBusy.value) {
    if (pendingScrollId.value === id) pendingScrollId.value = null
  }
}

/* ------------------------------------------------------------------ */
/* 管理员新增 / 编辑                                                   */
/* ------------------------------------------------------------------ */

const formOpen = ref(false)
const formMode = ref<FormMode>('create')
const editingId = ref<number | null>(null)
const editingIsBuiltin = ref(false)
const formSaving = ref(false)
const formError = ref('')
const form = reactive<TextbookPayload>({
  title: '',
  description: '',
  source: '',
  content: '',
  is_active: true,
})

let reopenDetailId: number | null = null

const formTitleInvalid = computed(() => formError.value === '请填写教材标题' && !form.title.trim())

function openCreate(): void {
  if (!isAdminUser.value) return
  formMode.value = 'create'
  editingId.value = null
  editingIsBuiltin.value = false
  form.title = ''
  form.description = ''
  form.source = ''
  form.content = ''
  form.is_active = true
  formError.value = ''
  reopenDetailId = null
  formOpen.value = true
}

function openEdit(book: Textbook, reopenDetail = false): void {
  if (!isAdminUser.value) return
  formMode.value = 'edit'
  editingId.value = book.id
  editingIsBuiltin.value = Boolean(book.is_builtin)
  form.title = book.title
  form.description = book.description || ''
  form.source = book.source || ''
  form.content = book.content || ''
  form.is_active = Boolean(book.is_active)
  formError.value = ''
  reopenDetailId = reopenDetail ? book.id : null
  formOpen.value = true
}

async function editFromDetail(): Promise<void> {
  const book = detail.value
  if (!book || !isAdminUser.value) return
  closeDetail()
  await nextTick()
  openEdit(book, true)
}

function closeForm(): void {
  if (formSaving.value) return
  formOpen.value = false
  reopenDetailId = null
  formError.value = ''
}

function validateForm(): string {
  const title = form.title.trim()
  if (!title) return '请填写教材标题'
  if (title.length > TITLE_MAX) return `教材标题最多 ${TITLE_MAX} 个字`
  if (form.description.length > DESCRIPTION_MAX) return `教材简介最多 ${DESCRIPTION_MAX} 个字`
  if (form.source.length > SOURCE_MAX) return `教材来源最多 ${SOURCE_MAX} 个字`
  if (form.content.length > CONTENT_MAX) return `课文正文最多 ${CONTENT_MAX} 个字`
  return ''
}

async function submitForm(): Promise<void> {
  if (!isAdminUser.value) {
    toast('只有管理员可以维护教材', 'warning')
    return
  }
  if (formSaving.value) return
  formError.value = ''
  const validationError = validateForm()
  if (validationError) {
    formError.value = validationError
    return
  }
  formSaving.value = true
  const payload: TextbookPayload = {
    title: form.title.trim(),
    description: form.description.trim(),
    source: form.source.trim(),
    content: form.content,
    is_active: form.is_active,
  }
  try {
    if (formMode.value === 'create') {
      const created = await api.post<Textbook>('/textbooks', payload)
      formOpen.value = false
      // 清空会隐藏新教材的筛选条件，确保创建后能在列表中看到它
      filters.q = ''
      filters.favorite_only = false
      if (!created.is_active && !filters.include_inactive) filters.include_inactive = true
      clearLibrarySearchTimer()
      toast(`已新增教材《${created.title}》`, 'success')
      await loadBooks({ silent: true })
    } else {
      const id = editingId.value
      if (id === null) throw new Error('缺少教材编号，请关闭弹窗后重试')
      const updated = await api.patch<Textbook>(`/textbooks/${id}`, payload)
      const reopenId = reopenDetailId
      reopenDetailId = null
      formOpen.value = false
      // 若管理员把教材改为停用且当前未勾选“显示停用教材”，自动打开开关避免教材“消失”
      if (!updated.is_active && !filters.include_inactive) filters.include_inactive = true
      upsertBook(updated)
      toast(`已保存教材《${updated.title}》`, 'success')
      // 等编辑弹窗的显示状态先落地，再重新打开详情，避免两个弹窗的滚动锁定相互覆盖
      await nextTick()
      await loadBooks({ silent: true })
      if (reopenId !== null) await openDetailById(reopenId)
    }
  } catch (error) {
    formError.value = formatError(error)
  } finally {
    formSaving.value = false
  }
}

/* ------------------------------------------------------------------ */
/* 停用 / 删除                                                         */
/* ------------------------------------------------------------------ */

async function toggleActive(book: Textbook): Promise<void> {
  if (!isAdminUser.value || togglingIds.value.includes(book.id)) return
  const next = !book.is_active
  togglingIds.value = [...togglingIds.value, book.id]
  try {
    const updated = await api.patch<Textbook>(`/textbooks/${book.id}`, { is_active: next })
    upsertBook(updated)
    if (!updated.is_active && !filters.include_inactive) {
      toast(`已停用教材《${updated.title}》，默认列表不再显示；可开启“显示停用教材”查看`, 'success')
      await loadBooks({ silent: true })
    } else {
      toast(updated.is_active ? `已启用教材《${updated.title}》` : `已停用教材《${updated.title}》`, 'success')
    }
  } catch (error) {
    toast(`操作失败：${formatError(error)}`, 'error')
    if (error instanceof ApiError && error.status === 404) await loadBooks({ silent: true })
  } finally {
    togglingIds.value = togglingIds.value.filter((item) => item !== book.id)
  }
}

function askDelete(book: Textbook): void {
  if (!isAdminUser.value) return
  deleteTarget.value = book
}

function closeDelete(): void {
  if (deleting.value) return
  deleteTarget.value = null
}

const deleteMessage = computed(() => {
  const target = deleteTarget.value
  if (!target) return ''
  const parts = [
    `确定要删除教材《${target.title}》吗？`,
    '删除后无法恢复：该教材的收藏关系会一并移除；历史识别记录仍会保留，但不再关联这本教材。',
  ]
  if (target.is_builtin) {
    parts.push('这是内置示例课文，删除后不会自动恢复；如果只是暂时不想使用，建议改为“停用”。')
  }
  return parts.join('')
})

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  if (!isAdminUser.value) {
    deleteTarget.value = null
    toast('只有管理员可以删除教材', 'warning')
    return
  }
  deleting.value = true
  try {
    await api.delete<DeletePayload>(`/textbooks/${target.id}`)
    deleteTarget.value = null
    toast(`已删除教材《${target.title}》`, 'success')
    if (detail.value?.id === target.id || detailRequestId === target.id) {
      detailSeq += 1
      detailOpen.value = false
      detailLoading.value = false
      detailError.value = ''
      detailErrorHint.value = ''
      detail.value = null
      detailRequestId = null
      clearQueryId()
    }
    await loadBooks({ silent: true })
  } catch (error) {
    toast(`删除失败：${formatError(error)}`, 'error')
    if (error instanceof ApiError && error.status === 404) {
      deleteTarget.value = null
      await loadBooks({ silent: true })
    }
  } finally {
    deleting.value = false
  }
}

/* ------------------------------------------------------------------ */
/* 盲文参考表                                                          */
/* ------------------------------------------------------------------ */

const referenceQuery = reactive({ q: '', category: '' })
const referenceItems = ref<ReferenceEntry[]>([])
const referenceTotal = ref(0)
const referenceAll = ref<ReferenceEntry[]>([])
const referenceLoaded = ref(false)
const referenceLoading = ref(false)
const referenceRefreshing = ref(false)
const referenceError = ref('')
const referenceErrorHint = ref('')
const refLimit = ref(REF_PAGE_SIZE)

let referenceSeq = 0
let referenceSearchTimer: number | undefined

const referenceBusy = computed(() => referenceLoading.value || referenceRefreshing.value)
const referenceErrorShown = computed(() => Boolean(referenceError.value))
const showReferenceSkeleton = computed(
  () => referenceBusy.value && referenceItems.value.length === 0 && !referenceErrorShown.value,
)
const hasReferenceFilters = computed(() => Boolean(referenceQuery.q.trim() || referenceQuery.category))
const referenceTabCount = computed(() =>
  referenceLoaded.value && referenceAll.value.length > 0 ? referenceAll.value.length : null,
)

function splitCategories(raw: string): string[] {
  return String(raw || '')
    .split('/')
    .map((part) => part.trim())
    .filter(Boolean)
}

const referenceCategories = computed<string[]>(() => {
  const found = new Set<string>()
  for (const entry of referenceAll.value) {
    for (const category of splitCategories(entry.category)) found.add(category)
  }
  const ordered = REFERENCE_CATEGORY_ORDER.filter((category) => found.has(category))
  const rest = [...found]
    .filter((category) => !REFERENCE_CATEGORY_ORDER.includes(category))
    .sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'))
  return [...ordered, ...rest]
})

const categoryCounts = computed<Record<string, number>>(() => {
  const counts: Record<string, number> = {}
  for (const entry of referenceAll.value) {
    for (const category of splitCategories(entry.category)) {
      counts[category] = (counts[category] ?? 0) + 1
    }
  }
  return counts
})

/**
 * 根据 mask（bit 0..5 对应点号 1..6）或 dots 文本（如 "1、2"）解析盲符凸点，
 * 返回按 2×3 布局顺序 [1,4,2,5,3,6] 排列的布尔数组；无法解析时返回 null。
 */
function braillePattern(entry: Pick<ReferenceEntry, 'mask' | 'dots'>): boolean[] | null {
  const mask = entry.mask
  const dotsText = typeof entry.dots === 'string' ? entry.dots : ''
  const useMask =
    typeof mask === 'number' && Number.isInteger(mask) && mask >= 0 && mask <= 63 && !(mask === 0 && dotsText.trim())
  if (useMask) {
    return BRAILLE_LAYOUT.map((dot) => (mask & (1 << (dot - 1))) !== 0)
  }
  if (!dotsText.trim()) return null
  const found = new Set<number>()
  for (const char of dotsText) {
    if (char >= '1' && char <= '6') found.add(Number(char))
  }
  if (found.size === 0) return null
  return BRAILLE_LAYOUT.map((dot) => found.has(dot))
}

const referenceRows = computed<ReferenceRow[]>(() =>
  referenceItems.value.map((entry) => {
    const pattern = braillePattern(entry)
    return { ...entry, pattern: pattern ?? [], hasPattern: pattern !== null }
  }),
)
const pagedReference = computed(() => referenceRows.value.slice(0, refLimit.value))
const hasMoreReference = computed(() => pagedReference.value.length < referenceRows.value.length)

function statusTone(status: string): string {
  const text = status || ''
  if (text.includes('初步')) return 'amber'
  if (text.includes('需')) return 'blue'
  if (text.includes('已确认')) return 'green'
  return 'gray'
}

async function loadReferenceCatalog(): Promise<void> {
  try {
    const payload = await api.get<ReferencePayload>('/textbooks/reference')
    referenceAll.value = payload.items
  } catch {
    /* 分类目录加载失败时保留主内容的错误态，重试时再获取 */
  }
}

async function loadReference(): Promise<void> {
  const seq = ++referenceSeq
  const keyword = referenceQuery.q.trim()
  const category = referenceQuery.category
  const hasFilter = Boolean(keyword || category)
  if (referenceLoaded.value) {
    referenceRefreshing.value = true
  } else {
    referenceLoading.value = true
  }
  referenceError.value = ''
  referenceErrorHint.value = ''
  refLimit.value = REF_PAGE_SIZE
  // 首屏未完成时用户已开始筛选：单独补拉一次全量目录用于分类统计
  if (hasFilter && referenceAll.value.length === 0) void loadReferenceCatalog()
  try {
    const params = new URLSearchParams()
    if (keyword) params.set('q', keyword)
    if (category) params.set('category', category)
    const query = params.toString()
    const payload = await api.get<ReferencePayload>(`/textbooks/reference${query ? `?${query}` : ''}`)
    if (seq !== referenceSeq) return
    referenceItems.value = payload.items
    referenceTotal.value = payload.total
    referenceLoaded.value = true
    if (!hasFilter) referenceAll.value = payload.items
  } catch (error) {
    if (seq !== referenceSeq) return
    referenceItems.value = []
    referenceTotal.value = 0
    referenceError.value = errorMessage(error)
    referenceErrorHint.value = errorHint(error)
  } finally {
    if (seq === referenceSeq) {
      referenceLoading.value = false
      referenceRefreshing.value = false
    }
  }
}

function reloadReference(): void {
  if (referenceSearchTimer !== undefined) {
    window.clearTimeout(referenceSearchTimer)
    referenceSearchTimer = undefined
  }
  void loadReference()
}

async function retryReference(): Promise<void> {
  if (referenceAll.value.length === 0) await loadReferenceCatalog()
  await loadReference()
}

function onReferenceSearchInput(): void {
  if (referenceSearchTimer !== undefined) window.clearTimeout(referenceSearchTimer)
  referenceSearchTimer = window.setTimeout(() => {
    referenceSearchTimer = undefined
    void loadReference()
  }, SEARCH_DEBOUNCE_MS)
}

function applyReferenceNow(): void {
  if (referenceSearchTimer !== undefined) {
    window.clearTimeout(referenceSearchTimer)
    referenceSearchTimer = undefined
  }
  void loadReference()
}

function clearReferenceSearch(): void {
  if (referenceSearchTimer !== undefined) {
    window.clearTimeout(referenceSearchTimer)
    referenceSearchTimer = undefined
  }
  if (!referenceQuery.q) return
  referenceQuery.q = ''
  void loadReference()
}

function selectReferenceCategory(category: string): void {
  if (referenceSearchTimer !== undefined) {
    window.clearTimeout(referenceSearchTimer)
    referenceSearchTimer = undefined
  }
  if (referenceQuery.category === category) return
  referenceQuery.category = category
  void loadReference()
}

function clearReferenceFilters(): void {
  if (referenceSearchTimer !== undefined) {
    window.clearTimeout(referenceSearchTimer)
    referenceSearchTimer = undefined
  }
  referenceQuery.q = ''
  referenceQuery.category = ''
  void loadReference()
}

function showMoreReference(): void {
  refLimit.value += REF_PAGE_SIZE
}

/* ------------------------------------------------------------------ */
/* Tab 与路由联动                                                      */
/* ------------------------------------------------------------------ */

function switchTab(tab: PageTab): void {
  if (activeTab.value === tab) return
  activeTab.value = tab
  pendingScrollId.value = null
  if (tab === 'reference' && !referenceLoaded.value && !referenceLoading.value) void loadReference()
}

watch(
  () => route.query.id,
  (value) => {
    if (route.path !== '/textbooks') return
    if (!value) {
      pendingScrollId.value = null
      return
    }
    void handleQueryBookId()
  },
)

watch(isAdminUser, (admin) => {
  if (admin) return
  filters.include_inactive = false
  if (formOpen.value) {
    formOpen.value = false
    formError.value = ''
  }
  deleteTarget.value = null
  reopenDetailId = null
  if (libraryLoaded.value) void loadBooks()
})

onMounted(() => {
  void loadBooks()
  void loadReference()
  if (route.query.id) void handleQueryBookId()
})

onBeforeUnmount(() => {
  clearLibrarySearchTimer()
  if (referenceSearchTimer !== undefined) window.clearTimeout(referenceSearchTimer)
  if (highlightTimer !== undefined) window.clearTimeout(highlightTimer)
})
</script>

<template>
  <div class="page textbooks-page">
    <header class="page-head">
      <div class="page-head-main">
        <p class="eyebrow">教材与对照</p>
        <h1 class="page-title">教材与<em>盲文对照</em></h1>
        <p class="page-desc">
          内置现行盲文对照表与示例课文，可检索、收藏、查看；收藏并启用的教材会在盲文识别时提供候选词句参考。
        </p>
      </div>
      <div id="textbook-tabs" class="page-actions textbooks-tabs">
        <div class="seg-control" role="tablist" aria-label="教材与对照切换">
          <button
            type="button"
            role="tab"
            class="seg-btn"
            :class="{ 'is-active': activeTab === 'library' }"
            :aria-selected="activeTab === 'library'"
            @click="switchTab('library')"
          >
            <AppIcon name="bookOpen" :size="16" />
            <span>教材库</span>
            <span v-if="libraryTabCount !== null" class="seg-count">{{ libraryTabCount }}</span>
          </button>
          <button
            type="button"
            role="tab"
            class="seg-btn"
            :class="{ 'is-active': activeTab === 'reference' }"
            :aria-selected="activeTab === 'reference'"
            @click="switchTab('reference')"
          >
            <AppIcon name="braille" :size="16" />
            <span>盲文对照表</span>
            <span v-if="referenceTabCount !== null" class="seg-count">{{ referenceTabCount }}</span>
          </button>
        </div>
      </div>
    </header>

    <!-- 教材库 -->
    <section v-if="activeTab === 'library'" class="tab-panel library-panel" role="tabpanel" aria-label="教材库">
      <div class="card library-toolbar">
        <div class="toolbar-row">
          <div class="search-box library-search">
            <AppIcon name="search" :size="16" />
            <input
              v-model="filters.q"
              type="search"
              placeholder="搜索教材标题、简介或正文…"
              aria-label="搜索教材"
              autocomplete="off"
              @input="onLibrarySearchInput"
              @keydown.enter.prevent="applyLibrarySearchNow"
            />
            <button
              v-if="filters.q"
              type="button"
              class="search-clear"
              aria-label="清除搜索关键词"
              title="清除搜索关键词"
              @click="clearLibrarySearch"
            >
              ×
            </button>
          </div>
          <button
            type="button"
            class="filter-chip"
            :class="{ 'is-active': filters.favorite_only }"
            :aria-pressed="filters.favorite_only"
            @click="toggleFavoriteFilter"
          >
            <AppIcon name="star" :size="15" :filled="filters.favorite_only" />
            只看收藏
          </button>
          <button
            v-if="isAdminUser"
            type="button"
            class="switch-label"
            role="switch"
            :aria-checked="filters.include_inactive"
            @click="toggleInactiveFilter"
          >
            <span class="switch" :class="{ on: filters.include_inactive }"><span></span></span>
            <span>显示停用教材</span>
          </button>
          <button
            v-if="hasLibraryFilters"
            type="button"
            class="btn btn-ghost btn-sm clear-filters"
            @click="clearLibraryFilters"
          >
            <AppIcon name="close" :size="14" /> 清除筛选
          </button>
          <span class="toolbar-spacer"></span>
          <button v-if="isAdminUser" type="button" class="btn btn-primary btn-sm" @click="openCreate">
            <AppIcon name="plus" :size="16" /> 新增教材
          </button>
        </div>
        <div class="toolbar-meta">
          <span v-if="libraryBusy" class="meta-loading">
            <span class="spinner spinner-sm"></span>
            {{ libraryLoading ? '正在加载教材…' : '正在刷新教材…' }}
          </span>
          <template v-else-if="!libraryError">
            <span>
              共 <strong>{{ libraryTotal }}</strong> 本教材<template v-if="hasMoreBooks">
                · 已显示 {{ pagedBooks.length }} 本</template
              >
            </span>
            <span v-if="filters.q.trim()" class="meta-tag">关键词「{{ filters.q.trim() }}」</span>
            <span v-if="filters.favorite_only" class="meta-tag">仅看收藏</span>
            <span v-if="isAdminUser && filters.include_inactive" class="meta-tag">含停用教材</span>
            <span class="meta-hint">收藏并启用的教材会参与识别候选词句参考</span>
          </template>
          <span v-else class="meta-hint">教材列表加载失败</span>
          <button
            type="button"
            class="icon-btn meta-refresh"
            :disabled="libraryBusy"
            title="刷新教材列表"
            aria-label="刷新教材列表"
            @click="reloadLibrary"
          >
            <AppIcon name="refresh" :size="16" />
          </button>
        </div>
      </div>

      <div v-if="libraryError" class="card state-card">
        <EmptyState
          icon="alert"
          title="教材列表加载失败"
          :description="libraryErrorHint ? `${libraryError}（${libraryErrorHint}）` : libraryError"
        >
          <button type="button" class="btn btn-primary" @click="reloadLibrary">
            <AppIcon name="refresh" :size="16" /> 重新加载
          </button>
        </EmptyState>
      </div>

      <template v-else>
        <div v-if="showLibrarySkeleton" class="book-grid" aria-hidden="true">
          <div v-for="n in 3" :key="n" class="card book-card skeleton-card">
            <div class="skeleton-row">
              <span class="skeleton skeleton-emblem"></span>
              <div class="skeleton-lines">
                <span class="skeleton skeleton-line" style="width: 62%"></span>
                <span class="skeleton skeleton-line" style="width: 38%"></span>
              </div>
            </div>
            <span class="skeleton skeleton-line" style="width: 100%"></span>
            <span class="skeleton skeleton-line" style="width: 86%"></span>
            <span class="skeleton skeleton-line" style="width: 48%"></span>
          </div>
        </div>

        <div v-else-if="items.length === 0" class="card state-card">
          <EmptyState
            :icon="hasLibraryFilters ? 'search' : 'bookOpen'"
            :title="hasLibraryFilters ? '没有找到符合条件的教材' : '教材库还是空的'"
            :description="libraryEmptyDescription"
          >
            <button v-if="hasLibraryFilters" type="button" class="btn btn-soft" @click="clearLibraryFilters">
              <AppIcon name="close" :size="15" /> 清除筛选条件
            </button>
            <button v-if="isAdminUser && !hasLibraryFilters" type="button" class="btn btn-primary" @click="openCreate">
              <AppIcon name="plus" :size="16" /> 新增教材
            </button>
          </EmptyState>
        </div>

        <template v-else>
          <div class="book-grid" :class="{ 'is-refreshing': libraryBusy }">
            <article
              v-for="book in pagedBooks"
              :key="book.id"
              class="card book-card"
              :class="{ 'is-inactive': !book.is_active, 'is-highlight': highlightId === book.id }"
              :data-book-id="book.id"
              @click="openDetail(book)"
            >
              <div class="book-card-top">
                <span
                  class="book-emblem"
                  :class="book.is_builtin ? 'is-builtin' : 'is-custom'"
                  aria-hidden="true"
                >
                  <AppIcon :name="book.is_builtin ? 'bookOpen' : 'textbook'" :size="22" />
                </span>
                <div class="book-heading">
                  <h3 class="book-title" :title="book.title">{{ book.title }}</h3>
                  <div class="book-badges">
                    <span class="badge" :class="book.is_builtin ? 'badge-gold' : 'badge-blue'">
                      {{ book.is_builtin ? '内置示例' : '自编教材' }}
                    </span>
                    <span v-if="!book.is_active" class="badge badge-red">已停用</span>
                    <span v-if="book.favorite" class="badge badge-green">
                      <AppIcon name="star" :size="11" filled /> 已收藏
                    </span>
                  </div>
                </div>
                <button
                  type="button"
                  class="icon-btn fav-btn"
                  :class="{ 'is-fav': book.favorite }"
                  :disabled="isFavoritePending(book.id)"
                  :aria-pressed="Boolean(book.favorite)"
                  :aria-label="book.favorite ? `取消收藏《${book.title}》` : `收藏《${book.title}》`"
                  :title="book.favorite ? '取消收藏' : '收藏教材'"
                  @click.stop="toggleFavorite(book)"
                >
                  <span v-if="isFavoritePending(book.id)" class="spinner spinner-sm"></span>
                  <AppIcon v-else name="star" :size="19" :filled="Boolean(book.favorite)" />
                </button>
              </div>

              <p class="book-desc" :class="{ 'is-muted': !book.description }">
                {{ book.description || '暂无简介' }}
              </p>
              <blockquote v-if="book.content.trim()" class="book-excerpt" :title="excerpt(book.content)">
                {{ excerpt(book.content) }}
              </blockquote>

              <div class="book-foot">
                <div class="book-meta">
                  <span class="book-source" :title="textbookSource(book)">
                    <AppIcon name="bookOpen" :size="13" />
                    <span class="book-source-text">{{ textbookSourceLabel(book) }}</span>
                  </span>
                  <span><AppIcon name="clock" :size="13" /> 更新于 {{ formatDateTime(book.updated_at || book.created_at) }}</span>
                </div>
                <div class="book-actions">
                  <button type="button" class="btn btn-primary btn-sm read-btn" @click.stop="openDetail(book)">
                    阅读详情 <AppIcon name="arrowRight" :size="14" />
                  </button>
                  <template v-if="isAdminUser">
                    <button type="button" class="btn btn-ghost btn-sm" @click.stop="openEdit(book)">
                      <AppIcon name="edit" :size="14" /> 编辑
                    </button>
                    <button
                      type="button"
                      class="btn btn-ghost btn-sm"
                      :disabled="isTogglingActive(book.id)"
                      @click.stop="toggleActive(book)"
                    >
                      <span v-if="isTogglingActive(book.id)" class="spinner spinner-sm"></span>
                      {{ book.is_active ? '停用' : '启用' }}
                    </button>
                    <button
                      type="button"
                      class="icon-btn icon-btn-danger delete-btn"
                      :disabled="deleting"
                      title="删除教材"
                      :aria-label="`删除《${book.title}》`"
                      @click.stop="askDelete(book)"
                    >
                      <AppIcon name="trash" :size="16" />
                    </button>
                  </template>
                </div>
              </div>
            </article>
          </div>

          <div v-if="hasMoreBooks" class="list-more">
            <button type="button" class="btn btn-ghost" @click="showMoreBooks">
              <AppIcon name="arrowRight" :size="15" class="more-icon" />
              显示更多教材（已显示 {{ pagedBooks.length }} / {{ items.length }} 本）
            </button>
          </div>
          <p v-else class="list-foot-note">已显示全部 {{ items.length }} 本教材</p>
        </template>
      </template>
    </section>

    <!-- 盲文对照表 -->
    <section v-else class="tab-panel reference-panel" role="tabpanel" aria-label="盲文对照表">
      <div class="card ref-toolbar">
        <div class="toolbar-row">
          <div class="search-box ref-search">
            <AppIcon name="search" :size="16" />
            <input
              v-model="referenceQuery.q"
              type="search"
              placeholder="搜索编码、含义、说明…"
              aria-label="搜索盲文对照表"
              autocomplete="off"
              @input="onReferenceSearchInput"
              @keydown.enter.prevent="applyReferenceNow"
            />
            <button
              v-if="referenceQuery.q"
              type="button"
              class="search-clear"
              aria-label="清除搜索关键词"
              title="清除搜索关键词"
              @click="clearReferenceSearch"
            >
              ×
            </button>
          </div>
          <div class="ref-legend" aria-label="盲符点位排布：左列 1、2、3，右列 4、5、6">
            <span class="legend-cell" aria-hidden="true">
              <span v-for="dot in BRAILLE_LAYOUT" :key="dot">{{ dot }}</span>
            </span>
            <span class="legend-text">
              点位排布
              <small>左列 1·2·3 / 右列 4·5·6</small>
            </span>
          </div>
          <button
            v-if="hasReferenceFilters"
            type="button"
            class="btn btn-ghost btn-sm clear-filters"
            @click="clearReferenceFilters"
          >
            <AppIcon name="close" :size="14" /> 清除筛选
          </button>
          <span class="toolbar-spacer"></span>
          <button type="button" class="btn btn-ghost btn-sm" :disabled="referenceBusy" @click="reloadReference">
            <AppIcon name="refresh" :size="15" /> 刷新
          </button>
        </div>

        <div class="cat-chips" role="group" aria-label="按分类筛选盲文对照表">
          <button
            type="button"
            class="cat-chip"
            :class="{ 'is-active': referenceQuery.category === '' }"
            :aria-pressed="referenceQuery.category === ''"
            @click="selectReferenceCategory('')"
          >
            全部 <span class="cat-count">{{ referenceAll.length || referenceTotal }}</span>
          </button>
          <button
            v-for="category in referenceCategories"
            :key="category"
            type="button"
            class="cat-chip"
            :class="{ 'is-active': referenceQuery.category === category }"
            :aria-pressed="referenceQuery.category === category"
            @click="selectReferenceCategory(category)"
          >
            {{ category }} <span class="cat-count">{{ categoryCounts[category] ?? 0 }}</span>
          </button>
          <span
            v-if="referenceCategories.length === 0 && !referenceBusy && !referenceError && referenceAll.length === 0"
            class="cat-placeholder"
          >
            暂无分类信息
          </span>
        </div>

        <div class="toolbar-meta">
          <span v-if="referenceBusy" class="meta-loading">
            <span class="spinner spinner-sm"></span>
            {{ referenceLoaded ? '正在刷新对照表…' : '正在加载对照表…' }}
          </span>
          <template v-else-if="!referenceError">
            <span>
              共 <strong>{{ referenceTotal }}</strong> 条参考条目<template v-if="hasMoreReference">
                · 已显示 {{ pagedReference.length }} 条</template
              >
            </span>
            <span v-if="referenceQuery.category" class="meta-tag">分类「{{ referenceQuery.category }}」</span>
            <span v-if="referenceQuery.q.trim()" class="meta-tag">关键词「{{ referenceQuery.q.trim() }}」</span>
            <span class="meta-hint">合并分类的条目会同时出现在对应分类中</span>
          </template>
          <span v-else class="meta-hint">盲文对照表加载失败</span>
        </div>
      </div>

      <div v-if="referenceError" class="card state-card">
        <EmptyState
          icon="alert"
          title="盲文对照表加载失败"
          :description="referenceErrorHint ? `${referenceError}（${referenceErrorHint}）` : referenceError"
        >
          <button type="button" class="btn btn-primary" @click="retryReference">
            <AppIcon name="refresh" :size="16" /> 重新加载
          </button>
        </EmptyState>
      </div>

      <div v-else-if="showReferenceSkeleton" class="card state-card">
        <div class="loading-block">
          <span class="spinner"></span>
          <p>正在加载盲文对照表…</p>
        </div>
      </div>

      <div v-else-if="referenceRows.length === 0" class="card state-card">
        <EmptyState
          :icon="hasReferenceFilters ? 'search' : 'braille'"
          :title="hasReferenceFilters ? '没有找到符合条件的参考条目' : '对照表暂无数据'"
          :description="
            hasReferenceFilters
              ? '试试更换关键词、切换分类，或清除筛选条件。'
              : '后端尚未返回任何盲文参考条目，可稍后刷新重试。'
          "
        >
          <button v-if="hasReferenceFilters" type="button" class="btn btn-soft" @click="clearReferenceFilters">
            <AppIcon name="close" :size="15" /> 清除筛选条件
          </button>
          <button v-else type="button" class="btn btn-primary" @click="retryReference">
            <AppIcon name="refresh" :size="16" /> 重新加载
          </button>
        </EmptyState>
      </div>

      <template v-else>
        <div class="ref-content" :class="{ 'is-refreshing': referenceBusy }">
          <div class="card table-card ref-table-card">
            <div class="table-wrap ref-table-wrap">
              <table class="data-table reference-table">
                <thead>
                  <tr>
                    <th scope="col">盲符</th>
                    <th scope="col">编码</th>
                    <th scope="col">含义</th>
                    <th scope="col">分类</th>
                    <th scope="col">状态</th>
                    <th scope="col">说明</th>
                    <th scope="col">自动转写</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="entry in pagedReference" :key="entry.code">
                    <td class="braille-td">
                      <div class="braille-wrap">
                        <span
                          v-if="entry.hasPattern"
                          class="braille-cell"
                          :aria-label="`盲符 ${entry.code}，点位 ${entry.dots || '无'}`"
                        >
                          <span
                            v-for="(on, index) in entry.pattern"
                            :key="index"
                            class="b-dot"
                            :class="{ 'is-on': on }"
                          ></span>
                        </span>
                        <span v-else class="braille-fallback mono">{{ entry.dots || '—' }}</span>
                        <span class="braille-dots-text">{{ entry.dots ? `点 ${entry.dots}` : '无凸点' }}</span>
                      </div>
                    </td>
                    <td><code class="ref-code">{{ entry.code }}</code></td>
                    <td class="meaning-td">{{ entry.meaning || '—' }}</td>
                    <td>
                      <span class="badge badge-gray category-badge">{{ entry.category || '未分类' }}</span>
                    </td>
                    <td>
                      <span class="badge status-badge" :class="`badge-${statusTone(entry.status)}`">
                        {{ entry.status || '未标注' }}
                      </span>
                    </td>
                    <td class="note-td">
                      <span v-if="entry.note">{{ entry.note }}</span>
                      <span v-else class="muted">—</span>
                    </td>
                    <td>
                      <span
                        class="badge auto-badge"
                        :class="entry.auto_transcribe ? 'badge-green' : 'badge-gray'"
                      >
                        {{ entry.auto_transcribe ? '参与' : '不参与' }}
                      </span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div class="ref-card-list">
            <article v-for="entry in pagedReference" :key="`card-${entry.code}`" class="card ref-card">
              <div class="ref-card-head">
                <span
                  v-if="entry.hasPattern"
                  class="braille-cell"
                  :aria-label="`盲符 ${entry.code}，点位 ${entry.dots || '无'}`"
                >
                  <span
                    v-for="(on, index) in entry.pattern"
                    :key="index"
                    class="b-dot"
                    :class="{ 'is-on': on }"
                  ></span>
                </span>
                <span v-else class="braille-fallback mono">{{ entry.dots || '—' }}</span>
                <div class="ref-card-title">
                  <code class="ref-code">{{ entry.code }}</code>
                  <strong>{{ entry.meaning || '—' }}</strong>
                  <span class="braille-dots-text">{{ entry.dots ? `点 ${entry.dots}` : '无凸点' }}</span>
                </div>
                <span class="badge auto-badge" :class="entry.auto_transcribe ? 'badge-green' : 'badge-gray'">
                  {{ entry.auto_transcribe ? '参与自动转写' : '不参与自动转写' }}
                </span>
              </div>
              <div class="ref-card-tags">
                <span class="badge badge-gray category-badge">{{ entry.category || '未分类' }}</span>
                <span class="badge status-badge" :class="`badge-${statusTone(entry.status)}`">
                  {{ entry.status || '未标注' }}
                </span>
              </div>
              <p v-if="entry.note" class="ref-card-note">
                <AppIcon name="info" :size="14" />
                <span>{{ entry.note }}</span>
              </p>
            </article>
          </div>

          <div class="ref-more">
            <button
              v-if="hasMoreReference"
              type="button"
              class="btn btn-ghost"
              :disabled="referenceBusy"
              @click="showMoreReference"
            >
              <AppIcon name="arrowRight" :size="15" class="more-icon" />
              显示更多（已显示 {{ pagedReference.length }} / {{ referenceRows.length }} 条）
            </button>
            <p v-else class="list-foot-note">已显示全部 {{ referenceRows.length }} 条参考条目</p>
          </div>
        </div>
      </template>
    </section>

    <!-- 教材详情 -->
    <Modal
      :open="detailOpen"
      :title="detail ? detail.title : '教材详情'"
      eyebrow="教材阅读"
      width="760px"
      @close="closeDetail"
    >
      <div v-if="detailLoading" class="loading-block detail-loading">
        <span class="spinner"></span>
        <p>正在打开教材…</p>
      </div>

      <div v-else-if="detailError" class="detail-error">
        <EmptyState
          icon="alert"
          title="教材加载失败"
          :description="detailErrorHint ? `${detailError}（${detailErrorHint}）` : detailError"
        >
          <button type="button" class="btn btn-primary" @click="retryDetail">
            <AppIcon name="refresh" :size="16" /> 重新加载
          </button>
          <button type="button" class="btn btn-ghost" @click="closeDetail">返回教材库</button>
        </EmptyState>
      </div>

      <div v-else-if="detail" class="detail-body">
        <div class="detail-badges">
          <span class="badge" :class="detail.is_builtin ? 'badge-gold' : 'badge-blue'">
            {{ detail.is_builtin ? '内置示例课文' : '自编教材' }}
          </span>
          <span class="badge" :class="detail.is_active ? 'badge-green' : 'badge-red'">
            {{ detail.is_active ? '启用中' : '已停用' }}
          </span>
          <span class="badge" :class="detail.favorite ? 'badge-green' : 'badge-gray'">
            <AppIcon name="star" :size="11" :filled="Boolean(detail.favorite)" />
            {{ detail.favorite ? '已收藏' : '未收藏' }}
          </span>
        </div>

        <p class="detail-desc" :class="{ 'is-muted': !detail.description }">
          {{ detail.description || '这本教材暂无简介。' }}
        </p>

        <dl class="detail-meta-grid">
          <div class="detail-meta-item">
            <dt>教材来源</dt>
            <dd>{{ textbookSource(detail) }}</dd>
          </div>
          <div class="detail-meta-item">
            <dt>创建时间</dt>
            <dd>{{ detail.created_at ? formatDateTime(detail.created_at) : '—' }}</dd>
          </div>
          <div class="detail-meta-item">
            <dt>最近更新</dt>
            <dd>{{ detail.updated_at ? formatDateTime(detail.updated_at) : '—' }}</dd>
          </div>
          <div class="detail-meta-item">
            <dt>收藏状态</dt>
            <dd>{{ detail.favorite ? '已收藏 · 识别时参与候选词句' : '未收藏 · 收藏后可用于识别' }}</dd>
          </div>
        </dl>

        <section class="reading-panel" aria-label="课文正文">
          <div class="reading-head">
            <h3><AppIcon name="bookOpen" :size="16" /> 课文正文</h3>
            <span v-if="detail.content">{{ detail.content.length }} 字</span>
          </div>
          <div v-if="detail.content" class="reading-body" tabindex="0">{{ detail.content }}</div>
          <div v-else class="reading-empty">
            这本教材还没有正文内容{{ isAdminUser ? '，可点击“编辑教材”补充课文。' : '。' }}
          </div>
        </section>

        <div class="detail-tip">
          <AppIcon name="info" :size="17" />
          <p>阅读正文时如需核对声母、韵母、声调或标点写法，可点击下方“对照盲文表”按分类和关键词查询。</p>
        </div>
      </div>

      <template #footer>
        <div class="detail-foot">
          <button
            type="button"
            class="btn btn-ghost detail-foot-left"
            :disabled="detailLoading"
            @click="openReferenceFromDetail"
          >
            <AppIcon name="braille" :size="16" /> 对照盲文表
          </button>
          <div class="detail-foot-right">
            <button
              v-if="detail"
              type="button"
              class="btn"
              :class="detail.favorite ? 'btn-soft' : 'btn-ghost'"
              :disabled="isFavoritePending(detail.id)"
              @click="toggleFavorite(detail)"
            >
              <span v-if="isFavoritePending(detail.id)" class="spinner spinner-sm"></span>
              <AppIcon v-else name="star" :size="16" :filled="Boolean(detail.favorite)" />
              {{ detail.favorite ? '取消收藏' : '收藏教材' }}
            </button>
            <button v-if="detail && isAdminUser" type="button" class="btn btn-ghost" @click="editFromDetail()">
              <AppIcon name="edit" :size="16" /> 编辑教材
            </button>
            <button type="button" class="btn btn-primary" @click="closeDetail">关闭</button>
          </div>
        </div>
      </template>
    </Modal>

    <!-- 管理员新增 / 编辑表单 -->
    <Modal
      :open="formOpen"
      :title="formMode === 'create' ? '新增教材' : '编辑教材'"
      :eyebrow="formMode === 'create' ? '教材维护 · 管理员' : `教材维护 · #${editingId ?? ''}`"
      width="680px"
      :close-on-backdrop="!formSaving"
      @close="closeForm"
    >
      <div class="form-stack form-body">
        <div v-if="formError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>无法保存教材</strong>
            <p>{{ formError }}</p>
          </div>
        </div>
        <div v-if="formMode === 'edit' && editingIsBuiltin" class="form-alert form-alert-info">
          <AppIcon name="info" :size="18" />
          <div>
            <strong>这是内置示例课文</strong>
            <p>可以修改标题、简介、来源、正文和启用状态；保存后仍保留“内置示例”标记。</p>
          </div>
        </div>

        <label class="field" :class="{ 'field-invalid': formTitleInvalid }">
          <span>教材标题 <em>*</em></span>
          <input
            v-model="form.title"
            type="text"
            :maxlength="TITLE_MAX"
            placeholder="例如：静夜思（示例课文）"
            autocomplete="off"
            :disabled="formSaving"
          />
          <div class="field-foot">
            <small>标题会显示在教材库与识别页的教材选择中，必填。</small>
            <small class="field-counter">{{ form.title.length }} / {{ TITLE_MAX }}</small>
          </div>
        </label>

        <label class="field">
          <span>教材简介</span>
          <textarea
            v-model="form.description"
            rows="2"
            :maxlength="DESCRIPTION_MAX"
            placeholder="一句话说明教材内容或适用场景（可选）"
            :disabled="formSaving"
          ></textarea>
          <div class="field-foot">
            <small>显示在教材卡片与详情中，最多 {{ DESCRIPTION_MAX }} 字。</small>
            <small class="field-counter">{{ form.description.length }} / {{ DESCRIPTION_MAX }}</small>
          </div>
        </label>

        <label class="field">
          <span>教材来源</span>
          <input
            v-model="form.source"
            type="text"
            :maxlength="SOURCE_MAX"
            placeholder="例如：公开出版物、公版古诗整理或管理员自编（可留空）"
            autocomplete="off"
            :disabled="formSaving"
          />
          <div class="field-foot">
            <small>注明资料出处，不整本复制受版权保护的教材；留空时来源统一显示“来源未记录”。</small>
            <small class="field-counter">{{ form.source.length }} / {{ SOURCE_MAX }}</small>
          </div>
        </label>

        <label class="field">
          <span>课文正文</span>
          <textarea
            v-model="form.content"
            class="content-textarea"
            rows="10"
            :maxlength="CONTENT_MAX"
            placeholder="按课文原貌分行填写；正文会用于识别时的候选词句加权。"
            :disabled="formSaving"
          ></textarea>
          <div class="field-foot">
            <small>保留换行，最多 {{ CONTENT_MAX }} 字；收藏并启用后，识别时会从正文中提取候选词句。</small>
            <small class="field-counter">{{ form.content.length }} / {{ CONTENT_MAX }}</small>
          </div>
        </label>

        <div class="field">
          <span>启用状态</span>
          <div class="switch-row">
            <button
              type="button"
              class="switch"
              :class="{ on: form.is_active }"
              role="switch"
              :aria-checked="form.is_active"
              aria-label="启用教材"
              :disabled="formSaving"
              @click="form.is_active = !form.is_active"
            >
              <span></span>
            </button>
            <div class="switch-copy">
              <strong>{{ form.is_active ? '启用教材' : '暂不启用（停用）' }}</strong>
              <small v-if="form.is_active">
                教师可在教材库中查看、收藏，并用于识别候选词句参考。
              </small>
              <small v-else>
                停用后教师不可见，也不能用于识别；管理员可开启“显示停用教材”查找并重新启用。
              </small>
            </div>
          </div>
        </div>

        <p v-if="formMode === 'edit'" class="form-tip">
          <AppIcon name="info" :size="14" />
          如需删除教材，请在教材卡片上使用删除按钮；停用教材不会影响已有的历史识别记录。
        </p>
      </div>

      <template #footer>
        <button type="button" class="btn btn-ghost" :disabled="formSaving" @click="closeForm">取消</button>
        <button type="button" class="btn btn-primary" :disabled="formSaving" @click="submitForm">
          <span v-if="formSaving" class="spinner spinner-sm"></span>
          <AppIcon v-else :name="formMode === 'create' ? 'plus' : 'check'" :size="16" />
          {{ formSaving ? '正在保存…' : formMode === 'create' ? '创建教材' : '保存修改' }}
        </button>
      </template>
    </Modal>

    <!-- 删除确认 -->
    <ConfirmModal
      :open="deleteTarget !== null"
      title="删除教材"
      :message="deleteMessage"
      confirm-text="确认删除"
      :busy="deleting"
      @close="closeDelete"
      @confirm="confirmDelete"
    />
  </div>
</template>

<style scoped>
.textbooks-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.textbooks-page > .page-head {
  margin-bottom: 0;
}

.textbooks-tabs {
  flex-shrink: 0;
}

.seg-control {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px;
  border-radius: 999px;
  background: rgba(23, 38, 31, 0.07);
  border: 1px solid var(--line);
  box-shadow: inset 0 1px 2px rgba(23, 38, 31, 0.05);
}

.seg-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  height: 38px;
  padding: 0 16px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font: inherit;
  font-size: 13.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.18s ease, color 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
}

.seg-btn:hover:not(.is-active) {
  color: var(--green-deep);
  background: rgba(255, 253, 248, 0.55);
}

.seg-btn.is-active {
  background: var(--surface);
  color: var(--green-deep);
  border-color: var(--line);
  box-shadow: 0 2px 8px rgba(23, 38, 31, 0.1);
}

.seg-btn:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 2px;
}

.seg-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--surface-warm);
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.seg-btn.is-active .seg-count {
  background: var(--green-soft);
  color: var(--green-deep);
}

.tab-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* ------------------------------------------------------------------ */
/* 工具栏                                                              */
/* ------------------------------------------------------------------ */

.library-toolbar,
.ref-toolbar {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 18px;
}

.toolbar-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.toolbar-spacer {
  flex: 1 1 auto;
}

.library-search,
.ref-search {
  flex: 1 1 280px;
  max-width: 440px;
  min-width: 220px;
}

.library-search input,
.ref-search input {
  padding-right: 38px;
}

.library-search input::-webkit-search-cancel-button,
.ref-search input::-webkit-search-cancel-button {
  display: none;
  -webkit-appearance: none;
  appearance: none;
}

.search-clear {
  position: absolute;
  right: 7px;
  top: 50%;
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 19px;
  line-height: 1;
  cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease;
}

.search-clear:hover {
  background: var(--surface-warm);
  color: var(--ink);
}

.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 40px;
  padding: 0 14px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink-2);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.18s ease, border-color 0.18s ease, color 0.18s ease, box-shadow 0.18s ease;
}

.filter-chip:hover {
  border-color: rgba(177, 122, 44, 0.45);
  color: var(--gold-deep);
}

.filter-chip.is-active {
  background: var(--gold-soft);
  border-color: rgba(177, 122, 44, 0.38);
  color: var(--gold-deep);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.6);
}

.filter-chip:focus-visible,
.cat-chip:focus-visible,
.switch-label:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 2px;
}

.switch-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 40px;
  padding: 0 12px 0 8px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.16s ease;
}

.switch-label:hover {
  background: rgba(23, 38, 31, 0.055);
}

.switch {
  position: relative;
  flex-shrink: 0;
  width: 38px;
  height: 22px;
  padding: 0;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: rgba(23, 38, 31, 0.12);
  cursor: pointer;
  transition: background 0.18s ease, border-color 0.18s ease;
}

.switch > span {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--surface);
  box-shadow: 0 1px 3px rgba(23, 38, 31, 0.25);
  transition: transform 0.18s cubic-bezier(0.22, 0.8, 0.3, 1), background 0.18s ease;
}

.switch.on {
  background: var(--green);
  border-color: var(--green);
}

.switch.on > span {
  transform: translateX(16px);
  background: #fffdf8;
}

.switch:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.switch:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 2px;
}

.clear-filters {
  padding: 0 11px;
  color: var(--muted);
}

.toolbar-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 10px;
  min-height: 22px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}

.toolbar-meta strong {
  color: var(--ink);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.meta-loading {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--green-deep);
  font-weight: 600;
}

.meta-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 9px;
  border-radius: 999px;
  background: var(--surface-warm);
  color: var(--ink-2);
  font-size: 11.5px;
  font-weight: 600;
}

.meta-hint {
  color: var(--faint);
}

.meta-refresh {
  margin-left: auto;
  flex-shrink: 0;
  width: 30px;
  height: 30px;
  color: var(--muted);
}

.meta-refresh:hover:not(:disabled) {
  color: var(--green-deep);
}

.state-card {
  padding: 6px 0;
}

/* ------------------------------------------------------------------ */
/* 教材卡片                                                            */
/* ------------------------------------------------------------------ */

.book-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 16px;
  transition: opacity 0.18s ease;
}

.book-grid.is-refreshing {
  opacity: 0.62;
  pointer-events: none;
}

.book-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 11px;
  padding: 18px 18px 16px;
  overflow: hidden;
  cursor: pointer;
  transition: transform 0.2s cubic-bezier(0.22, 0.8, 0.3, 1), box-shadow 0.2s ease, border-color 0.2s ease;
}

.book-card::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 0;
  height: 3px;
  background: linear-gradient(90deg, var(--gold), rgba(177, 122, 44, 0));
  opacity: 0.6;
  pointer-events: none;
}

.book-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--shadow);
  border-color: var(--line-strong);
}

.book-card.is-inactive {
  background: linear-gradient(180deg, #fbf8f1, #f6f1e6);
}

.book-card.is-inactive::before {
  background: linear-gradient(90deg, var(--faint), rgba(152, 160, 151, 0));
}

.book-card.is-highlight {
  border-color: rgba(177, 122, 44, 0.68);
  background: linear-gradient(180deg, #fffdf8, #fff8ea);
  box-shadow: 0 0 0 3px rgba(177, 122, 44, 0.18), var(--shadow);
}

.book-card-top {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}

.book-emblem {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 44px;
  height: 44px;
  border-radius: 13px;
}

.book-emblem.is-builtin {
  background: linear-gradient(145deg, #f7ecd7, #f1dfbd);
  color: var(--gold-deep);
  border: 1px solid rgba(177, 122, 44, 0.22);
}

.book-emblem.is-custom {
  background: linear-gradient(145deg, var(--green-soft), #d8e8de);
  color: var(--green-deep);
  border: 1px solid rgba(27, 77, 61, 0.14);
}

.book-heading {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.book-title {
  margin: 0;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 18px;
  font-weight: 700;
  line-height: 1.4;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.book-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.book-badges .badge {
  height: 22px;
  padding: 0 8px;
  font-size: 11px;
}

.fav-btn {
  flex-shrink: 0;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  color: var(--faint);
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.fav-btn:hover:not(:disabled) {
  color: var(--gold-deep);
  background: var(--gold-soft);
  border-color: rgba(177, 122, 44, 0.3);
}

.fav-btn.is-fav {
  color: var(--gold);
  background: var(--gold-soft);
  border-color: rgba(177, 122, 44, 0.28);
}

.fav-btn.is-fav:hover:not(:disabled) {
  color: var(--gold-deep);
}

.book-desc {
  margin: 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.75;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}

.book-desc.is-muted {
  color: var(--faint);
  font-style: italic;
}

.book-excerpt {
  margin: 0;
  padding: 9px 12px;
  border-left: 2px solid rgba(177, 122, 44, 0.45);
  border-radius: 0 10px 10px 0;
  background: rgba(247, 236, 215, 0.42);
  color: var(--ink-2);
  font-family: var(--font-serif);
  font-size: 12.5px;
  line-height: 1.8;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}

.book-foot {
  margin-top: auto;
  padding-top: 11px;
  border-top: 1px dashed var(--line);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.book-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 10px;
  color: var(--faint);
  font-size: 11.5px;
}

.book-meta > span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.book-meta > span.book-source {
  flex: 1 1 100%;
  min-width: 0;
}

.book-source-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.book-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.book-actions .btn {
  padding: 0 11px;
}

.book-actions .read-btn {
  margin-right: auto;
}

.book-actions .delete-btn {
  width: 32px;
  height: 32px;
  border-radius: 10px;
}

.book-actions .btn:disabled {
  cursor: not-allowed;
}

.skeleton-card {
  cursor: default;
  gap: 14px;
}

.skeleton-card:hover {
  transform: none;
  box-shadow: var(--shadow-sm);
  border-color: var(--line);
}

.skeleton-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.skeleton-emblem {
  flex-shrink: 0;
  width: 44px;
  height: 44px;
  border-radius: 13px;
}

.skeleton-lines {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.skeleton-line {
  display: block;
  height: 12px;
  border-radius: 999px;
}

.list-more,
.ref-more {
  display: flex;
  justify-content: center;
  padding: 2px 0 4px;
}

.more-icon {
  transform: rotate(90deg);
}

.list-foot-note {
  margin: 0;
  padding: 4px 0;
  color: var(--faint);
  font-size: 12px;
  text-align: center;
}

/* ------------------------------------------------------------------ */
/* 详情                                                                */
/* ------------------------------------------------------------------ */

.detail-loading {
  min-height: 240px;
}

.loading-block p {
  margin: 0;
}

.detail-loading p {
  margin-top: 12px;
  color: var(--muted);
  font-size: 13px;
}

.detail-error {
  padding: 8px 0 4px;
}

.detail-body {
  display: flex;
  flex-direction: column;
  gap: 15px;
}

.detail-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.detail-desc {
  margin: 0;
  color: var(--ink-2);
  font-size: 14px;
  line-height: 1.85;
  overflow-wrap: anywhere;
}

.detail-desc.is-muted {
  color: var(--faint);
  font-style: italic;
}

.detail-meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 10px;
  margin: 0;
}

.detail-meta-item {
  min-width: 0;
  padding: 9px 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-soft);
}

.detail-meta-item dt {
  margin-bottom: 3px;
  color: var(--faint);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.detail-meta-item dd {
  margin: 0;
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.reading-panel {
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: linear-gradient(180deg, #fffdf8, #fbf7ee);
}

.reading-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 11px 16px;
  border-bottom: 1px solid var(--line);
  background: rgba(243, 236, 221, 0.48);
}

.reading-head h3 {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 14.5px;
  font-weight: 700;
}

.reading-head h3 .app-icon {
  color: var(--gold-deep);
}

.reading-head > span {
  color: var(--faint);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}

.reading-body {
  max-height: min(44vh, 440px);
  overflow-y: auto;
  padding: 20px 22px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 15.5px;
  line-height: 2;
  letter-spacing: 0.015em;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  scrollbar-width: thin;
  outline: none;
}

.reading-body:focus-visible {
  box-shadow: inset 0 0 0 2px rgba(27, 77, 61, 0.25);
}

.reading-empty {
  padding: 28px 22px;
  color: var(--muted);
  font-size: 13.5px;
  line-height: 1.8;
  text-align: center;
}

.detail-tip {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 11px 13px;
  border-radius: 13px;
  background: var(--green-soft);
  color: var(--green-deep);
  font-size: 12px;
  line-height: 1.75;
}

.detail-tip .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.detail-tip p {
  margin: 0;
}

.detail-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  width: 100%;
}

.detail-foot-left {
  margin-right: auto;
}

.detail-foot-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-left: auto;
}

/* ------------------------------------------------------------------ */
/* 盲文对照表                                                          */
/* ------------------------------------------------------------------ */

.ref-legend {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 11px 5px 8px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-soft);
}

.legend-cell {
  display: inline-grid;
  grid-template-columns: repeat(2, 12px);
  gap: 2px 8px;
  color: var(--gold-deep);
  font-size: 9.5px;
  font-weight: 700;
  line-height: 1.25;
  text-align: center;
}

.legend-text {
  display: flex;
  flex-direction: column;
  gap: 1px;
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.35;
}

.legend-text small {
  color: var(--faint);
  font-size: 10px;
  font-weight: 500;
}

.cat-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.cat-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 33px;
  padding: 0 12px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink-2);
  font: inherit;
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
}

.cat-chip:hover {
  border-color: rgba(27, 77, 61, 0.35);
  color: var(--green-deep);
}

.cat-chip.is-active {
  background: var(--green);
  border-color: var(--green);
  color: #f7f2e6;
  box-shadow: 0 2px 6px rgba(27, 77, 61, 0.2);
}

.cat-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: rgba(23, 38, 31, 0.07);
  color: inherit;
  font-size: 10.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.cat-chip.is-active .cat-count {
  background: rgba(255, 253, 248, 0.18);
}

.cat-placeholder {
  color: var(--faint);
  font-size: 12px;
}

.ref-content {
  display: flex;
  flex-direction: column;
  gap: 12px;
  transition: opacity 0.18s ease;
}

.ref-content.is-refreshing {
  opacity: 0.6;
  pointer-events: none;
}

.ref-table-card {
  overflow: hidden;
}

.ref-table-wrap {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

.reference-table {
  min-width: 900px;
}

.reference-table th {
  padding: 11px 14px;
  white-space: nowrap;
}

.reference-table td {
  padding: 12px 14px;
  vertical-align: middle;
}

.reference-table th:first-child,
.reference-table td:first-child {
  padding-left: 18px;
}

.reference-table th:last-child,
.reference-table td:last-child {
  padding-right: 18px;
}

.braille-td {
  width: 122px;
}

.braille-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}

.braille-cell {
  display: inline-grid;
  grid-template-columns: repeat(2, 9px);
  grid-template-rows: repeat(3, 9px);
  gap: 4px 7px;
  flex-shrink: 0;
  padding: 8px 9px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #fffdf8;
  box-shadow: inset 0 1px 2px rgba(23, 38, 31, 0.04);
}

.b-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: rgba(23, 38, 31, 0.09);
}

.b-dot.is-on {
  background: radial-gradient(circle at 34% 28%, #4a8f76 0%, #1b4d3d 68%, #12362b 100%);
  box-shadow: 0 1px 2px rgba(18, 54, 43, 0.35);
}

.braille-dots-text {
  color: var(--faint);
  font-size: 10.5px;
  line-height: 1.3;
  white-space: nowrap;
}

.braille-fallback {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  min-height: 48px;
  padding: 6px;
  border: 1px dashed var(--line-strong);
  border-radius: 10px;
  background: var(--surface-warm);
  color: var(--ink-2);
  font-size: 11.5px;
}

.ref-code {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 7px;
  background: var(--surface-warm);
  color: var(--green-deep);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.meaning-td {
  min-width: 150px;
  max-width: 260px;
  color: var(--ink);
  font-weight: 600;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.note-td {
  min-width: 150px;
  max-width: 250px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.category-badge {
  height: auto;
  min-height: 24px;
  padding: 3px 9px;
  line-height: 1.5;
  text-align: left;
  white-space: normal;
}

.status-badge {
  height: auto;
  min-height: 24px;
  padding: 3px 9px;
  line-height: 1.5;
  white-space: normal;
}

.auto-badge {
  white-space: nowrap;
}

.ref-card-list {
  display: none;
  gap: 12px;
}

.ref-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 15px 16px;
}

.ref-card-head {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 11px;
}

.ref-card-title {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}

.ref-card-title strong {
  color: var(--ink);
  font-size: 14px;
  font-weight: 600;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.ref-card-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ref-card-note {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 0;
  padding-top: 9px;
  border-top: 1px dashed var(--line);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.ref-card-note .app-icon {
  flex-shrink: 0;
  margin-top: 3px;
  color: var(--faint);
}

/* ------------------------------------------------------------------ */
/* 表单                                                                */
/* ------------------------------------------------------------------ */

.form-body {
  gap: 15px;
}

.field-foot {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.field-foot > small {
  flex: 1;
  min-width: 0;
}

.field-foot .field-counter {
  flex-shrink: 0;
  color: var(--faint);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.field textarea.content-textarea {
  min-height: 220px;
  resize: vertical;
  font-family: var(--font-serif);
  font-size: 14.5px;
  line-height: 1.9;
}

.field-invalid input {
  border-color: rgba(176, 69, 56, 0.7);
  background: #fffbf9;
}

.field-invalid input:focus {
  border-color: var(--danger);
  box-shadow: 0 0 0 3px rgba(176, 69, 56, 0.12);
}

.switch-row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface-soft);
}

.switch-row .switch {
  margin-top: 1px;
}

.switch-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.switch-copy strong {
  color: var(--ink);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
}

.switch-copy small {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

.form-tip {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 0;
  color: var(--faint);
  font-size: 11.5px;
  line-height: 1.65;
}

.form-tip .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

/* ------------------------------------------------------------------ */
/* 响应式                                                              */
/* ------------------------------------------------------------------ */

@media (max-width: 1024px) {
  .book-grid {
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  }
}

@media (max-width: 900px) {
  .ref-table-card {
    display: none;
  }

  .ref-card-list {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .textbooks-page {
    gap: 16px;
  }

  .textbooks-tabs {
    width: 100%;
  }

  .seg-control {
    width: 100%;
  }

  .seg-btn {
    flex: 1;
    height: 38px;
    padding: 0 10px;
  }

  .library-toolbar,
  .ref-toolbar {
    gap: 10px;
    padding: 13px 13px 12px;
  }

  .library-search,
  .ref-search {
    flex: 1 1 100%;
    max-width: none;
  }

  .filter-chip,
  .switch-label {
    height: 38px;
  }

  .book-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }

  .book-card {
    padding: 15px 15px 14px;
  }

  .book-title {
    font-size: 17px;
  }

  .detail-meta-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .reading-head {
    padding: 10px 13px;
  }

  .reading-body {
    max-height: 42vh;
    padding: 16px;
    font-size: 16px;
    line-height: 1.95;
  }

  .detail-foot {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
  }

  .detail-foot-left {
    justify-content: center;
    margin-right: 0;
  }

  .detail-foot-right {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    margin-left: 0;
  }

  .detail-foot-right .btn {
    width: 100%;
    padding: 0 10px;
  }

  .detail-foot-right .btn:last-child:nth-child(odd) {
    grid-column: 1 / -1;
  }

  .ref-card {
    padding: 14px;
  }

  .ref-card-head .auto-badge {
    margin-left: 0;
  }

  .field-foot {
    flex-direction: column;
    gap: 2px;
  }

  .field-foot .field-counter {
    align-self: flex-end;
  }

  .field textarea.content-textarea {
    min-height: 190px;
  }
}
</style>
