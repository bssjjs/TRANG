<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api, ApiError, errorHint, errorMessage } from '../api'
import { auth, isAdmin, refreshMe } from '../auth'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import Modal from '../components/Modal.vue'
import { navigate } from '../router'
import type { Role, User } from '../types'
import { toast } from '../ui'
import { debounce, formatDateTime, initialOf, roleLabel } from '../util'

const PAGE_SIZE = 10
const USERNAME_RE = /^[A-Za-z0-9_.-]+$/
const USERNAME_MIN = 3
const USERNAME_MAX = 32
const DISPLAY_NAME_MAX = 50
const PASSWORD_MIN_BYTES = 8
const PASSWORD_MAX_BYTES = 72

interface UsersPayload {
  items: User[]
  total: number
}

interface UserPasswordPayload {
  user: User
  initial_password: string
}

interface SecretResult {
  mode: 'create' | 'reset'
  user: User
  password: string
}

const admin = computed(() => isAdmin())

const loading = ref(true)
const loadError = ref('')
const loadErrorHint = ref('')
const forbidden = ref(false)
const items = ref<User[]>([])
const total = ref(0)
const page = ref(1)

const filters = reactive({
  q: '',
  role: '' as '' | Role,
  is_active: '' as '' | 'true' | 'false',
})

const createOpen = ref(false)
const createSaving = ref(false)
const createError = ref('')
const createErrorHint = ref('')
const createForm = reactive({
  username: '',
  display_name: '',
  role: 'teacher' as Role,
  password: '',
})
const showCreatePassword = ref(false)

const editOpen = ref(false)
const editSaving = ref(false)
const editError = ref('')
const editErrorHint = ref('')
const editTarget = ref<User | null>(null)
const editForm = reactive({
  display_name: '',
  role: 'teacher' as Role,
  is_active: true,
})

const resetOpen = ref(false)
const resetSaving = ref(false)
const resetError = ref('')
const resetErrorHint = ref('')
const resetTarget = ref<User | null>(null)
const resetForm = reactive({ password: '' })
const showResetPassword = ref(false)

// 初始密码只在响应中出现一次：关闭结果卡片时立即清空，不写入任何持久化存储
const secret = ref<SecretResult | null>(null)
const secretTitle = ref('初始密码')
const secretSelfReset = ref(false)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const pagedItems = computed(() => items.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE))
const hasActiveFilters = computed(() => Boolean(filters.q.trim() || filters.role || filters.is_active))
const loadErrorDescription = computed(() =>
  loadErrorHint.value ? `${loadError.value}（${loadErrorHint.value}）` : loadError.value,
)
const isSelfEdit = computed(() => editTarget.value !== null && editTarget.value.id === auth.user?.id)
const isSelfReset = computed(() => resetTarget.value !== null && resetTarget.value.id === auth.user?.id)
const editDirty = computed(() => {
  const target = editTarget.value
  if (!target) return false
  if (editForm.display_name.trim() !== target.display_name) return true
  if (isSelfEdit.value) return false
  return editForm.role !== target.role || editForm.is_active !== target.is_active
})

function charLength(value: string): number {
  return Array.from(value).length
}

function byteLength(value: string): number {
  return new TextEncoder().encode(value).length
}

function validateCustomPassword(raw: string, label: string): string {
  if (!raw) return ''
  if (!raw.trim()) return `${label}不能全部为空格，请设置 8–72 字节的密码。`
  const bytes = byteLength(raw)
  if (bytes < PASSWORD_MIN_BYTES) {
    return `${label}至少需要 ${PASSWORD_MIN_BYTES} 字节（一个汉字通常占 3 字节），当前为 ${bytes} 字节。`
  }
  if (bytes > PASSWORD_MAX_BYTES) {
    return `${label}不能超过 ${PASSWORD_MAX_BYTES} 字节（一个汉字通常占 3 字节），当前为 ${bytes} 字节。`
  }
  return ''
}

function buildQuery(): string {
  const params = new URLSearchParams()
  const keyword = filters.q.trim()
  if (keyword) params.set('q', keyword)
  if (filters.role) params.set('role', filters.role)
  if (filters.is_active) params.set('is_active', filters.is_active)
  const query = params.toString()
  return query ? `/users?${query}` : '/users'
}

function matchesFilters(user: User): boolean {
  if (filters.role && user.role !== filters.role) return false
  if (filters.is_active === 'true' && !user.is_active) return false
  if (filters.is_active === 'false' && user.is_active) return false
  const keyword = filters.q.trim().toLowerCase()
  if (!keyword) return true
  return user.username.toLowerCase().includes(keyword) || user.display_name.toLowerCase().includes(keyword)
}

let loadSeq = 0

async function loadUsers(): Promise<void> {
  // 管理员重置自己的密码后当前令牌已失效；结果卡片关闭前不再发请求，避免提前触发 401 退出而丢失密码卡片
  if (secret.value && secretSelfReset.value) return
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  loadErrorHint.value = ''
  try {
    const result = await api.get<UsersPayload>(buildQuery())
    if (seq !== loadSeq) return
    forbidden.value = false
    items.value = result.items
    total.value = typeof result.total === 'number' ? result.total : result.items.length
    if (page.value > totalPages.value) page.value = totalPages.value
    if (page.value < 1) page.value = 1
  } catch (error) {
    if (seq !== loadSeq) return
    items.value = []
    total.value = 0
    if (error instanceof ApiError && error.status === 403) {
      forbidden.value = true
      loadError.value = ''
      loadErrorHint.value = ''
      createOpen.value = false
      editOpen.value = false
      resetOpen.value = false
      return
    }
    loadError.value = errorMessage(error)
    loadErrorHint.value = errorHint(error)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

const debouncedSearch = debounce(() => {
  if (secret.value && secretSelfReset.value) return
  page.value = 1
  void loadUsers()
}, 280)

function onSearchInput(): void {
  debouncedSearch()
}

function applyFilters(): void {
  page.value = 1
  void loadUsers()
}

function clearFilters(): void {
  filters.q = ''
  filters.role = ''
  filters.is_active = ''
  page.value = 1
  void loadUsers()
}

function goPage(delta: number): void {
  const next = page.value + delta
  if (next < 1 || next > totalPages.value) return
  page.value = next
}

function openCreate(): void {
  if (!admin.value || secret.value) return
  createForm.username = ''
  createForm.display_name = ''
  createForm.role = 'teacher'
  createForm.password = ''
  showCreatePassword.value = false
  createError.value = ''
  createErrorHint.value = ''
  createOpen.value = true
}

function closeCreate(): void {
  if (createSaving.value) return
  createOpen.value = false
  createForm.password = ''
  showCreatePassword.value = false
}

function validateCreate(): string {
  const username = createForm.username.trim()
  if (!username) return '请填写用户名。'
  if (username.length < USERNAME_MIN || username.length > USERNAME_MAX) {
    return `用户名长度需为 ${USERNAME_MIN}–${USERNAME_MAX} 位。`
  }
  if (!USERNAME_RE.test(username)) return '用户名只能包含字母、数字、下划线（_）、点（.）和连字符（-）。'
  const displayName = createForm.display_name.trim()
  if (!displayName) return '请填写显示名。'
  if (charLength(displayName) > DISPLAY_NAME_MAX) return `显示名不能超过 ${DISPLAY_NAME_MAX} 个字符。`
  return validateCustomPassword(createForm.password, '初始密码')
}

async function submitCreate(): Promise<void> {
  if (createSaving.value || !admin.value) return
  createError.value = ''
  createErrorHint.value = ''
  const invalid = validateCreate()
  if (invalid) {
    createError.value = invalid
    return
  }
  const payload: { username: string; display_name: string; role: Role; password?: string } = {
    username: createForm.username.trim(),
    display_name: createForm.display_name.trim(),
    role: createForm.role,
  }
  if (createForm.password) payload.password = createForm.password
  createSaving.value = true
  try {
    const result = await api.post<UserPasswordPayload>('/users', payload)
    createOpen.value = false
    createForm.password = ''
    showCreatePassword.value = false
    secretTitle.value = '账号已创建'
    secretSelfReset.value = false
    secret.value = { mode: 'create', user: result.user, password: result.initial_password }
    const cleared = hasActiveFilters.value && !matchesFilters(result.user)
    if (cleared) {
      filters.q = ''
      filters.role = ''
      filters.is_active = ''
    }
    toast(cleared ? '账号已创建，已清除筛选以便查看' : '账号已创建', 'success')
    await loadUsers()
    if (!loadError.value && !forbidden.value) page.value = totalPages.value
  } catch (error) {
    createError.value = errorMessage(error)
    createErrorHint.value = errorHint(error)
  } finally {
    createSaving.value = false
  }
}

function openEdit(user: User): void {
  if (!admin.value || secret.value) return
  editTarget.value = user
  editForm.display_name = user.display_name
  editForm.role = user.role
  editForm.is_active = user.is_active
  editError.value = ''
  editErrorHint.value = ''
  editOpen.value = true
}

function closeEdit(): void {
  if (editSaving.value) return
  editOpen.value = false
}

function validateEdit(): string {
  const displayName = editForm.display_name.trim()
  if (!displayName) return '请填写显示名。'
  if (charLength(displayName) > DISPLAY_NAME_MAX) return `显示名不能超过 ${DISPLAY_NAME_MAX} 个字符。`
  return ''
}

async function submitEdit(): Promise<void> {
  const target = editTarget.value
  if (!target || editSaving.value || !admin.value) return
  editError.value = ''
  editErrorHint.value = ''
  const invalid = validateEdit()
  if (invalid) {
    editError.value = invalid
    return
  }
  const self = target.id === auth.user?.id
  const payload: { display_name?: string; role?: Role; is_active?: boolean } = {}
  const displayName = editForm.display_name.trim()
  if (displayName !== target.display_name) payload.display_name = displayName
  if (!self) {
    if (editForm.role !== target.role) payload.role = editForm.role
    if (editForm.is_active !== target.is_active) payload.is_active = editForm.is_active
  }
  if (Object.keys(payload).length === 0) {
    editOpen.value = false
    toast('没有需要保存的修改', 'info')
    return
  }
  editSaving.value = true
  try {
    await api.patch<{ user: User }>(`/users/${target.id}`, payload)
    editOpen.value = false
    if (self) {
      // 显示名会出现在侧栏、批改人与操作记录中，刷新当前登录信息让界面同步更新
      const me = await refreshMe()
      if (!me) return
    }
    toast('账号信息已更新', 'success')
    await loadUsers()
  } catch (error) {
    editError.value = errorMessage(error)
    editErrorHint.value = errorHint(error)
  } finally {
    editSaving.value = false
  }
}

function openReset(user: User): void {
  if (!admin.value || secret.value) return
  resetTarget.value = user
  resetForm.password = ''
  showResetPassword.value = false
  resetError.value = ''
  resetErrorHint.value = ''
  resetOpen.value = true
}

function closeReset(): void {
  if (resetSaving.value) return
  resetOpen.value = false
  resetForm.password = ''
  showResetPassword.value = false
}

async function submitReset(): Promise<void> {
  const target = resetTarget.value
  if (!target || resetSaving.value || !admin.value) return
  resetError.value = ''
  resetErrorHint.value = ''
  const invalid = validateCustomPassword(resetForm.password, '新密码')
  if (invalid) {
    resetError.value = invalid
    return
  }
  const self = target.id === auth.user?.id
  resetSaving.value = true
  try {
    const result = resetForm.password
      ? await api.post<UserPasswordPayload>(`/users/${target.id}/reset-password`, { password: resetForm.password })
      : await api.post<UserPasswordPayload>(`/users/${target.id}/reset-password`)
    resetOpen.value = false
    resetForm.password = ''
    showResetPassword.value = false
    secretTitle.value = '密码已重置'
    secretSelfReset.value = self
    secret.value = { mode: 'reset', user: result.user, password: result.initial_password }
    if (self) {
      toast('密码已重置，请保存新密码后重新登录', 'success', 4500)
    } else {
      toast('密码已重置，该账号下次登录须修改密码', 'success')
      await loadUsers()
    }
  } catch (error) {
    resetError.value = errorMessage(error)
    resetErrorHint.value = errorHint(error)
  } finally {
    resetSaving.value = false
  }
}

function closeSecret(): void {
  const current = secret.value
  // 立即从内存与页面移除密码，避免关闭后再次查看
  secret.value = null
  if (!current) return
  if (secretSelfReset.value) {
    // 保留标记直到下一次展示，避免关闭动画期间底部按钮文案跳变；重复点击不会重复触发
    // 当前账号的密码已重置、旧令牌已失效：刷新登录态会清理本地会话并回到登录页
    void refreshMe()
  }
}

async function writeClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    /* 非安全上下文或浏览器拒绝时尝试回退方案 */
  }
  try {
    const textarea = document.createElement('textarea')
    textarea.value = text
    textarea.setAttribute('readonly', '')
    textarea.style.position = 'fixed'
    textarea.style.top = '0'
    textarea.style.left = '-9999px'
    textarea.style.opacity = '0'
    document.body.appendChild(textarea)
    textarea.focus()
    textarea.select()
    textarea.setSelectionRange(0, textarea.value.length)
    const ok = document.execCommand('copy')
    textarea.remove()
    return ok
  } catch {
    return false
  }
}

async function copySecretPassword(): Promise<void> {
  const current = secret.value
  if (!current) return
  const ok = await writeClipboard(current.password)
  toast(ok ? '密码已复制到剪贴板' : '复制失败，请手动选中密码复制', ok ? 'success' : 'error')
}

async function copySecretAccount(): Promise<void> {
  const current = secret.value
  if (!current) return
  const label = current.mode === 'create' ? '初始密码' : '新密码'
  const text = `用户名：${current.user.username}\n显示名：${current.user.display_name}\n${label}：${current.password}`
  const ok = await writeClipboard(text)
  toast(ok ? '账号信息已复制到剪贴板' : '复制失败，请手动选中密码复制', ok ? 'success' : 'error')
}

watch(admin, (value) => {
  if (value) return
  createOpen.value = false
  editOpen.value = false
  resetOpen.value = false
  secret.value = null
  secretSelfReset.value = false
})

onMounted(() => {
  void loadUsers()
})
</script>

<template>
  <div class="page users-page">
    <div class="page-head">
      <div class="page-head-main">
        <p class="eyebrow">账号与权限</p>
        <h1 class="page-title">账号管理，<em>把好系统的每一道门</em></h1>
        <p class="page-desc">
          仅管理员可创建、停用账号并重置密码；学生不登录系统，没有账号。系统只区分管理员与教师两种角色，这里是所有登录入口的集中管理处。
        </p>
      </div>
      <div v-if="!forbidden" class="page-actions">
        <button class="btn btn-ghost" type="button" :disabled="loading" @click="loadUsers">
          <AppIcon name="refresh" :size="16" />
          刷新
        </button>
        <button v-if="admin" class="btn btn-primary" type="button" @click="openCreate">
          <AppIcon name="plus" :size="17" />
          新增账号
        </button>
      </div>
    </div>

    <div v-if="forbidden" class="card card-pad">
      <EmptyState
        icon="lock"
        title="没有权限访问账号管理"
        description="账号管理仅对管理员开放，教师账号无法查看或修改其他账号。请使用管理员账号登录后再试。"
      >
        <button class="btn btn-primary" type="button" @click="navigate('/')">
          <AppIcon name="back" :size="16" />
          返回工作台
        </button>
      </EmptyState>
    </div>

    <template v-else>
      <div class="card filter-card">
        <div class="search-box filter-search">
          <AppIcon name="search" :size="16" />
          <input
            v-model="filters.q"
            type="search"
            placeholder="搜索用户名或显示名…"
            aria-label="搜索账号"
            @input="onSearchInput"
          />
        </div>
        <label class="filter-select">
          <span>角色</span>
          <select v-model="filters.role" class="select-sm" aria-label="按角色筛选" @change="applyFilters">
            <option value="">全部角色</option>
            <option value="admin">管理员</option>
            <option value="teacher">教师</option>
          </select>
        </label>
        <label class="filter-select">
          <span>状态</span>
          <select v-model="filters.is_active" class="select-sm" aria-label="按状态筛选" @change="applyFilters">
            <option value="">全部状态</option>
            <option value="true">启用</option>
            <option value="false">停用</option>
          </select>
        </label>
        <button v-if="hasActiveFilters" class="btn btn-sm btn-ghost clear-btn" type="button" @click="clearFilters">
          <AppIcon name="close" :size="14" />
          清除筛选
        </button>
      </div>

      <div class="list-meta">
        <span v-if="loading && items.length === 0">正在加载账号…</span>
        <span v-else-if="loadError">账号列表暂时无法加载</span>
        <span v-else-if="total > 0">
          共 <strong>{{ total }}</strong> 个账号 · 第 {{ page }} / {{ totalPages }} 页
        </span>
        <span v-else-if="hasActiveFilters">没有符合条件的账号</span>
        <span v-else>还没有账号</span>
        <span v-if="total > 0 && !loadError" class="list-meta-range">
          当前显示第 {{ (page - 1) * PAGE_SIZE + 1 }}–{{ Math.min(page * PAGE_SIZE, total) }} 条
        </span>
      </div>

      <div v-if="loadError" class="card card-pad">
        <EmptyState icon="alert" title="账号列表加载失败" :description="loadErrorDescription">
          <button class="btn btn-primary" type="button" @click="loadUsers">
            <AppIcon name="refresh" :size="16" />
            重新加载
          </button>
        </EmptyState>
      </div>

      <div v-else class="card table-card">
        <div v-if="loading && items.length === 0" class="list-loading">
          <span class="spinner"></span>
          正在加载账号…
        </div>

        <EmptyState
          v-else-if="pagedItems.length === 0"
          icon="users"
          :title="hasActiveFilters ? '没有符合条件的账号' : '还没有账号'"
          :description="
            hasActiveFilters
              ? '换一个关键词或筛选条件再试试，也可以清空筛选查看全部账号。'
              : '创建管理员或教师账号后，它们会显示在这里。'
          "
        >
          <button v-if="hasActiveFilters" class="btn btn-ghost" type="button" @click="clearFilters">清除筛选</button>
          <button v-if="admin" class="btn btn-primary" type="button" @click="openCreate">
            <AppIcon name="plus" :size="16" />
            新增账号
          </button>
        </EmptyState>

        <div v-else class="table-wrap" :class="{ 'is-refreshing': loading }">
          <table class="data-table users-table">
            <thead>
              <tr>
                <th>账号</th>
                <th>角色</th>
                <th>状态</th>
                <th>最近登录</th>
                <th>创建时间</th>
                <th class="th-actions">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="user in pagedItems"
                :key="user.id"
                :class="{ 'row-self': user.id === auth.user?.id, 'row-inactive': !user.is_active }"
              >
                <td>
                  <div class="user-cell">
                    <span class="mini-avatar" :class="user.role === 'admin' ? 'avatar-admin' : 'avatar-teacher'">
                      {{ initialOf(user.display_name) }}
                    </span>
                    <div class="user-cell-text">
                      <div class="cell-strong name-line">
                        <span class="name-text">{{ user.display_name }}</span>
                        <span v-if="user.id === auth.user?.id" class="badge badge-green self-badge">当前账号</span>
                      </div>
                      <div class="cell-sub mono-username">{{ user.username }}</div>
                    </div>
                  </div>
                </td>
                <td>
                  <span class="badge" :class="user.role === 'admin' ? 'badge-gold' : 'badge-blue'">
                    <AppIcon :name="user.role === 'admin' ? 'shield' : 'bookOpen'" :size="12" />
                    {{ roleLabel(user.role) }}
                  </span>
                </td>
                <td>
                  <div class="status-stack">
                    <span class="badge" :class="user.is_active ? 'badge-green' : 'badge-gray'">
                      <span class="badge-dot"></span>
                      {{ user.is_active ? '启用' : '停用' }}
                    </span>
                    <span v-if="user.must_change_password" class="badge badge-amber">需首次改密</span>
                  </div>
                </td>
                <td>
                  <div v-if="user.last_login_at" class="cell-strong time-main">
                    {{ formatDateTime(user.last_login_at) }}
                  </div>
                  <span v-else class="muted-dash">从未登录</span>
                </td>
                <td>
                  <div class="time-main">{{ formatDateTime(user.created_at) }}</div>
                </td>
                <td class="td-actions">
                  <button
                    class="btn btn-sm btn-soft"
                    type="button"
                    :aria-label="`编辑账号 ${user.username}`"
                    @click="openEdit(user)"
                  >
                    <AppIcon name="edit" :size="14" />
                    编辑
                  </button>
                  <button
                    class="btn btn-sm btn-ghost key-btn"
                    type="button"
                    :aria-label="`重置 ${user.username} 的密码`"
                    @click="openReset(user)"
                  >
                    <AppIcon name="key" :size="14" />
                    重置密码
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="totalPages > 1" class="pagination">
          <button class="btn btn-sm btn-ghost" type="button" :disabled="page <= 1 || loading" @click="goPage(-1)">
            <AppIcon name="back" :size="15" />
            上一页
          </button>
          <span>第 {{ page }} / {{ totalPages }} 页</span>
          <button class="btn btn-sm btn-ghost" type="button" :disabled="page >= totalPages || loading" @click="goPage(1)">
            下一页
            <AppIcon name="arrowRight" :size="15" />
          </button>
        </div>
      </div>
    </template>

    <!-- 新增账号 -->
    <Modal
      :open="createOpen"
      title="新增账号"
      eyebrow="账号管理"
      width="620px"
      :close-on-backdrop="!createSaving"
      @close="closeCreate"
    >
      <form class="form-stack" novalidate @submit.prevent="submitCreate">
        <p class="form-note">
          <AppIcon name="shield" :size="16" />
          <span>系统只有管理员与教师两种角色，学生不登录系统、没有账号。新账号首次登录时必须修改初始密码。</span>
        </p>

        <label class="field">
          <span>用户名 <em>*</em></span>
          <input
            v-model="createForm.username"
            type="text"
            maxlength="32"
            placeholder="例如：teacher01"
            autocomplete="off"
            spellcheck="false"
            :disabled="createSaving"
          />
          <small>3–32 位，只能包含字母、数字、下划线（_）、点（.）和连字符（-）；用于登录，创建后不可修改。</small>
        </label>

        <div class="field-row">
          <label class="field">
            <span>显示名 <em>*</em></span>
            <input
              v-model="createForm.display_name"
              type="text"
              maxlength="50"
              placeholder="例如：王老师"
              autocomplete="off"
              :disabled="createSaving"
            />
          </label>
          <label class="field">
            <span>角色 <em>*</em></span>
            <select v-model="createForm.role" :disabled="createSaving">
              <option value="teacher">教师</option>
              <option value="admin">管理员</option>
            </select>
          </label>
        </div>
        <p class="role-hint">
          <AppIcon name="info" :size="13" />
          <span v-if="createForm.role === 'admin'">
            管理员可管理账号与学生档案，并使用全部业务功能；请谨慎授予，系统中必须至少保留一位启用中的管理员。
          </span>
          <span v-else>
            教师可使用识别、作业批改、查看学生与教材等教学功能，不能管理账号，也不能新增、修改或删除学生档案。
          </span>
        </p>

        <label class="field">
          <span>初始密码（可选）</span>
          <div class="input-wrap">
            <input
              v-model="createForm.password"
              :type="showCreatePassword ? 'text' : 'password'"
              maxlength="200"
              placeholder="留空则自动生成 12 位随机密码"
              autocomplete="new-password"
              :disabled="createSaving"
            />
            <button
              class="input-action"
              type="button"
              :aria-label="showCreatePassword ? '隐藏密码' : '显示密码'"
              :title="showCreatePassword ? '隐藏密码' : '显示密码'"
              @click="showCreatePassword = !showCreatePassword"
            >
              <AppIcon :name="showCreatePassword ? 'eyeOff' : 'eye'" :size="17" />
            </button>
          </div>
          <small>8–72 字节（UTF-8，一个汉字通常占 3 字节）；留空由系统自动生成安全随机密码。无论是否自定义，首次登录都须修改密码。</small>
        </label>

        <div v-if="createError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>无法创建账号</strong>
            <p>{{ createError }}</p>
            <p v-if="createErrorHint" class="form-hint">{{ createErrorHint }}</p>
          </div>
        </div>

        <button class="visually-hidden" type="submit" tabindex="-1" aria-hidden="true">创建账号</button>
      </form>
      <template #footer>
        <button class="btn btn-ghost" type="button" :disabled="createSaving" @click="closeCreate">取消</button>
        <button class="btn btn-primary" type="button" :disabled="createSaving" @click="submitCreate">
          <span v-if="createSaving" class="spinner spinner-sm spinner-light"></span>
          <AppIcon v-else name="plus" :size="16" />
          {{ createSaving ? '正在创建…' : '创建账号' }}
        </button>
      </template>
    </Modal>

    <!-- 编辑账号 -->
    <Modal
      :open="editOpen"
      title="编辑账号"
      eyebrow="账号管理"
      width="600px"
      :close-on-backdrop="!editSaving"
      @close="closeEdit"
    >
      <form v-if="editTarget" class="form-stack" novalidate @submit.prevent="submitEdit">
        <div class="account-summary">
          <span class="mini-avatar" :class="editTarget.role === 'admin' ? 'avatar-admin' : 'avatar-teacher'">
            {{ initialOf(editTarget.display_name) }}
          </span>
          <div class="account-summary-text">
            <div class="account-summary-name">
              {{ editTarget.display_name }}
              <span v-if="isSelfEdit" class="badge badge-green self-badge">当前账号</span>
            </div>
            <div class="account-summary-meta">
              用户名 <code class="mono-username">{{ editTarget.username }}</code>
              <span class="dot-sep">·</span>
              创建于 {{ formatDateTime(editTarget.created_at) }}
            </div>
          </div>
        </div>

        <label class="field">
          <span>显示名 <em>*</em></span>
          <input
            v-model="editForm.display_name"
            type="text"
            maxlength="50"
            placeholder="例如：王老师"
            autocomplete="off"
            :disabled="editSaving"
          />
          <small>显示名会出现在侧栏、批改人与操作记录中；用户名用于登录，创建后不可修改。</small>
        </label>

        <div class="field-row">
          <label class="field">
            <span>角色 <em>*</em></span>
            <select v-model="editForm.role" :disabled="editSaving || isSelfEdit">
              <option value="teacher">教师</option>
              <option value="admin">管理员</option>
            </select>
            <small v-if="isSelfEdit">当前登录账号不能修改角色，避免误降级后失去管理权限；请让另一位管理员操作。</small>
            <small v-else>降级为教师后，该账号会立即失去账号管理与学生维护权限，已签发的登录状态也会失效。</small>
          </label>
          <label class="field">
            <span>账号状态 <em>*</em></span>
            <select v-model="editForm.is_active" :disabled="editSaving || isSelfEdit">
              <option :value="true">启用</option>
              <option :value="false">停用</option>
            </select>
            <small v-if="isSelfEdit">当前登录账号不能停用；如需停用，请让另一位管理员操作。</small>
            <small v-else>停用后该账号无法登录，已签发的登录状态会立即失效；历史业务记录仍会保留。</small>
          </label>
        </div>

        <div v-if="isSelfEdit" class="form-alert form-alert-info">
          <AppIcon name="shield" :size="18" />
          <div>
            <strong>正在编辑当前登录账号</strong>
            <p>你可以修改自己的显示名；角色与启用状态已锁定。保存后侧栏中的账号信息会自动刷新。</p>
          </div>
        </div>

        <div v-if="editError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>无法保存修改</strong>
            <p>{{ editError }}</p>
            <p v-if="editErrorHint" class="form-hint">{{ editErrorHint }}</p>
          </div>
        </div>

        <button class="visually-hidden" type="submit" tabindex="-1" aria-hidden="true">保存修改</button>
      </form>
      <template #footer>
        <button class="btn btn-ghost" type="button" :disabled="editSaving" @click="closeEdit">取消</button>
        <button class="btn btn-primary" type="button" :disabled="editSaving || !editDirty" @click="submitEdit">
          <span v-if="editSaving" class="spinner spinner-sm spinner-light"></span>
          <AppIcon v-else name="check" :size="16" />
          {{ editSaving ? '正在保存…' : '保存修改' }}
        </button>
      </template>
    </Modal>

    <!-- 重置密码 -->
    <Modal
      :open="resetOpen"
      title="重置密码"
      eyebrow="账号安全"
      width="560px"
      :close-on-backdrop="!resetSaving"
      @close="closeReset"
    >
      <form v-if="resetTarget" class="form-stack" novalidate @submit.prevent="submitReset">
        <div class="account-summary">
          <span class="mini-avatar" :class="resetTarget.role === 'admin' ? 'avatar-admin' : 'avatar-teacher'">
            {{ initialOf(resetTarget.display_name) }}
          </span>
          <div class="account-summary-text">
            <div class="account-summary-name">
              {{ resetTarget.display_name }}
              <span class="badge" :class="resetTarget.role === 'admin' ? 'badge-gold' : 'badge-blue'">
                {{ roleLabel(resetTarget.role) }}
              </span>
              <span v-if="!resetTarget.is_active" class="badge badge-gray">停用</span>
              <span v-if="isSelfReset" class="badge badge-green self-badge">当前账号</span>
            </div>
            <div class="account-summary-meta">
              用户名 <code class="mono-username">{{ resetTarget.username }}</code>
              <span class="dot-sep">·</span>
              最近登录 {{ resetTarget.last_login_at ? formatDateTime(resetTarget.last_login_at) : '从未登录' }}
            </div>
          </div>
        </div>

        <div class="form-alert form-alert-info">
          <AppIcon :name="isSelfReset ? 'alert' : 'info'" :size="18" />
          <div v-if="isSelfReset">
            <strong>这是你当前登录的账号，重置后当前登录状态会立即失效</strong>
            <p>
              接口成功后，结果卡片会显示新密码；请先复制并妥善保存，再点击「我已保存，重新登录」。结果卡片关闭后将无法再次查看密码。
            </p>
          </div>
          <div v-else>
            <strong>重置后该账号须重新登录并修改密码</strong>
            <p>该账号所有已签发的登录状态会立即失效，下次登录时必须修改密码；历史业务记录不受影响。</p>
            <p v-if="resetTarget && !resetTarget.is_active" class="form-hint">该账号当前为停用状态，重置密码后仍需启用账号才能登录。</p>
          </div>
        </div>

        <label class="field">
          <span>新密码（可选）</span>
          <div class="input-wrap">
            <input
              v-model="resetForm.password"
              :type="showResetPassword ? 'text' : 'password'"
              maxlength="200"
              placeholder="留空则自动生成 12 位随机密码"
              autocomplete="new-password"
              :disabled="resetSaving"
            />
            <button
              class="input-action"
              type="button"
              :aria-label="showResetPassword ? '隐藏密码' : '显示密码'"
              :title="showResetPassword ? '隐藏密码' : '显示密码'"
              @click="showResetPassword = !showResetPassword"
            >
              <AppIcon :name="showResetPassword ? 'eyeOff' : 'eye'" :size="17" />
            </button>
          </div>
          <small>8–72 字节（UTF-8，一个汉字通常占 3 字节）；留空由系统自动生成安全随机密码。新密码只在结果卡片中显示一次。</small>
        </label>

        <div v-if="resetError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>无法重置密码</strong>
            <p>{{ resetError }}</p>
            <p v-if="resetErrorHint" class="form-hint">{{ resetErrorHint }}</p>
          </div>
        </div>

        <button class="visually-hidden" type="submit" tabindex="-1" aria-hidden="true">确认重置密码</button>
      </form>
      <template #footer>
        <button class="btn btn-ghost" type="button" :disabled="resetSaving" @click="closeReset">取消</button>
        <button class="btn btn-primary" type="button" :disabled="resetSaving" @click="submitReset">
          <span v-if="resetSaving" class="spinner spinner-sm spinner-light"></span>
          <AppIcon v-else name="key" :size="16" />
          {{ resetSaving ? '正在重置…' : '确认重置密码' }}
        </button>
      </template>
    </Modal>

    <!-- 初始密码结果卡片：只显示一次 -->
    <Modal
      :open="secret !== null"
      :title="secretTitle"
      eyebrow="初始密码 · 仅显示一次"
      width="540px"
      :close-on-backdrop="false"
      @close="closeSecret"
    >
      <div v-if="secret" class="secret-body">
        <div class="secret-warning" :class="{ 'is-self': secretSelfReset }">
          <AppIcon :name="secretSelfReset ? 'alert' : 'shield'" :size="18" />
          <div v-if="secretSelfReset">
            <strong>当前登录状态已失效，请先保存新密码</strong>
            <p>你重置的是当前登录账号的密码。复制并保存新密码后，点击下方按钮重新登录；卡片关闭后密码不会再次显示。</p>
          </div>
          <div v-else>
            <strong>请立即复制并妥善保管，关闭后将不再显示</strong>
            <p>系统只保存密码哈希，无法再次查看这条密码。请通过安全渠道交给账号使用人，不要截图或转发到公开群聊。</p>
          </div>
        </div>

        <div class="secret-account">
          <span class="mini-avatar" :class="secret.user.role === 'admin' ? 'avatar-admin' : 'avatar-teacher'">
            {{ initialOf(secret.user.display_name) }}
          </span>
          <div class="secret-account-text">
            <div class="secret-name">{{ secret.user.display_name }}</div>
            <div class="secret-meta">
              <code class="mono-username">{{ secret.user.username }}</code>
              <span class="badge" :class="secret.user.role === 'admin' ? 'badge-gold' : 'badge-blue'">
                {{ roleLabel(secret.user.role) }}
              </span>
              <span v-if="secret.mode === 'create'" class="badge badge-green">
                <span class="badge-dot"></span>
                账号已创建
              </span>
              <span v-else class="badge badge-green">
                <span class="badge-dot"></span>
                密码已重置
              </span>
            </div>
          </div>
        </div>

        <div class="secret-password">
          <span class="secret-password-label">{{ secret.mode === 'create' ? '初始密码' : '新密码' }}</span>
          <code class="secret-password-value">{{ secret.password }}</code>
        </div>

        <div class="secret-actions">
          <button class="btn btn-primary" type="button" @click="copySecretPassword">
            <AppIcon name="copy" :size="16" />
            复制密码
          </button>
          <button class="btn btn-ghost" type="button" @click="copySecretAccount">
            <AppIcon name="copy" :size="16" />
            复制账号信息
          </button>
        </div>

        <p class="secret-footnote">
          <AppIcon name="info" :size="14" />
          <span v-if="secretSelfReset">重新登录时请使用新密码，并按提示完成修改；如果尚未保存，请先复制再关闭。</span>
          <span v-else-if="secret.mode === 'create'">该账号首次登录时须修改初始密码；请提醒使用人设置自己的新密码。</span>
          <span v-else>该账号的所有登录状态已失效，下次登录时须修改密码。</span>
        </p>
      </div>
      <template #footer>
        <button class="btn btn-primary" type="button" @click="closeSecret">
          <AppIcon name="check" :size="16" />
          {{ secretSelfReset ? '我已保存，重新登录' : '我已妥善保存' }}
        </button>
      </template>
    </Modal>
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

.users-table {
  min-width: 980px;
}

.users-table th,
.users-table td {
  vertical-align: middle;
}

.users-table tbody tr.row-self {
  background: rgba(238, 245, 239, 0.46);
}

.users-table tbody tr.row-inactive .user-cell {
  opacity: 0.66;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.user-cell-text {
  min-width: 0;
}

.mini-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
  border: 1px solid transparent;
}

.avatar-admin {
  background: linear-gradient(145deg, #fbf4e4, #f2e5c8);
  border-color: rgba(177, 122, 44, 0.2);
  color: var(--gold-deep);
}

.avatar-teacher {
  background: linear-gradient(145deg, #eef5ef, #dfece2);
  border-color: rgba(27, 77, 61, 0.12);
  color: var(--green-deep);
}

.name-line {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.name-text {
  word-break: break-word;
}

.self-badge {
  height: 20px;
  padding: 0 7px;
  font-size: 10.5px;
  letter-spacing: 0.01em;
}

.mono-username {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12px;
  letter-spacing: 0.01em;
}

.status-stack {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
}

.time-main {
  white-space: nowrap;
  font-size: 12.5px;
}

.muted-dash {
  color: var(--faint);
  font-size: 12.5px;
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

.key-btn {
  color: var(--gold-deep);
}

.key-btn:hover {
  background: var(--gold-soft);
  color: var(--gold-deep);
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

.role-hint {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: -6px 0 0;
  padding: 0 2px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

.role-hint .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--gold-deep);
}

.form-hint {
  margin-top: 3px;
  opacity: 0.9;
}

.account-summary {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 12px 14px;
  border-radius: 13px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.account-summary-text {
  min-width: 0;
}

.account-summary-name {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  color: var(--ink);
  font-size: 14px;
  font-weight: 600;
}

.account-summary-meta {
  margin-top: 3px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
  word-break: break-word;
}

.account-summary-meta .mono-username {
  font-size: 11.5px;
  color: var(--ink-2);
}

.dot-sep {
  margin: 0 3px;
  color: var(--faint);
}

.secret-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.secret-warning {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 12px;
  background: var(--gold-soft);
  border: 1px solid rgba(177, 122, 44, 0.18);
  color: #77521a;
  font-size: 13px;
  line-height: 1.65;
}

.secret-warning.is-self {
  background: var(--danger-soft);
  border-color: rgba(176, 69, 56, 0.18);
  color: #8a342b;
}

.secret-warning .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.secret-warning strong {
  display: block;
  font-weight: 600;
}

.secret-warning p {
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.7;
  opacity: 0.86;
}

.secret-account {
  display: flex;
  align-items: center;
  gap: 11px;
}

.secret-account-text {
  min-width: 0;
}

.secret-name {
  color: var(--ink);
  font-size: 14px;
  font-weight: 600;
}

.secret-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
  color: var(--muted);
}

.secret-password {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 16px 16px 18px;
  border-radius: 14px;
  border: 1px dashed rgba(177, 122, 44, 0.5);
  background:
    radial-gradient(circle at 12% 18%, rgba(255, 255, 255, 0.9), transparent 46%),
    linear-gradient(150deg, #fdf8ec, #f8efdc);
}

.secret-password-label {
  color: var(--gold-deep);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.14em;
}

.secret-password-value {
  display: block;
  max-width: 100%;
  color: var(--ink);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 24px;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.1em;
  text-align: center;
  word-break: break-all;
  user-select: all;
  -webkit-user-select: all;
}

.secret-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.secret-actions .btn {
  gap: 5px;
}

.secret-footnote {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

.secret-footnote .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--green);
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

  .users-table th,
  .users-table td {
    padding: 10px 8px;
  }

  .list-meta-range {
    display: none;
  }

  .secret-password-value {
    font-size: 20px;
    letter-spacing: 0.06em;
  }

  .secret-actions .btn {
    flex: 1 1 140px;
  }
}
</style>
