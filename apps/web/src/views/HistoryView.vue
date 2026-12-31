<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import AppIcon from '../components/AppIcon.vue'
import AuthImage from '../components/AuthImage.vue'
import { recognitionStatusLabel, recognitionStatusTone } from '../labels'
import { navigate, recognitionPath, route } from '../router'
import { formatDateTime } from '../util'
import type { RecognitionListPayload, RecognitionRecord } from '../types'

const PAGE_SIZE = 50
const STATUS_FILTERS = [
  { value: '', label: '全部状态' },
  { value: 'processing', label: '处理中' },
  { value: 'completed', label: '已完成' },
  { value: 'failed', label: '失败' },
]

const initialKeyword = typeof route.query.q === 'string' ? route.query.q : ''
const initialStatus = typeof route.query.status === 'string' ? route.query.status : ''

const filters = reactive({
  keyword: initialKeyword,
  status: STATUS_FILTERS.some((item) => item.value === initialStatus) ? initialStatus : '',
})
const page = ref(1)
const items = ref<RecognitionRecord[]>([])
const total = ref(0)
const loading = ref(false)
const loadError = ref('')
const loadHint = ref('')

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const hasFilter = computed(() => filters.keyword.trim() !== '' || filters.status !== '')
const rangeText = computed(() => {
  if (total.value === 0) return '共 0 条'
  const start = (page.value - 1) * PAGE_SIZE + 1
  const end = Math.min(total.value, page.value * PAGE_SIZE)
  return `第 ${start}–${end} 条，共 ${total.value} 条`
})

function buildPath(): string {
  const params = new URLSearchParams()
  const keyword = filters.keyword.trim()
  if (keyword) params.set('q', keyword)
  if (filters.status) params.set('status', filters.status)
  params.set('limit', String(PAGE_SIZE))
  params.set('offset', String((page.value - 1) * PAGE_SIZE))
  return `/recognitions?${params.toString()}`
}

async function load(): Promise<void> {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  loadHint.value = ''
  try {
    const payload = await api.get<RecognitionListPayload>(buildPath())
    items.value = Array.isArray(payload.items) ? payload.items : []
    total.value =
      typeof payload.total === 'number' && Number.isFinite(payload.total)
        ? payload.total
        : items.value.length
    const maxPage = Math.max(1, Math.ceil(total.value / PAGE_SIZE))
    if (page.value > maxPage) {
      page.value = maxPage
      loading.value = false
      await load()
    }
  } catch (error) {
    loadError.value = errorMessage(error)
    loadHint.value = errorHint(error)
  } finally {
    loading.value = false
  }
}

function applyFilters(): void {
  page.value = 1
  void load()
}

function resetFilters(): void {
  filters.keyword = ''
  filters.status = ''
  page.value = 1
  void load()
}

function goToPage(target: number): void {
  const next = Math.min(totalPages.value, Math.max(1, target))
  if (next === page.value) return
  page.value = next
  void load()
}

function openRecord(item: RecognitionRecord): void {
  navigate(recognitionPath(item.id))
}

function thumbnailUrl(item: RecognitionRecord): string {
  if (item.annotated_url) return item.annotated_url
  if (item.image_url) return item.image_url
  return `/recognitions/${item.id}/media/annotated`
}

function thumbnailLabel(item: RecognitionRecord): string {
  if (item.annotated_url) return '标注图'
  if (item.image_url) return '原图'
  return '缩略图'
}

function recordTitle(item: RecognitionRecord): string {
  return item.title?.trim() || `识别记录 #${item.id}`
}

function summaryText(item: RecognitionRecord): string {
  const text = (item.text ?? '').trim()
  return text || '暂无文本摘要'
}

function summaryPinyin(item: RecognitionRecord): string {
  const pinyin = (item.pinyin ?? '').trim()
  return pinyin || '暂无拼音摘要'
}

function statNumber(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="history-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">RECOGNITION ARCHIVE</p>
        <h1 class="page-title">历史记录</h1>
        <p class="page-sub">
          查看历次盲文识别结果、质量提示与人工校对状态；点击任意记录可进入结果页继续校对、重新识别或导出。
        </p>
      </div>
      <div class="head-actions">
        <button type="button" class="btn btn-primary" @click="navigate('/')">
          <AppIcon name="upload" :size="16" />
          上传新图片
        </button>
      </div>
    </header>

    <section class="card card-pad filter-card">
      <form class="filter-form" role="search" @submit.prevent="applyFilters">
        <div class="field filter-keyword">
          <label class="field-label" for="history-keyword">关键字搜索</label>
          <div class="search-wrap">
            <AppIcon name="search" :size="16" />
            <input
              id="history-keyword"
              v-model="filters.keyword"
              class="input"
              type="search"
              placeholder="搜索标题、文件名、拼音或文本摘要"
            />
          </div>
        </div>
        <div class="field filter-status">
          <label class="field-label" for="history-status">状态筛选</label>
          <select id="history-status" v-model="filters.status" class="input" @change="applyFilters">
            <option v-for="option in STATUS_FILTERS" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
        </div>
        <div class="filter-actions">
          <button type="submit" class="btn btn-primary" :disabled="loading">
            <span v-if="loading" class="spinner spinner-sm"></span>
            <AppIcon v-else name="search" :size="16" />
            搜索
          </button>
          <button type="button" class="btn btn-ghost" :disabled="loading" @click="resetFilters">
            重置
          </button>
          <button type="button" class="btn btn-ghost" :disabled="loading" @click="load">
            <AppIcon name="refresh" :size="16" />
            刷新
          </button>
        </div>
      </form>
    </section>

    <div v-if="loadError" class="form-alert form-alert-error" role="alert">
      <AppIcon name="alert" :size="18" />
      <div>
        <strong>{{ loadError }}</strong>
        <p v-if="loadHint">{{ loadHint }}</p>
      </div>
      <button type="button" class="btn btn-sm btn-ghost" @click="load">重试</button>
    </div>

    <section class="card history-card">
      <div class="list-head">
        <h2 class="section-title">识别记录</h2>
        <span class="list-range">{{ rangeText }}</span>
      </div>

      <div v-if="loading && items.length === 0" class="list-state" role="status">
        <span class="spinner"></span>
        <p>正在加载历史记录…</p>
      </div>

      <div v-else-if="items.length === 0" class="list-state empty-state">
        <span class="empty-icon">
          <AppIcon :name="hasFilter ? 'search' : 'clock'" :size="28" />
        </span>
        <template v-if="hasFilter">
          <h3>没有找到匹配的识别记录</h3>
          <p>可以尝试更换关键字、切换状态筛选，或清空筛选条件查看全部记录。</p>
          <button type="button" class="btn btn-ghost" @click="resetFilters">清空筛选条件</button>
        </template>
        <template v-else>
          <h3>还没有识别记录</h3>
          <p>上传第一张盲文图片开始识别，完成后会出现在这里，方便随时回看与导出。</p>
          <button type="button" class="btn btn-primary" @click="navigate('/')">
            <AppIcon name="upload" :size="16" />
            上传识别
          </button>
        </template>
      </div>

      <ul v-else class="history-list" :class="{ 'is-loading': loading }">
        <li v-for="item in items" :key="item.id">
          <article
            class="history-item"
            role="link"
            tabindex="0"
            :aria-label="`查看识别记录：${recordTitle(item)}`"
            :data-record-id="item.id"
            @click="openRecord(item)"
            @keydown.enter.prevent="openRecord(item)"
            @keydown.space.prevent="openRecord(item)"
          >
            <div class="history-thumb">
              <AuthImage
                :src="thumbnailUrl(item)"
                :alt="`${recordTitle(item)} ${thumbnailLabel(item)}`"
              />
              <span class="thumb-tag">{{ thumbnailLabel(item) }}</span>
            </div>
            <div class="history-main">
              <div class="history-title-row">
                <h3>{{ recordTitle(item) }}</h3>
                <span class="badge" :class="`badge-${recognitionStatusTone(item.status)}`">
                  {{ recognitionStatusLabel(item.status) }}
                </span>
                <span class="badge" :class="item.proofread ? 'badge-green' : 'badge-gold'">
                  {{ item.proofread ? '已校对' : '未校对' }}
                </span>
                <span v-if="statNumber(item.suspected_count) > 0" class="badge badge-red">
                  疑似漏点 {{ statNumber(item.suspected_count) }}
                </span>
              </div>
              <p class="history-summary">
                <span class="summary-label">文本</span>
                <span class="summary-text">{{ summaryText(item) }}</span>
              </p>
              <p class="history-pinyin">
                <span class="summary-label">拼音</span>
                <span>{{ summaryPinyin(item) }}</span>
              </p>
              <div class="history-stats">
                <span>凸点数 <strong>{{ statNumber(item.dot_count) }}</strong></span>
                <span>盲符格数 <strong>{{ statNumber(item.cell_count) }}</strong></span>
                <span :class="{ 'is-danger': statNumber(item.suspected_count) > 0 }">
                  疑似漏点数 <strong>{{ statNumber(item.suspected_count) }}</strong>
                </span>
              </div>
              <p class="history-meta">
                <span class="meta-id">#{{ item.id }}</span>
                <span v-if="item.original_filename">原文件：{{ item.original_filename }}</span>
                <span>识别时间：{{ formatDateTime(item.created_at) }}</span>
                <span v-if="item.updated_at">更新：{{ formatDateTime(item.updated_at) }}</span>
              </p>
            </div>
            <span class="history-arrow" aria-hidden="true">
              <AppIcon name="arrowRight" :size="18" />
            </span>
          </article>
        </li>
      </ul>

      <footer v-if="total > 0" class="pagination">
        <span class="pagination-info">第 {{ page }} / {{ totalPages }} 页 · 每页 {{ PAGE_SIZE }} 条</span>
        <div class="pagination-actions">
          <button
            type="button"
            class="btn btn-sm btn-ghost"
            data-page="prev"
            :disabled="loading || page <= 1"
            @click="goToPage(page - 1)"
          >
            上一页
          </button>
          <button
            type="button"
            class="btn btn-sm btn-ghost"
            data-page="next"
            :disabled="loading || page >= totalPages"
            @click="goToPage(page + 1)"
          >
            下一页
          </button>
        </div>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.history-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.filter-form {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 14px;
}

.filter-keyword {
  flex: 1 1 300px;
  min-width: 220px;
}

.filter-status {
  flex: 0 1 180px;
  min-width: 150px;
}

.search-wrap {
  position: relative;
  display: flex;
  align-items: center;
}

.search-wrap > :first-child {
  position: absolute;
  left: 12px;
  color: var(--faint);
  pointer-events: none;
}

.search-wrap .input {
  padding-left: 36px;
}

.filter-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.filter-card .form-alert {
  margin-bottom: 0;
}

.list-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 16px 18px 12px;
  border-bottom: 1px solid var(--line);
}

.list-range {
  color: var(--muted);
  font-size: 12.5px;
}

.list-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 52px 22px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

.list-state h3 {
  margin: 4px 0 0;
  font-family: var(--font-serif);
  font-size: 18px;
  color: var(--ink);
}

.list-state p {
  margin: 0;
  max-width: 420px;
  line-height: 1.8;
}

.empty-icon {
  width: 58px;
  height: 58px;
  border-radius: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--green);
}

.history-list {
  list-style: none;
  margin: 0;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: opacity 0.15s ease;
}

.history-list.is-loading {
  opacity: 0.55;
  pointer-events: none;
}

.history-item {
  display: flex;
  align-items: stretch;
  gap: 15px;
  padding: 12px;
  border-radius: 15px;
  border: 1px solid transparent;
  background: var(--surface);
  cursor: pointer;
  transition:
    background 0.15s ease,
    border-color 0.15s ease,
    transform 0.15s ease;
}

.history-item:hover,
.history-item:focus-visible {
  background: var(--surface-soft);
  border-color: var(--line-strong);
}

.history-item:active {
  transform: scale(0.998);
}

.history-item:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 1px;
}

.history-thumb {
  position: relative;
  flex: 0 0 132px;
  width: 132px;
  height: 98px;
  border-radius: 12px;
  overflow: hidden;
  background: #14231d;
  border: 1px solid var(--line);
}

.thumb-tag {
  position: absolute;
  left: 6px;
  bottom: 5px;
  padding: 1px 7px;
  border-radius: 999px;
  background: rgba(14, 30, 25, 0.78);
  color: #fffdf8;
  font-size: 10px;
  line-height: 1.6;
  pointer-events: none;
}

.history-main {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.history-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}

.history-title-row h3 {
  margin: 0 4px 0 0;
  font-family: var(--font-serif);
  font-size: 16.5px;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.history-summary,
.history-pinyin {
  margin: 0;
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 12.5px;
  line-height: 1.65;
  min-width: 0;
}

.history-summary {
  color: var(--ink-2);
}

.history-pinyin {
  color: var(--muted);
}

.summary-label {
  flex-shrink: 0;
  padding: 0 6px;
  border-radius: 5px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--faint);
  font-size: 10.5px;
  line-height: 1.6;
}

.summary-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}

.history-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin-top: 2px;
  color: var(--muted);
  font-size: 12px;
}

.history-stats strong {
  color: var(--ink);
  font-size: 13px;
}

.history-stats .is-danger strong,
.history-stats .is-danger {
  color: var(--danger);
}

.history-meta {
  margin: 2px 0 0;
  display: flex;
  flex-wrap: wrap;
  gap: 3px 14px;
  color: var(--faint);
  font-size: 11.5px;
  line-height: 1.6;
}

.meta-id {
  font-weight: 600;
  color: var(--muted);
}

.history-arrow {
  align-self: center;
  color: var(--faint);
  display: inline-flex;
  transition:
    color 0.15s ease,
    transform 0.15s ease;
}

.history-item:hover .history-arrow {
  color: var(--green);
  transform: translateX(2px);
}

.pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 12px 18px 16px;
  border-top: 1px solid var(--line);
}

.pagination-info {
  color: var(--muted);
  font-size: 12.5px;
}

.pagination-actions {
  display: flex;
  gap: 8px;
}

@media (max-width: 720px) {
  .history-thumb {
    flex-basis: 96px;
    width: 96px;
    height: 82px;
  }

  .history-arrow {
    display: none;
  }
}
</style>
