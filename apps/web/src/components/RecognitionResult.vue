<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import {
  recognitionStatusLabel,
  recognitionStatusTone,
  tokenKindLabel,
  tokenKindTone,
} from '../labels'
import { toast } from '../ui'
import { formatDateTime } from '../util'
import type {
  RecognitionCell,
  RecognitionLine,
  RecognitionRecord,
  RecognitionToken,
  RecognitionUpdatePayload,
  TokenEdit,
} from '../types'
import AppIcon from './AppIcon.vue'
import AuthImage from './AuthImage.vue'

interface TokenDraft {
  pinyin: string
  text: string
  selected_char: string
}

interface TokenItem {
  token: RecognitionToken
  index: number
}

interface LineGroup {
  line: number
  items: TokenItem[]
  suspicious: boolean
}

interface SuspectedItem {
  key: string
  line: number | string
  column: number | string | null
  missingSlots: Array<number | string>
  suspicious: boolean
  confidence: number | null
  reasons: string[]
  source: 'cell' | 'line'
}

const props = defineProps<{ record: RecognitionRecord }>()

const emit = defineEmits<{
  updated: [record: RecognitionRecord]
  deleted: [id: number]
}>()

const recordState = ref<RecognitionRecord>(props.record)
const drafts = reactive<Record<number, TokenDraft>>({})
const titleDraft = ref('')
const mediaMode = ref<'original' | 'annotated' | 'both'>('original')
const busyAction = ref('')
const actionError = ref('')
const actionHint = ref('')

function resetDrafts(record: RecognitionRecord): void {
  for (const key of Object.keys(drafts)) delete drafts[Number(key)]
  const list = record.result?.tokens ?? []
  list.forEach((token, index) => {
    drafts[index] = {
      pinyin: token.pinyin ?? '',
      text: token.text ?? '',
      selected_char: token.selected_char ?? '',
    }
  })
  titleDraft.value = record.title ?? ''
}

watch(
  () => props.record,
  (record) => {
    recordState.value = record
    resetDrafts(record)
    actionError.value = ''
    actionHint.value = ''
  },
  { immediate: true },
)

function draftFor(index: number): TokenDraft {
  if (!drafts[index]) {
    drafts[index] = { pinyin: '', text: '', selected_char: '' }
  }
  return drafts[index]
}

function applyRecord(updated: RecognitionRecord): void {
  recordState.value = updated
  resetDrafts(updated)
  emit('updated', updated)
}

function numberOr(fallback: number, ...candidates: unknown[]): number {
  for (const candidate of candidates) {
    if (typeof candidate === 'number' && Number.isFinite(candidate)) return candidate
  }
  return fallback
}

const tokens = computed<RecognitionToken[]>(() => recordState.value.result?.tokens ?? [])
const cells = computed<RecognitionCell[]>(() => recordState.value.result?.cells ?? [])
const quality = computed(() => recordState.value.quality ?? {})

const qualityIssues = computed<string[]>(() => {
  const merged = [...(quality.value.issues ?? []), ...(quality.value.framing_issues ?? [])]
  const cleaned = merged.filter(
    (item): item is string => typeof item === 'string' && item.trim() !== '',
  )
  return [...new Set(cleaned)]
})

const qualityWarning = computed(
  () => quality.value.ok === false || qualityIssues.value.length > 0,
)

const qualityMeta = computed(() => {
  const report = quality.value
  const dims =
    typeof report.width === 'number' && typeof report.height === 'number'
      ? `${report.width} × ${report.height} 像素`
      : ''
  const skew =
    typeof report.skew_angle_deg === 'number' ? `${report.skew_angle_deg.toFixed(2)}°` : ''
  const applied =
    typeof report.deskew_applied_deg === 'number' && Math.abs(report.deskew_applied_deg) > 0.001
      ? `已纠偏 ${report.deskew_applied_deg.toFixed(2)}°`
      : '未纠偏'
  return { dims, skew, applied }
})

function cellMissingSlots(cell: RecognitionCell): Array<number | string> {
  const slots: Array<number | string> = []
  const add = (value: number | string) => {
    if (!slots.includes(value)) slots.push(value)
  }
  for (const slot of cell.suspected_missing_slots ?? []) add(slot)
  for (const slot of cell.suspected_slots ?? []) add(slot)
  for (const slot of cell.slots ?? []) {
    if (slot && slot.status === 'suspect_missing' && typeof slot.slot === 'number') add(slot.slot)
  }
  return slots
}

function cellReasons(cell: RecognitionCell): string[] {
  const reasons: string[] = []
  if (Array.isArray(cell.reasons)) {
    for (const reason of cell.reasons) {
      if (typeof reason === 'string' && reason.trim()) reasons.push(reason)
    }
  }
  const sources = cell.suspicion_sources
  if (Array.isArray(sources)) {
    for (const source of sources) {
      if (typeof source === 'string' && source.trim()) reasons.push(source)
    }
  } else if (sources && typeof sources === 'object') {
    for (const [slot, source] of Object.entries(sources)) {
      if (typeof source === 'string' && source.trim()) reasons.push(`槽位 ${slot}：${source}`)
    }
  }
  return [...new Set(reasons)]
}

function isSuspiciousCell(cell: RecognitionCell): boolean {
  return (
    cellMissingSlots(cell).length > 0 ||
    cell.suspicious === true ||
    cell.status === 'suspect_missing'
  )
}

const suspectedItems = computed<SuspectedItem[]>(() => {
  const items: SuspectedItem[] = []
  cells.value.forEach((cell, index) => {
    if (!isSuspiciousCell(cell)) return
    const line = typeof cell.line === 'number' ? cell.line : '—'
    const column =
      typeof cell.column === 'number'
        ? cell.column
        : typeof cell.cell_index === 'number'
          ? cell.cell_index + 1
          : null
    items.push({
      key: `cell-${cell.line ?? 'x'}-${cell.column ?? index}-${index}`,
      line,
      column,
      missingSlots: cellMissingSlots(cell),
      suspicious: true,
      confidence: typeof cell.confidence === 'number' ? cell.confidence : null,
      reasons: cellReasons(cell),
      source: 'cell',
    })
  })
  const lines = recordState.value.result?.lines ?? []
  lines.forEach((line: RecognitionLine, index) => {
    const rawMissing = (line as Record<string, unknown>).suspected_missing ?? line.suspicious_missing
    let slots: Array<number | string> = []
    if (Array.isArray(rawMissing)) {
      slots = rawMissing
        .map((entry) => {
          if (typeof entry === 'number' || typeof entry === 'string') return entry
          if (entry && typeof entry === 'object' && 'slot' in entry) {
            const value = (entry as { slot: unknown }).slot
            if (typeof value === 'number' || typeof value === 'string') return value
          }
          return ''
        })
        .filter((entry): entry is number | string => entry !== '')
    }
    if (!slots.length) return
    const lineNo = typeof line.line === 'number' && line.line > 0 ? line.line : index + 1
    const alreadyListed = items.some(
      (item) => item.source === 'cell' && item.line === lineNo,
    )
    if (alreadyListed) return
    items.push({
      key: `line-${lineNo}-${index}`,
      line: lineNo,
      column: null,
      missingSlots: slots,
      suspicious: true,
      confidence: null,
      reasons: ['行级疑似漏点提醒'],
      source: 'line',
    })
  })
  return items
})

const stats = computed(() => {
  const raw = recordState.value.result?.stats ?? {}
  return {
    dot_count: numberOr(0, recordState.value.dot_count, raw.dot_count),
    cell_count: numberOr(0, recordState.value.cell_count, raw.cell_count),
    line_count: numberOr(0, recordState.value.line_count, raw.line_count),
    suspected_count: numberOr(
      suspectedItems.value.length,
      recordState.value.suspected_count,
      raw.suspected_count,
      raw.suspected_missing_slots,
    ),
    warning_count: numberOr(
      qualityIssues.value.length,
      recordState.value.warning_count,
      raw.warning_count,
    ),
  }
})

const lineGroups = computed<LineGroup[]>(() => {
  const map = new Map<number, TokenItem[]>()
  tokens.value.forEach((token, index) => {
    const line = typeof token.line === 'number' && token.line > 0 ? token.line : 1
    const list = map.get(line) ?? []
    list.push({ token, index })
    map.set(line, list)
  })
  const suspiciousLines = new Set<number>()
  for (const cell of cells.value) {
    if (typeof cell.line === 'number' && isSuspiciousCell(cell)) suspiciousLines.add(cell.line)
  }
  for (const line of recordState.value.result?.lines ?? []) {
    if (
      typeof line.line === 'number' &&
      ((Array.isArray(line.suspicious_missing) && line.suspicious_missing.length > 0) ||
        (Array.isArray((line as Record<string, unknown>).suspected_missing) &&
          ((line as Record<string, unknown>).suspected_missing as unknown[]).length > 0))
    ) {
      suspiciousLines.add(line.line)
    }
  }
  return [...map.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([line, items]) => ({
      line,
      items,
      suspicious:
        items.some((item) => item.token.suspicious === true) || suspiciousLines.has(line),
    }))
})

const originalUrl = computed(
  () => recordState.value.image_url || `/recognitions/${recordState.value.id}/media/original`,
)
const annotatedUrl = computed(
  () =>
    recordState.value.annotated_url || `/recognitions/${recordState.value.id}/media/annotated`,
)

function tokenLabel(token: RecognitionToken): string {
  if (typeof token.label === 'string' && token.label.trim()) return token.label
  const labels = (token as Record<string, unknown>).labels
  if (Array.isArray(labels) && labels.length) return labels.join(' / ')
  return '—'
}

function tokenConfidence(token: RecognitionToken): number | null {
  if (typeof token.confidence === 'number' && Number.isFinite(token.confidence)) {
    return token.confidence
  }
  const indices = Array.isArray(token.cells)
    ? token.cells.filter(
        (value): value is number =>
          typeof value === 'number' && Number.isInteger(value) && value >= 0,
      )
    : []
  const confidences = indices
    .map((index) => cells.value[index]?.confidence)
    .filter((value): value is number => typeof value === 'number' && Number.isFinite(value))
  if (!confidences.length) return null
  return confidences.reduce((sum, value) => sum + value, 0) / confidences.length
}

function confidenceText(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—'
  return `${(value * 100).toFixed(1)}%`
}

function candidateChars(token: RecognitionToken): string[] {
  const raw = token.candidates
  if (!Array.isArray(raw)) return []
  const chars: string[] = []
  for (const entry of raw) {
    let char = ''
    if (typeof entry === 'string') {
      char = entry
    } else if (entry && typeof entry === 'object') {
      const record = entry as unknown as Record<string, unknown>
      const candidate = record.char ?? record.text ?? record.character
      if (typeof candidate === 'string') char = candidate
    }
    const cleaned = char.trim()
    if (cleaned && !chars.includes(cleaned)) chars.push(cleaned)
  }
  return chars
}

function toggleCandidate(index: number, char: string): void {
  const draft = draftFor(index)
  draft.selected_char = draft.selected_char === char ? '' : char
}

function clearSelected(index: number): void {
  draftFor(index).selected_char = ''
}

function displayText(index: number): string {
  const draft = draftFor(index)
  const selected = draft.selected_char.trim()
  if (selected) return selected
  const text = draft.text.trim()
  if (text) return text
  const pinyin = draft.pinyin.trim()
  if (pinyin) return pinyin
  return '□'
}

function linePreview(group: LineGroup): string {
  return group.items.map((item) => displayText(item.index)).join(' ')
}

function linePinyin(group: LineGroup): string {
  return group.items
    .map((item) => draftFor(item.index).pinyin.trim())
    .filter((value) => value !== '')
    .join(' ')
}

function collectEdits(): TokenEdit[] {
  const edits: TokenEdit[] = []
  tokens.value.forEach((token, index) => {
    const draft = drafts[index]
    if (!draft) return
    const edit: TokenEdit = { index }
    let changed = false
    if (draft.pinyin !== (token.pinyin ?? '')) {
      edit.pinyin = draft.pinyin.trim()
      changed = true
    }
    if (draft.text !== (token.text ?? '')) {
      edit.text = draft.text.trim()
      changed = true
    }
    if (draft.selected_char !== (token.selected_char ?? '')) {
      edit.selected_char = draft.selected_char
      changed = true
    }
    if (changed) edits.push(edit)
  })
  return edits
}

const pendingEditCount = computed(() => collectEdits().length)
const titleDirty = computed(
  () => titleDraft.value.trim() !== (recordState.value.title ?? '').trim(),
)

function buildPayload(markProofread: boolean): RecognitionUpdatePayload {
  const payload: RecognitionUpdatePayload = {
    token_edits: collectEdits(),
    mark_proofread: markProofread,
  }
  const title = titleDraft.value.trim()
  if (title && title !== (recordState.value.title ?? '').trim()) payload.title = title
  return payload
}

async function saveProofread(): Promise<void> {
  if (busyAction.value) return
  busyAction.value = 'save'
  actionError.value = ''
  actionHint.value = ''
  try {
    const updated = await api.patch<RecognitionRecord>(
      `/recognitions/${recordState.value.id}`,
      buildPayload(true),
    )
    applyRecord(updated)
    toast('校对已保存，并已标记为已校对')
  } catch (error) {
    actionError.value = errorMessage(error)
    actionHint.value = errorHint(error)
  } finally {
    busyAction.value = ''
  }
}

async function toggleProofread(): Promise<void> {
  if (busyAction.value) return
  const target = !recordState.value.proofread
  busyAction.value = 'proof'
  actionError.value = ''
  actionHint.value = ''
  try {
    const updated = await api.patch<RecognitionRecord>(
      `/recognitions/${recordState.value.id}`,
      buildPayload(target),
    )
    applyRecord(updated)
    toast(target ? '已标记为已校对' : '已取消已校对标记')
  } catch (error) {
    actionError.value = errorMessage(error)
    actionHint.value = errorHint(error)
  } finally {
    busyAction.value = ''
  }
}

async function rerun(): Promise<void> {
  if (busyAction.value) return
  busyAction.value = 'rerun'
  actionError.value = ''
  actionHint.value = ''
  try {
    const created = await api.post<RecognitionRecord>(
      `/recognitions/${recordState.value.id}/rerun`,
    )
    applyRecord(created)
    toast('已按当前系统参数重新识别，并切换到新记录')
  } catch (error) {
    actionError.value = errorMessage(error)
    actionHint.value = errorHint(error)
  } finally {
    busyAction.value = ''
  }
}

async function removeRecord(): Promise<void> {
  if (busyAction.value) return
  const id = recordState.value.id
  if (
    !window.confirm(
      '确定删除这条识别记录吗？原图、标注图和人工校对结果都会一并删除，且无法恢复。',
    )
  ) {
    return
  }
  busyAction.value = 'delete'
  actionError.value = ''
  actionHint.value = ''
  try {
    await api.delete<{ deleted?: boolean; id?: number }>(`/recognitions/${id}`)
    toast('识别记录已删除')
    emit('deleted', id)
  } catch (error) {
    actionError.value = errorMessage(error)
    actionHint.value = errorHint(error)
  } finally {
    busyAction.value = ''
  }
}

const EXPORT_META: Record<'txt' | 'docx' | 'annotation', { fallbackSuffix: string; label: string }> = {
  txt: { fallbackSuffix: 'txt', label: 'TXT 文本' },
  docx: { fallbackSuffix: 'docx', label: 'Word 文档' },
  annotation: { fallbackSuffix: 'annotated.png', label: '标注图 PNG' },
}

async function exportAs(format: 'txt' | 'docx' | 'annotation'): Promise<void> {
  if (busyAction.value) return
  busyAction.value = 'export'
  actionError.value = ''
  actionHint.value = ''
  const id = recordState.value.id
  const fallback =
    format === 'annotation'
      ? `recognition-${id}-annotated.png`
      : `recognition-${id}.${EXPORT_META[format].fallbackSuffix}`
  try {
    await api.download(`/recognitions/${id}/export/${format}`, fallback)
    toast(`${EXPORT_META[format].label}导出已开始`)
  } catch (error) {
    actionError.value = errorMessage(error)
    actionHint.value = errorHint(error)
  } finally {
    busyAction.value = ''
  }
}
</script>

<template>
  <div class="result-stack">
    <section class="card card-pad result-head-card">
      <div class="result-top">
        <div class="result-title-block">
          <p class="eyebrow">RECOGNITION #{{ recordState.id }}</p>
          <div class="title-row">
            <label class="title-edit">
              <span class="sr-only">识别记录标题</span>
              <input
                v-model="titleDraft"
                class="input title-input"
                type="text"
                maxlength="120"
                aria-label="识别记录标题"
                placeholder="识别记录标题"
              />
            </label>
            <span class="badge" :class="`badge-${recognitionStatusTone(recordState.status)}`">
              {{ recognitionStatusLabel(recordState.status) }}
            </span>
            <span class="badge" :class="recordState.proofread ? 'badge-green' : 'badge-gold'">
              {{ recordState.proofread ? '已校对' : '未校对' }}
            </span>
          </div>
          <p class="result-meta">
            原文件：{{ recordState.original_filename || '—' }} · 识别时间：{{
              formatDateTime(recordState.created_at)
            }}<template v-if="recordState.updated_at">
              · 更新：{{ formatDateTime(recordState.updated_at) }}</template
            >
          </p>
        </div>
        <div class="result-actions">
          <button
            type="button"
            class="btn btn-primary"
            data-action="save-proofread"
            :disabled="Boolean(busyAction)"
            @click="saveProofread"
          >
            <span v-if="busyAction === 'save'" class="spinner spinner-sm"></span>
            <AppIcon v-else name="save" :size="16" />
            保存校对
          </button>
          <button
            type="button"
            class="btn btn-ghost"
            data-action="toggle-proofread"
            :disabled="Boolean(busyAction)"
            @click="toggleProofread"
          >
            <AppIcon name="check" :size="16" />
            {{ recordState.proofread ? '取消已校对' : '标记为已校对' }}
          </button>
          <button
            type="button"
            class="btn btn-ghost"
            data-action="rerun"
            :disabled="Boolean(busyAction)"
            @click="rerun"
          >
            <span v-if="busyAction === 'rerun'" class="spinner spinner-sm"></span>
            <AppIcon v-else name="refresh" :size="16" />
            重新识别
          </button>
          <button
            type="button"
            class="btn btn-danger-soft"
            data-action="delete"
            :disabled="Boolean(busyAction)"
            @click="removeRecord"
          >
            <span v-if="busyAction === 'delete'" class="spinner spinner-sm"></span>
            <AppIcon v-else name="trash" :size="16" />
            删除记录
          </button>
        </div>
      </div>

      <div class="save-hint" role="status">
        <span v-if="pendingEditCount > 0 || titleDirty">
          有未保存的修改：{{ pendingEditCount }} 处 token 修改{{ titleDirty ? '、标题已修改' : ''
          }}。点击“保存校对”后将同时标记为已校对。
        </span>
        <span v-else>当前没有未保存的修改。点击“保存校对”将提交校对并标记为已校对。</span>
      </div>

      <div class="export-bar">
        <span class="export-label">
          <AppIcon name="download" :size="15" />
          导出结果（带登录凭证下载）
        </span>
        <button
          type="button"
          class="btn btn-sm btn-soft"
          data-export="txt"
          :disabled="Boolean(busyAction)"
          @click="exportAs('txt')"
        >
          TXT 文本
        </button>
        <button
          type="button"
          class="btn btn-sm btn-soft"
          data-export="docx"
          :disabled="Boolean(busyAction)"
          @click="exportAs('docx')"
        >
          Word 文档
        </button>
        <button
          type="button"
          class="btn btn-sm btn-soft"
          data-export="annotation"
          :disabled="Boolean(busyAction)"
          @click="exportAs('annotation')"
        >
          标注图 PNG
        </button>
        <span v-if="busyAction === 'export'" class="spinner spinner-sm"></span>
      </div>

      <div v-if="actionError" class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="17" />
        <div>
          <strong>{{ actionError }}</strong>
          <p v-if="actionHint">{{ actionHint }}</p>
        </div>
      </div>
    </section>

    <section
      class="quality-card"
      :class="qualityWarning ? 'is-warn' : 'is-ok'"
      data-testid="quality-card"
      role="status"
    >
      <div class="quality-head">
        <span class="quality-icon">
          <AppIcon :name="qualityWarning ? 'alert' : 'check'" :size="20" />
        </span>
        <div>
          <h2>{{ qualityWarning ? '图像质量提醒' : '图像质量良好' }}</h2>
          <p v-if="qualityWarning">
            发现 {{ qualityIssues.length || stats.warning_count }} 项质量提示；识别结果仍已正常展示，请结合提醒和原图核对以下结果，必要时重新拍摄上传或重新识别。
          </p>
          <p v-else>清晰度、亮度、倾斜与取景检查未发现明显问题，仍建议人工核对识别结果。</p>
        </div>
      </div>
      <ul v-if="qualityIssues.length" class="quality-issues">
        <li v-for="issue in qualityIssues" :key="issue">{{ issue }}</li>
      </ul>
      <div class="quality-meta">
        <span v-if="qualityMeta.dims">尺寸：{{ qualityMeta.dims }}</span>
        <span v-if="qualityMeta.skew">倾斜角：{{ qualityMeta.skew }}</span>
        <span>纠偏：{{ qualityMeta.applied }}</span>
      </div>
    </section>

    <section class="stat-grid" aria-label="识别统计">
      <div class="stat-card">
        <span>凸点数</span>
        <strong>{{ stats.dot_count }}</strong>
        <small>detected dots</small>
      </div>
      <div class="stat-card">
        <span>盲符格数</span>
        <strong>{{ stats.cell_count }}</strong>
        <small>braille cells</small>
      </div>
      <div class="stat-card">
        <span>行数</span>
        <strong>{{ stats.line_count }}</strong>
        <small>text lines</small>
      </div>
      <div class="stat-card" :class="{ 'is-warn': stats.suspected_count > 0 }">
        <span>疑似漏点数</span>
        <strong>{{ stats.suspected_count }}</strong>
        <small>suspected missing</small>
      </div>
      <div class="stat-card" :class="{ 'is-alert': stats.warning_count > 0 }">
        <span>质量提示数</span>
        <strong>{{ stats.warning_count }}</strong>
        <small>quality warnings</small>
      </div>
    </section>

    <section class="card card-pad result-card">
      <div class="section-head">
        <div>
          <h2 class="section-title">图像查看</h2>
          <p class="section-sub">
            图片通过带登录凭证的请求加载；标注图会高亮凸点、盲符格与疑似漏点槽位。
          </p>
        </div>
        <div class="media-tabs" role="tablist" aria-label="图像查看方式">
          <button
            type="button"
            role="tab"
            class="btn btn-sm"
            :class="mediaMode === 'original' ? 'btn-primary' : 'btn-ghost'"
            :aria-selected="mediaMode === 'original'"
            data-media="original"
            @click="mediaMode = 'original'"
          >
            原图
          </button>
          <button
            type="button"
            role="tab"
            class="btn btn-sm"
            :class="mediaMode === 'annotated' ? 'btn-primary' : 'btn-ghost'"
            :aria-selected="mediaMode === 'annotated'"
            data-media="annotated"
            @click="mediaMode = 'annotated'"
          >
            标注图
          </button>
          <button
            type="button"
            role="tab"
            class="btn btn-sm"
            :class="mediaMode === 'both' ? 'btn-primary' : 'btn-ghost'"
            :aria-selected="mediaMode === 'both'"
            data-media="both"
            @click="mediaMode = 'both'"
          >
            并排查看
          </button>
        </div>
      </div>
      <div class="media-grid" :class="{ 'is-both': mediaMode === 'both' }">
        <figure v-if="mediaMode !== 'annotated'" class="media-panel" data-media-panel="original">
          <figcaption>
            <strong>原图</strong>
            <span>{{ recordState.original_filename || '原始上传图片' }}</span>
          </figcaption>
          <div class="media-frame">
            <AuthImage :src="originalUrl" :alt="`${recordState.title} 原图`" />
          </div>
        </figure>
        <figure v-if="mediaMode !== 'original'" class="media-panel" data-media-panel="annotated">
          <figcaption>
            <strong>标注图</strong>
            <span>凸点 / 盲符格 / 疑似漏点高亮</span>
          </figcaption>
          <div class="media-frame">
            <AuthImage :src="annotatedUrl" :alt="`${recordState.title} 标注图`" />
          </div>
        </figure>
      </div>
    </section>

    <section class="card card-pad suspected-card" data-testid="suspected-card">
      <div class="section-head">
        <div>
          <h2 class="section-title">
            疑似漏检提醒 <span class="count">{{ suspectedItems.length }}</span>
          </h2>
          <p class="section-sub">
            疑似漏点不阻断结果展示。请对照标注图中的高亮标记人工核对以下槽位，再决定是否重新识别或修正结果。
          </p>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" @click="mediaMode = 'annotated'">
          <AppIcon name="image" :size="15" />
          查看标注图
        </button>
      </div>
      <div v-if="!suspectedItems.length" class="suspected-empty">
        未发现疑似漏点；仍建议逐行核对原图。
      </div>
      <div v-else class="suspected-list">
        <article
          v-for="item in suspectedItems"
          :key="item.key"
          class="suspected-item"
          data-testid="suspected-item"
        >
          <div class="suspected-where">
            <strong>
              第 {{ item.line }} 行<template v-if="item.column !== null">
                · 第 {{ item.column }} 格</template
              >
            </strong>
            <span class="badge badge-red">suspicious：{{ item.suspicious ? '是' : '否' }}</span>
            <span class="suspected-conf">confidence：{{ confidenceText(item.confidence) }}</span>
          </div>
          <p class="suspected-slots">
            疑似漏点槽位：
            <template v-if="item.missingSlots.length">
              <span v-for="slot in item.missingSlots" :key="String(slot)" class="slot-chip">
                槽位 {{ slot }}
              </span>
            </template>
            <template v-else>—</template>
          </p>
          <p v-if="item.reasons.length" class="suspected-reasons">{{ item.reasons.join('；') }}</p>
        </article>
      </div>
    </section>

    <section class="card card-pad tokens-card" data-testid="tokens-card">
      <div class="section-head">
        <div>
          <h2 class="section-title">识别结果与常用字点选</h2>
          <p class="section-sub">
            按行展示 token。系统只输出音节拼音、数字与标点，不自动确定整句汉字；请人工点选常用字，或手动修改拼音与文本。
          </p>
        </div>
        <span class="tool-count">共 {{ tokens.length }} 个 token</span>
      </div>

      <div v-if="!tokens.length" class="tokens-empty">
        <p v-if="recordState.result?.decode_error">
          解码提示：{{ recordState.result.decode_error }}
        </p>
        <p v-else-if="recordState.status === 'failed'">本次识别失败，暂无识别结果。</p>
        <p v-else>暂无可展示的识别 token。</p>
      </div>

      <div v-else class="line-groups">
        <section
          v-for="group in lineGroups"
          :key="group.line"
          class="line-group"
          :data-line="group.line"
        >
          <header class="line-head">
            <h3>第 {{ group.line }} 行</h3>
            <span class="badge badge-gray">{{ group.items.length }} 个 token</span>
            <span v-if="group.suspicious" class="badge badge-red">含疑似漏检</span>
          </header>
          <div class="line-preview">
            <span class="preview-caption">行预览</span>
            <strong>{{ linePreview(group) }}</strong>
            <span v-if="linePinyin(group)" class="line-pinyin">拼音：{{ linePinyin(group) }}</span>
          </div>
          <div class="token-list">
            <article
              v-for="item in group.items"
              :key="item.index"
              class="token-card"
              :class="{ 'is-suspicious': item.token.suspicious }"
              :data-token-index="item.index"
            >
              <header class="token-head">
                <span class="token-index">#{{ item.index + 1 }}</span>
                <span class="badge" :class="`badge-${tokenKindTone(item.token.kind)}`">
                  {{ tokenKindLabel(item.token.kind) }}
                </span>
                <span class="token-kind-code">{{ item.token.kind }}</span>
                <span class="token-label">label：{{ tokenLabel(item.token) }}</span>
                <span class="token-conf">
                  置信度 {{ confidenceText(tokenConfidence(item.token)) }}
                </span>
                <span v-if="item.token.suspicious" class="badge badge-red">
                  suspicious · 疑似漏检
                </span>
              </header>

              <div class="token-meta">
                <span>kind：{{ item.token.kind }}</span>
                <span>selected_char：{{ draftFor(item.index).selected_char || '—' }}</span>
                <span>suspicious：{{ item.token.suspicious ? '是' : '否' }}</span>
                <span>confidence：{{ confidenceText(tokenConfidence(item.token)) }}</span>
              </div>

              <p
                v-if="item.token.suspicious && item.token.reasons && item.token.reasons.length"
                class="token-reasons"
              >
                疑点：{{ item.token.reasons.join('；') }}
              </p>

              <div class="token-preview" :class="{ 'is-picked': draftFor(item.index).selected_char }">
                <span class="preview-caption">当前显示</span>
                <strong>{{ displayText(item.index) }}</strong>
                <span v-if="draftFor(item.index).selected_char" class="preview-note">
                  人工点选：{{ draftFor(item.index).selected_char }}
                </span>
              </div>

              <div v-if="item.token.kind === 'syllable'" class="candidate-block">
                <div class="candidate-head">
                  <span class="candidate-title">常用字候选（人工点选）</span>
                  <span
                    v-if="draftFor(item.index).selected_char"
                    class="candidate-selected"
                  >
                    已选：<strong>{{ draftFor(item.index).selected_char }}</strong>
                    <button
                      type="button"
                      class="link-btn"
                      @click="clearSelected(item.index)"
                    >
                      取消点选
                    </button>
                  </span>
                  <span v-else class="candidate-selected is-empty">尚未点选，保留拼音</span>
                </div>
                <div
                  v-if="candidateChars(item.token).length"
                  class="candidate-list"
                  role="group"
                  :aria-label="`第 ${item.index + 1} 个音节的常用字候选`"
                >
                  <button
                    v-for="char in candidateChars(item.token)"
                    :key="char"
                    type="button"
                    class="candidate-btn"
                    :class="{ 'is-active': draftFor(item.index).selected_char === char }"
                    :aria-pressed="draftFor(item.index).selected_char === char"
                    :data-char="char"
                    @click="toggleCandidate(item.index, char)"
                  >
                    {{ char }}
                  </button>
                </div>
                <p v-else class="candidate-empty">
                  暂无常用字候选，可手动修改拼音或文本，或保留拼音等待人工确认。
                </p>
              </div>

              <div class="token-fields">
                <label class="token-field">
                  <span>拼音</span>
                  <input
                    v-model="draftFor(item.index).pinyin"
                    type="text"
                    class="input"
                    :aria-label="`第 ${item.index + 1} 个 token 的拼音`"
                    placeholder="可手动修改拼音"
                  />
                </label>
                <label class="token-field">
                  <span>显示文本</span>
                  <input
                    v-model="draftFor(item.index).text"
                    type="text"
                    class="input"
                    :aria-label="`第 ${item.index + 1} 个 token 的文本`"
                    placeholder="数字/标点文本，可手动编辑"
                  />
                </label>
              </div>
            </article>
          </div>
        </section>
      </div>
    </section>
  </div>
</template>

<style scoped>
.result-stack {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.result-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}

.result-title-block {
  min-width: min(100%, 320px);
  flex: 1 1 360px;
}

.title-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 2px;
}

.title-edit {
  flex: 1 1 260px;
  min-width: 200px;
}

.title-input {
  width: 100%;
  font-family: var(--font-serif);
  font-size: 22px;
  font-weight: 700;
  color: var(--ink);
  padding: 6px 12px;
  border-radius: 12px;
  background: var(--surface-soft);
}

.result-meta {
  margin: 8px 0 0;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.result-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
  align-items: center;
}

.save-hint {
  margin-top: 12px;
  padding: 9px 13px;
  border-radius: 11px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.export-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

.export-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--ink-2);
  font-size: 12.5px;
  margin-right: 4px;
}

.result-head-card .form-alert {
  margin-top: 12px;
  margin-bottom: 0;
}

.quality-card {
  border-radius: 18px;
  padding: 16px 20px;
  border: 1px solid var(--line);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.quality-card.is-warn {
  background: var(--gold-soft);
  border-color: rgba(177, 122, 44, 0.35);
  color: #6e4c17;
}

.quality-card.is-ok {
  background: var(--green-soft);
  border-color: rgba(27, 77, 61, 0.22);
  color: var(--green-deep);
}

.quality-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.quality-icon {
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  border-radius: 11px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.55);
}

.quality-head h2 {
  margin: 0 0 2px;
  font-family: var(--font-serif);
  font-size: 17px;
  line-height: 1.4;
}

.quality-head p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.75;
  opacity: 0.92;
}

.quality-issues {
  margin: 10px 0 0;
  padding-left: 20px;
  font-size: 13px;
  line-height: 1.8;
  font-weight: 600;
}

.quality-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin-top: 10px;
  font-size: 12px;
  opacity: 0.85;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
}

.stat-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  box-shadow: var(--shadow-sm);
}

.stat-card span {
  color: var(--muted);
  font-size: 12.5px;
}

.stat-card strong {
  font-family: var(--font-serif);
  font-size: 28px;
  line-height: 1.25;
  color: var(--ink);
}

.stat-card small {
  color: var(--faint);
  font-size: 10.5px;
  letter-spacing: 0.04em;
}

.stat-card.is-warn {
  background: var(--gold-soft);
  border-color: rgba(177, 122, 44, 0.3);
}

.stat-card.is-warn strong {
  color: var(--gold-deep);
}

.stat-card.is-alert {
  background: var(--danger-soft);
  border-color: rgba(176, 69, 56, 0.28);
}

.stat-card.is-alert strong {
  color: var(--danger);
}

.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.media-tabs {
  display: flex;
  gap: 6px;
  padding: 4px;
  border-radius: 12px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.media-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  margin-top: 14px;
}

.media-grid.is-both {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.media-panel {
  margin: 0;
  min-width: 0;
}

.media-panel figcaption {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 7px;
  font-size: 12.5px;
  color: var(--muted);
}

.media-panel figcaption strong {
  color: var(--ink-2);
  font-size: 13px;
}

.media-frame {
  height: clamp(300px, 48vh, 560px);
  border-radius: 14px;
  overflow: hidden;
  background: #14231d;
  border: 1px solid var(--line);
}

.suspected-empty,
.tokens-empty {
  margin-top: 12px;
  padding: 16px;
  border-radius: 12px;
  background: var(--surface-soft);
  border: 1px dashed var(--line-strong);
  color: var(--muted);
  font-size: 13px;
  line-height: 1.8;
}

.tokens-empty p {
  margin: 0;
}

.suspected-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
}

.suspected-item {
  padding: 12px 14px;
  border-radius: 13px;
  background: #fff7ef;
  border: 1px solid rgba(176, 69, 56, 0.25);
  border-left: 4px solid var(--danger);
  font-size: 12.5px;
  line-height: 1.75;
}

.suspected-where {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.suspected-where strong {
  color: var(--ink);
  font-size: 13.5px;
}

.suspected-conf {
  color: var(--muted);
}

.suspected-slots {
  margin: 6px 0 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.slot-chip {
  display: inline-flex;
  padding: 1px 9px;
  border-radius: 999px;
  background: var(--danger-soft);
  color: var(--danger);
  font-weight: 600;
  font-size: 12px;
}

.suspected-reasons {
  margin: 5px 0 0;
  color: var(--muted);
}

.tool-count {
  color: var(--muted);
  font-size: 12.5px;
  white-space: nowrap;
}

.line-groups {
  display: flex;
  flex-direction: column;
  gap: 18px;
  margin-top: 14px;
}

.line-group {
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: 14px;
  background: var(--surface-soft);
}

.line-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.line-head h3 {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 17px;
}

.line-preview {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 8px;
  padding: 9px 12px;
  border-radius: 11px;
  background: var(--surface);
  border: 1px solid var(--line);
  font-size: 13px;
}

.preview-caption {
  color: var(--muted);
  font-size: 11.5px;
  flex-shrink: 0;
}

.line-preview strong {
  font-size: 15px;
  color: var(--ink);
  word-break: break-word;
}

.line-pinyin {
  color: var(--muted);
  font-size: 12px;
}

.token-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 10px;
}

.token-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.token-card.is-suspicious {
  background: #fff7ef;
  border-color: rgba(176, 69, 56, 0.4);
  border-left: 4px solid var(--danger);
}

.token-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 10px;
}

.token-index {
  color: var(--muted);
  font-size: 12px;
  font-weight: 600;
}

.token-kind-code,
.token-label {
  color: var(--muted);
  font-size: 12px;
}

.token-conf {
  color: var(--ink-2);
  font-size: 12px;
}

.token-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
  color: var(--faint);
  font-size: 11.5px;
}

.token-reasons {
  margin: 0;
  color: var(--danger);
  font-size: 12.5px;
  line-height: 1.7;
}

.token-preview {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  padding: 7px 11px;
  border-radius: 10px;
  background: var(--surface-soft);
  border: 1px dashed var(--line-strong);
}

.token-preview.is-picked {
  background: var(--green-soft);
  border-style: solid;
  border-color: rgba(27, 77, 61, 0.25);
}

.token-preview strong {
  font-family: var(--font-serif);
  font-size: 22px;
  line-height: 1.2;
  color: var(--ink);
}

.preview-note {
  color: var(--green-deep);
  font-size: 12px;
}

.candidate-block {
  padding: 10px 11px;
  border-radius: 11px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.candidate-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 12px;
  font-size: 12.5px;
}

.candidate-title {
  color: var(--ink-2);
  font-weight: 600;
}

.candidate-selected {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--green-deep);
}

.candidate-selected.is-empty {
  color: var(--muted);
  font-weight: 400;
}

.candidate-list {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 8px;
}

.candidate-btn {
  min-width: 40px;
  padding: 5px 11px;
  border-radius: 10px;
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 17px;
  line-height: 1.4;
  cursor: pointer;
  transition:
    background 0.14s ease,
    border-color 0.14s ease,
    color 0.14s ease,
    transform 0.14s ease;
}

.candidate-btn:hover {
  border-color: var(--green);
  color: var(--green-deep);
}

.candidate-btn.is-active {
  background: var(--green);
  border-color: var(--green);
  color: #fffdf8;
  box-shadow: 0 6px 14px -8px rgba(18, 54, 43, 0.55);
}

.candidate-empty {
  margin: 7px 0 0;
  color: var(--muted);
  font-size: 12.5px;
}

.token-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.token-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.token-field > span {
  color: var(--muted);
  font-size: 11.5px;
}

.token-field .input {
  width: 100%;
  min-height: 38px;
  padding: 6px 10px;
  border-radius: 10px;
  font-size: 13px;
}

@media (max-width: 900px) {
  .stat-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .media-grid.is-both {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 620px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .token-fields {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
