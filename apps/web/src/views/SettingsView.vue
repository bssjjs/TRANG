<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import AppIcon from '../components/AppIcon.vue'
import { roleLabel } from '../labels'
import { toast } from '../ui'
import { formatDateTime } from '../util'
import type {
  ModelInfo,
  OperationLog,
  OperationLogList,
  ResetResult,
  SettingSchemaItem,
  SettingsPayload,
} from '../types'

const SETTING_FALLBACK_LABELS: Record<string, string> = {
  conf_threshold: '凸点置信度阈值',
  iou_threshold: 'NMS IoU 阈值',
  max_detections: '最大候选数',
  row_pitch: '行距先验',
  col_pitch: '列距先验',
}

const METRIC_LABELS: Record<string, string> = {
  map50: 'mAP@0.5',
  map50_95: 'mAP@0.5:0.95',
  map75: 'mAP@0.75',
  map: 'mAP',
  precision: '精确率 precision',
  recall: '召回率 recall',
  f1: 'F1',
  accuracy: '准确率 accuracy',
  loss: '损失 loss',
  val_loss: '验证损失 val_loss',
  fps: 'FPS',
  params: '参数量 params',
  size: '模型大小 size',
  latency: '推理延迟 latency',
  threshold: '阈值 threshold',
  cer: '字符错误率 CER',
  wer: '词错误率 WER',
  exact_match: '整句准确率 exact_match',
  top1: 'Top-1 准确率',
  top5: 'Top-5 准确率',
  error_rate: '错误率 error_rate',
  images: '页面数',
  gt_dots: '真值凸点数',
  pred_dots: '预测凸点数',
  tp_dots: '凸点 TP',
  fp_dots: '凸点 FP',
  fn_dots: '凸点 FN',
  dot_precision: '凸点精确率',
  dot_recall: '凸点召回率',
  dot_f1: '凸点 F1',
  gt_cells: '真值盲符数',
  pred_cells: '预测盲符数',
  matched_cells: '定位匹配盲符数',
  correct_cells: '识别正确盲符数',
  cell_recall: '盲符定位召回率',
  char_accuracy: '盲符识别准确率',
  matched_accuracy: '匹配盲符正确率',
  cell_precision: '盲符精确率',
  suspect_cells: '疑似漏点盲符格',
  suspect_slots: '疑似漏点槽位',
  mean_angle_deg: '平均校正角度',
}

interface MetricEntry {
  path: string
  label: string
  value: string
}

interface FieldState {
  item: SettingSchemaItem
  original: number
  value: number | null
  error: string
  changed: boolean
  label: string
  description: string
}

/* ---------- 模型信息 ---------- */

const model = ref<ModelInfo | null>(null)
const modelLoading = ref(false)
const modelError = ref('')
const modelHint = ref('')

const modelReady = computed(() => model.value?.model_ready === true)
const modelName = computed(() => model.value?.model_name?.trim() || 'YOLO 凸点检测模型')
const modelEngine = computed(() => model.value?.engine?.trim() || '—')
const modelCardError = computed(() => (model.value?.card_error ?? '').toString().trim())

const modelClasses = computed(() => {
  const raw = model.value?.classes
  if (Array.isArray(raw)) return raw.map((item) => String(item)).join('、')
  if (typeof raw === 'string' && raw.trim()) return raw
  return '—'
})

const modelExtraRows = computed(() => {
  const info = model.value
  if (!info) return []
  const rows: Array<{ label: string; value: string }> = []
  if (info.dataset) rows.push({ label: '数据集', value: String(info.dataset) })
  if (info.model) rows.push({ label: '模型标识', value: String(info.model) })
  if (info.input_size !== undefined && info.input_size !== null) {
    rows.push({ label: '输入尺寸', value: `${info.input_size} × ${info.input_size}` })
  }
  if (info.task) rows.push({ label: '任务类型', value: String(info.task) })
  if (info.model_dir) rows.push({ label: '模型目录', value: String(info.model_dir) })
  return rows
})

function formatMetric(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '—'
    if (Number.isInteger(value)) return String(value)
    return String(Number(value.toFixed(4)))
  }
  if (typeof value === 'string') return value.trim() || '—'
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function labelForKey(path: string): string {
  const parts = path.split('.')
  return parts
    .map((part) => {
      const base = part.replace(/\[\d+\]$/, '')
      return METRIC_LABELS[base] ?? METRIC_LABELS[base.toLowerCase()] ?? base
    })
    .join(' / ')
}

function flattenValue(
  value: unknown,
  prefix = '',
  depth = 0,
  out: MetricEntry[] = [],
): MetricEntry[] {
  if (out.length >= 48) return out
  if (value === null || value === undefined) return out
  if (typeof value !== 'object') {
    out.push({
      path: prefix || 'value',
      label: prefix ? labelForKey(prefix) : '值',
      value: formatMetric(value),
    })
    return out
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return out
    const primitiveOnly = value.every(
      (item) => item === null || (typeof item !== 'object' && typeof item !== 'function'),
    )
    if (primitiveOnly) {
      out.push({
        path: prefix || 'value',
        label: prefix ? labelForKey(prefix) : '值',
        value: value.map((item) => formatMetric(item)).join('、'),
      })
      return out
    }
    if (depth >= 4) return out
    value.forEach((item, index) => {
      flattenValue(item, prefix ? `${prefix}[${index + 1}]` : `[${index + 1}]`, depth + 1, out)
    })
    return out
  }
  const entries = Object.entries(value as Record<string, unknown>)
  if (!entries.length) return out
  if (depth >= 4) return out
  for (const [key, child] of entries) {
    const path = prefix ? `${prefix}.${key}` : key
    flattenValue(child, path, depth + 1, out)
  }
  return out
}

const metricSections = computed(() => {
  const metrics = model.value?.metrics ?? {}
  const defs = [
    { key: 'val', title: '验证集指标', hint: 'metrics.val', value: metrics.val },
    { key: 'test', title: '测试集指标', hint: 'metrics.test', value: metrics.test },
    {
      key: 'traditional',
      title: '传统方法对照',
      hint: 'metrics.traditional',
      value: metrics.traditional,
    },
    {
      key: 'layout',
      title: '版面链路指标',
      hint: 'metrics.layout',
      value: metrics.layout,
    },
  ]
  return defs.map((def) => ({ ...def, entries: flattenValue(def.value) }))
})

const trainingEntries = computed(() => flattenValue(model.value?.training))

const notesText = computed(() => {
  const notes = model.value?.notes
  if (typeof notes === 'string') return notes.trim()
  const entries = flattenValue(notes)
  return entries.map((entry) => `${entry.label}：${entry.value}`).join('；')
})

async function loadModel(): Promise<void> {
  modelLoading.value = true
  modelError.value = ''
  modelHint.value = ''
  try {
    model.value = await api.get<ModelInfo>('/system/model')
  } catch (error) {
    modelError.value = errorMessage(error)
    modelHint.value = errorHint(error)
  } finally {
    modelLoading.value = false
  }
}

/* ---------- 系统参数 ---------- */

const schema = ref<SettingSchemaItem[]>([])
const settings = ref<Record<string, number>>({})
const drafts = reactive<Record<string, string | number>>({})
const loadingSettings = ref(false)
const saving = ref(false)
const settingsError = ref('')
const settingsHint = ref('')
const saveError = ref('')
const saveHint = ref('')
const saveMessage = ref('')

function toFiniteNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return null
}

function fieldLabel(item: SettingSchemaItem): string {
  return (item.label || '').trim() || SETTING_FALLBACK_LABELS[item.key] || item.key
}

function fieldDescription(item: SettingSchemaItem): string {
  return (item.description || '').trim()
}

function originalValue(item: SettingSchemaItem): number {
  const fromSettings = toFiniteNumber(settings.value[item.key])
  if (fromSettings !== null) return fromSettings
  const fromSchema = toFiniteNumber(item.value)
  if (fromSchema !== null) return fromSchema
  const fromDefault = toFiniteNumber(item.default)
  if (fromDefault !== null) return fromDefault
  return 0
}

function resetDraftsFromServer(): void {
  for (const key of Object.keys(drafts)) delete drafts[key]
  for (const item of schema.value) {
    drafts[item.key] = String(originalValue(item))
  }
}

function parseField(item: SettingSchemaItem): FieldState {
  const raw = drafts[item.key]
  const text = (typeof raw === 'number' ? String(raw) : (raw ?? '')).trim()
  const original = originalValue(item)
  const base = {
    item,
    original,
    label: fieldLabel(item),
    description: fieldDescription(item),
  }
  if (text === '') {
    return { ...base, value: null, error: `${base.label} 不能为空`, changed: false }
  }
  const numeric = Number(text)
  if (!Number.isFinite(numeric)) {
    return { ...base, value: null, error: `${base.label} 必须填写数字`, changed: false }
  }
  const isInteger = item.type === 'int' || item.type === 'integer'
  if (isInteger && !Number.isInteger(numeric)) {
    return { ...base, value: null, error: `${base.label} 必须是整数`, changed: false }
  }
  const min = toFiniteNumber(item.min)
  const max = toFiniteNumber(item.max)
  if (min !== null && numeric < min) {
    return { ...base, value: null, error: `${base.label} 不能小于 ${min}`, changed: false }
  }
  if (max !== null && numeric > max) {
    return { ...base, value: null, error: `${base.label} 不能大于 ${max}`, changed: false }
  }
  return {
    ...base,
    value: numeric,
    error: '',
    changed: numeric !== original,
  }
}

const fieldStates = computed<FieldState[]>(() => schema.value.map((item) => parseField(item)))
const changedFields = computed(() =>
  fieldStates.value.filter((state) => state.changed && state.error === ''),
)

async function loadSettings(): Promise<void> {
  loadingSettings.value = true
  settingsError.value = ''
  settingsHint.value = ''
  saveError.value = ''
  saveHint.value = ''
  saveMessage.value = ''
  try {
    const payload = await api.get<SettingsPayload>('/system/settings')
    schema.value = Array.isArray(payload.schema) ? payload.schema : []
    settings.value = { ...(payload.settings ?? {}) }
    resetDraftsFromServer()
  } catch (error) {
    settingsError.value = errorMessage(error)
    settingsHint.value = errorHint(error)
  } finally {
    loadingSettings.value = false
  }
}

function restoreDefaults(): void {
  for (const item of schema.value) {
    const fallback = toFiniteNumber(item.default) ?? originalValue(item)
    drafts[item.key] = String(fallback)
  }
  saveError.value = ''
  saveHint.value = ''
  saveMessage.value = '已填入默认值，尚未保存；点击“保存参数”后才会生效。'
}

async function saveSettings(): Promise<void> {
  if (saving.value) return
  saveMessage.value = ''
  saveError.value = ''
  saveHint.value = ''
  const invalid = fieldStates.value.find((state) => state.error)
  if (invalid) {
    saveError.value = '参数校验未通过，请先修正标红的输入项'
    saveHint.value = invalid.error
    return
  }
  const payload: Record<string, number> = {}
  for (const state of fieldStates.value) {
    if (state.changed && state.value !== null) payload[state.item.key] = state.value
  }
  if (Object.keys(payload).length === 0) {
    saveMessage.value = '没有需要保存的修改'
    return
  }
  saving.value = true
  try {
    const result = await api.put<SettingsPayload>('/system/settings', payload)
    if (result && typeof result === 'object' && Array.isArray(result.schema)) {
      schema.value = result.schema
      settings.value = { ...(result.settings ?? {}) }
    } else {
      settings.value = { ...settings.value, ...payload }
      schema.value = schema.value.map((item) =>
        item.key in payload ? { ...item, value: payload[item.key] } : item,
      )
    }
    resetDraftsFromServer()
    saveMessage.value = `已保存 ${Object.keys(payload).length} 项系统参数`
    toast('系统参数已保存')
  } catch (error) {
    saveError.value = errorMessage(error)
    saveHint.value = errorHint(error)
  } finally {
    saving.value = false
  }
}

/* ---------- 恢复默认并清空测试记录 ---------- */

const resetting = ref(false)
const resetError = ref('')
const resetHint = ref('')
const resetMessage = ref('')

async function resetSystem(): Promise<void> {
  if (resetting.value) return
  const confirmed = window.confirm(
    '确定恢复默认参数并清空全部识别测试记录吗？该操作会删除所有识别记录及其原图、标注图和人工校对结果，且无法恢复；账号与操作日志不会受影响。',
  )
  if (!confirmed) return
  resetting.value = true
  resetError.value = ''
  resetHint.value = ''
  resetMessage.value = ''
  try {
    const result = await api.post<ResetResult>('/system/reset', { confirm: true })
    const cleared =
      typeof result?.cleared_recognitions === 'number' &&
      Number.isFinite(result.cleared_recognitions)
        ? result.cleared_recognitions
        : 0
    resetMessage.value = `已恢复默认参数并清空 ${cleared} 条识别测试记录`
    toast(resetMessage.value)
    await Promise.all([loadSettings(), loadModel()])
  } catch (error) {
    resetError.value = errorMessage(error)
    resetHint.value = errorHint(error)
  } finally {
    resetting.value = false
  }
}

/* ---------- 操作日志 ---------- */

const logs = ref<OperationLog[]>([])
const logsTotal = ref(0)
const logsLoading = ref(false)
const logsError = ref('')
const logsHint = ref('')
const logsLoadedOnce = ref(false)

async function loadLogs(): Promise<void> {
  logsLoading.value = true
  logsError.value = ''
  logsHint.value = ''
  try {
    const payload = await api.get<OperationLogList | OperationLog[]>(
      '/system/logs?limit=100',
    )
    if (Array.isArray(payload)) {
      logs.value = payload
      logsTotal.value = payload.length
    } else {
      logs.value = Array.isArray(payload?.items) ? payload.items : []
      logsTotal.value =
        typeof payload?.total === 'number' && Number.isFinite(payload.total)
          ? payload.total
          : logs.value.length
    }
  } catch (error) {
    logsError.value = errorMessage(error)
    logsHint.value = errorHint(error)
  } finally {
    logsLoading.value = false
    logsLoadedOnce.value = true
  }
}

function logActor(log: OperationLog): string {
  const name = (log.actor_username || '').trim()
  if (!name) return '—'
  const role = (log.actor_role || '').trim()
  return role ? `${name}（${roleLabel(role)}）` : name
}

function logTarget(log: OperationLog): string {
  const type = (log.target_type || '').trim()
  const id =
    log.target_id === null || log.target_id === undefined ? '' : String(log.target_id).trim()
  if (type && id) return `${type} #${id}`
  return type || id || '—'
}

onMounted(() => {
  void loadModel()
  void loadSettings()
  void loadLogs()
})
</script>

<template>
  <div class="settings-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">SYSTEM CONFIGURATION</p>
        <h1 class="page-title">系统设置</h1>
        <p class="page-sub">
          查看凸点检测模型状态与评估指标，调整识别阈值与先验参数，管理测试数据并审计管理员操作日志。
        </p>
      </div>
      <div class="head-actions">
        <span class="badge badge-green">管理员</span>
      </div>
    </header>

    <!-- 模型信息 -->
    <section class="card card-pad" data-testid="model-card">
      <div class="section-head">
        <div>
          <h2 class="section-title">凸点检测模型</h2>
          <p class="section-sub">模型状态与评估指标来自后端模型卡；未提供的指标显示为“暂无”。</p>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" :disabled="modelLoading" @click="loadModel">
          <span v-if="modelLoading" class="spinner spinner-sm"></span>
          <AppIcon v-else name="refresh" :size="15" />
          刷新模型信息
        </button>
      </div>

      <div v-if="modelLoading && !model" class="inline-state" role="status">
        <span class="spinner"></span>
        <span>正在读取模型状态…</span>
      </div>

      <div v-else-if="modelError" class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ modelError }}</strong>
          <p v-if="modelHint">{{ modelHint }}</p>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" @click="loadModel">重试</button>
      </div>

      <template v-else-if="model">
        <div class="model-summary">
          <div class="model-status" :class="modelReady ? 'is-ready' : 'is-not-ready'">
            <span class="model-status-icon">
              <AppIcon :name="modelReady ? 'check' : 'alert'" :size="22" />
            </span>
            <div>
              <p class="eyebrow">MODEL STATUS</p>
              <h3>{{ modelName }}</h3>
              <div class="status-line">
                <span class="badge" :class="modelReady ? 'badge-green' : 'badge-red'">
                  {{ modelReady ? '模型就绪' : '模型未就绪' }}
                </span>
                <span class="engine-text">推理引擎：{{ modelEngine }}</span>
              </div>
            </div>
          </div>
          <dl class="model-facts">
            <div>
              <dt>检测类别 classes</dt>
              <dd>{{ modelClasses }}</dd>
            </div>
            <div>
              <dt>引擎 engine</dt>
              <dd>{{ modelEngine }}</dd>
            </div>
            <div v-for="row in modelExtraRows" :key="row.label">
              <dt>{{ row.label }}</dt>
              <dd>{{ row.value }}</dd>
            </div>
          </dl>
        </div>

        <div v-if="modelCardError" class="form-alert form-alert-error model-card-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>模型加载提示</strong>
            <p>{{ modelCardError }}</p>
          </div>
        </div>

        <div class="metrics-grid">
          <article
            v-for="section in metricSections"
            :key="section.key"
            class="metric-card"
            :data-metric="section.key"
          >
            <header class="metric-head">
              <h3>{{ section.title }}</h3>
              <code>{{ section.hint }}</code>
            </header>
            <dl v-if="section.entries.length" class="metric-list">
              <div v-for="entry in section.entries" :key="entry.path" class="metric-row">
                <dt :title="entry.path">{{ entry.label }}</dt>
                <dd>{{ entry.value }}</dd>
              </div>
            </dl>
            <p v-else class="metric-empty">暂无</p>
          </article>
        </div>

        <div class="model-details">
          <div class="detail-block">
            <h3>训练信息 training</h3>
            <dl v-if="trainingEntries.length" class="metric-list">
              <div v-for="entry in trainingEntries" :key="entry.path" class="metric-row">
                <dt :title="entry.path">{{ entry.label }}</dt>
                <dd>{{ entry.value }}</dd>
              </div>
            </dl>
            <p v-else class="metric-empty">暂无</p>
          </div>
          <div class="detail-block">
            <h3>说明 notes</h3>
            <p v-if="notesText" class="notes-text">{{ notesText }}</p>
            <p v-else class="metric-empty">暂无</p>
          </div>
        </div>
      </template>
    </section>

    <!-- 系统参数 -->
    <section class="card card-pad" data-testid="settings-card">
      <div class="section-head">
        <div>
          <h2 class="section-title">识别参数</h2>
          <p class="section-sub">
            参数会用于后续上传的识别与“重新识别”，不会自动重算已有历史记录；只提交修改过的字段。
          </p>
        </div>
        <button
          type="button"
          class="btn btn-sm btn-ghost"
          :disabled="loadingSettings || saving"
          @click="loadSettings"
        >
          <span v-if="loadingSettings" class="spinner spinner-sm"></span>
          <AppIcon v-else name="refresh" :size="15" />
          重新载入
        </button>
      </div>

      <div v-if="loadingSettings && !schema.length" class="inline-state" role="status">
        <span class="spinner"></span>
        <span>正在读取系统参数…</span>
      </div>

      <div v-else-if="settingsError" class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ settingsError }}</strong>
          <p v-if="settingsHint">{{ settingsHint }}</p>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" @click="loadSettings">重试</button>
      </div>

      <form v-else class="settings-form" novalidate @submit.prevent="saveSettings">
        <div v-if="fieldStates.length" class="settings-grid">
          <div
            v-for="state in fieldStates"
            :key="state.item.key"
            class="field setting-field"
            :class="{ 'has-error': Boolean(state.error) }"
            :data-setting="state.item.key"
          >
            <label class="field-label" :for="`setting-${state.item.key}`">
              <span>{{ state.label }}</span>
              <code class="setting-key">{{ state.item.key }}</code>
              <span v-if="state.changed" class="badge badge-gold">已修改</span>
            </label>
            <input
              :id="`setting-${state.item.key}`"
              v-model="drafts[state.item.key]"
              class="input"
              type="number"
              inputmode="decimal"
              :name="state.item.key"
              :aria-label="state.label"
              :step="state.item.type === 'int' || state.item.type === 'integer' ? 1 : 'any'"
              :min="state.item.min"
              :max="state.item.max"
            />
            <p v-if="state.description" class="field-hint">{{ state.description }}</p>
            <p class="field-meta">
              默认值 {{ state.item.default }} · 范围 {{ state.item.min }} – {{ state.item.max }}
              <template v-if="state.item.type === 'int' || state.item.type === 'integer'">
                · 整数
              </template>
            </p>
            <p v-if="state.error" class="field-error" role="alert">{{ state.error }}</p>
          </div>
        </div>
        <p v-else class="inline-empty">暂无可配置的系统参数。</p>

        <div v-if="saveError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="18" />
          <div>
            <strong>{{ saveError }}</strong>
            <p v-if="saveHint">{{ saveHint }}</p>
          </div>
        </div>
        <div v-if="saveMessage" class="form-alert form-alert-success" role="status">
          <AppIcon name="check" :size="18" />
          <div>
            <strong>{{ saveMessage }}</strong>
          </div>
        </div>

        <div class="settings-actions">
          <button
            type="submit"
            class="btn btn-primary"
            data-action="save-settings"
            :disabled="saving || loadingSettings"
          >
            <span v-if="saving" class="spinner spinner-sm"></span>
            <AppIcon v-else name="save" :size="16" />
            {{ saving ? '正在保存…' : '保存参数' }}
          </button>
          <button
            type="button"
            class="btn btn-ghost"
            data-action="restore-defaults"
            :disabled="saving || loadingSettings || !fieldStates.length"
            @click="restoreDefaults"
          >
            <AppIcon name="refresh" :size="16" />
            恢复默认值
          </button>
          <span class="pending-note">
            <template v-if="changedFields.length">
              已修改 {{ changedFields.length }} 项，保存时只提交这些字段。
            </template>
            <template v-else>当前值与已保存参数一致。</template>
          </span>
        </div>
      </form>
    </section>

    <!-- 危险操作 -->
    <section class="card card-pad danger-card" data-testid="reset-card">
      <div class="danger-row">
        <div>
          <h2 class="section-title">恢复默认参数并清空测试记录</h2>
          <p class="section-sub">
            将所有识别参数恢复为默认值，并清空全部识别测试记录（含原图、标注图与人工校对结果）。该操作不可恢复，需要二次确认；账号与操作日志会保留。
          </p>
        </div>
        <button
          type="button"
          class="btn btn-danger-soft"
          data-action="reset-system"
          :disabled="resetting"
          @click="resetSystem"
        >
          <span v-if="resetting" class="spinner spinner-sm"></span>
          <AppIcon v-else name="trash" :size="16" />
          {{ resetting ? '正在重置…' : '恢复默认参数并清空测试记录' }}
        </button>
      </div>
      <div v-if="resetError" class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ resetError }}</strong>
          <p v-if="resetHint">{{ resetHint }}</p>
        </div>
      </div>
      <div v-if="resetMessage" class="form-alert form-alert-success" role="status">
        <AppIcon name="check" :size="18" />
        <div>
          <strong>{{ resetMessage }}</strong>
        </div>
      </div>
    </section>

    <!-- 操作日志 -->
    <section class="card logs-card" data-testid="logs-card">
      <div class="logs-head">
        <div>
          <h2 class="section-title">操作日志</h2>
          <p class="section-sub">
            仅管理员可见，展示最近 100 条关键操作（登录、识别、校对、删除、参数修改、重置等）。
          </p>
        </div>
        <div class="logs-head-actions">
          <span v-if="logsLoadedOnce" class="log-count">共 {{ logsTotal }} 条</span>
          <button
            type="button"
            class="btn btn-sm btn-ghost"
            data-action="refresh-logs"
            :disabled="logsLoading"
            @click="loadLogs"
          >
            <span v-if="logsLoading" class="spinner spinner-sm"></span>
            <AppIcon v-else name="refresh" :size="15" />
            刷新日志
          </button>
        </div>
      </div>

      <div v-if="logsError" class="form-alert form-alert-error logs-alert" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ logsError }}</strong>
          <p v-if="logsHint">{{ logsHint }}</p>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" @click="loadLogs">重试</button>
      </div>

      <div v-if="logsLoading && !logs.length" class="inline-state" role="status">
        <span class="spinner"></span>
        <span>正在加载操作日志…</span>
      </div>

      <div v-else-if="!logs.length" class="inline-empty">
        <AppIcon name="clock" :size="18" />
        <span>暂无操作日志</span>
      </div>

      <div v-else class="logs-table-wrap">
        <table class="logs-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>操作者</th>
              <th>动作</th>
              <th>对象</th>
              <th>详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="log in logs" :key="log.id">
              <td class="cell-time">{{ formatDateTime(log.created_at) }}</td>
              <td class="cell-actor">{{ logActor(log) }}</td>
              <td><code class="action-code">{{ log.action }}</code></td>
              <td class="cell-target">{{ logTarget(log) }}</td>
              <td class="cell-detail" :title="log.detail || ''">{{ log.detail || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.settings-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.inline-state {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 26px 4px;
  color: var(--muted);
  font-size: 13px;
}

.inline-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 26px 12px;
  border-radius: 12px;
  background: var(--surface-soft);
  border: 1px dashed var(--line-strong);
  color: var(--muted);
  font-size: 13px;
}

.model-summary {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr);
  gap: 16px;
  margin-top: 14px;
}

.model-status {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 18px;
  border-radius: 16px;
  border: 1px solid var(--line);
}

.model-status.is-ready {
  background: var(--green-soft);
  border-color: rgba(27, 77, 61, 0.24);
}

.model-status.is-not-ready {
  background: var(--danger-soft);
  border-color: rgba(176, 69, 56, 0.3);
}

.model-status-icon {
  flex-shrink: 0;
  width: 44px;
  height: 44px;
  border-radius: 13px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.6);
}

.model-status.is-ready .model-status-icon {
  color: var(--green-deep);
}

.model-status.is-not-ready .model-status-icon {
  color: var(--danger);
}

.model-status h3 {
  margin: 2px 0 8px;
  font-family: var(--font-serif);
  font-size: 20px;
  color: var(--ink);
}

.status-line {
  display: flex;
  align-items: center;
  gap: 8px 12px;
  flex-wrap: wrap;
}

.engine-text {
  color: var(--muted);
  font-size: 12.5px;
}

.model-facts {
  margin: 0;
  padding: 16px 18px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.model-facts > div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 14px;
  font-size: 12.5px;
  line-height: 1.7;
}

.model-facts dt {
  color: var(--muted);
  flex-shrink: 0;
}

.model-facts dd {
  margin: 0;
  color: var(--ink);
  font-weight: 600;
  text-align: right;
  word-break: break-all;
}

.model-card-error {
  margin: 14px 0 0;
}

.metrics-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 14px;
}

.metric-card {
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
  padding: 13px 15px;
  min-width: 0;
}

.metric-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}

.metric-head h3 {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 15px;
  color: var(--ink);
}

.metric-head code,
.setting-key {
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Consolas, monospace);
  font-size: 11px;
  color: var(--faint);
  background: var(--surface-soft);
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 1px 6px;
}

.metric-list {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.metric-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  font-size: 12.5px;
  line-height: 1.7;
}

.metric-row dt {
  color: var(--muted);
  min-width: 0;
  word-break: break-word;
}

.metric-row dd {
  margin: 0;
  color: var(--ink);
  font-weight: 600;
  text-align: right;
  word-break: break-word;
}

.metric-empty {
  margin: 4px 0 0;
  color: var(--faint);
  font-size: 12.5px;
}

.model-details {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-top: 12px;
}

.detail-block {
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface-soft);
  padding: 13px 15px;
  min-width: 0;
}

.detail-block h3 {
  margin: 0 0 6px;
  font-family: var(--font-serif);
  font-size: 15px;
  color: var(--ink);
}

.notes-text {
  margin: 0;
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-word;
}

.settings-form {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px 16px;
}

.setting-field {
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface-soft);
  padding: 13px 14px;
  min-width: 0;
}

.setting-field.has-error {
  border-color: rgba(176, 69, 56, 0.5);
  background: #fff8f5;
}

.setting-field .field-label {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}

.setting-field .input {
  width: 100%;
  margin-top: 6px;
  min-height: 40px;
  padding: 7px 11px;
  border-radius: 11px;
  font-size: 14px;
}

.field-meta {
  margin: 6px 0 0;
  color: var(--faint);
  font-size: 11.5px;
  line-height: 1.6;
}

.field-error {
  margin: 5px 0 0;
  color: var(--danger);
  font-size: 12px;
  font-weight: 600;
}

.settings-form .form-alert,
.danger-card .form-alert {
  margin: 0;
}

.settings-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 9px;
}

.pending-note {
  color: var(--muted);
  font-size: 12.5px;
}

.danger-card {
  border-color: rgba(176, 69, 56, 0.22);
}

.danger-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.danger-row .section-sub {
  max-width: 640px;
}

.danger-card .form-alert {
  margin-top: 12px;
}

.logs-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding: 16px 18px 14px;
  border-bottom: 1px solid var(--line);
}

.logs-head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.log-count {
  color: var(--muted);
  font-size: 12.5px;
  white-space: nowrap;
}

.logs-alert {
  margin: 12px 16px 0;
}

.logs-card .inline-state,
.logs-card .inline-empty {
  margin: 14px 18px 18px;
}

.logs-table-wrap {
  overflow-x: auto;
  padding: 4px 6px 10px;
}

.logs-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
  min-width: 680px;
}

.logs-table th {
  text-align: left;
  padding: 9px 12px;
  color: var(--muted);
  font-weight: 600;
  font-size: 12px;
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
}

.logs-table td {
  padding: 9px 12px;
  border-bottom: 1px solid var(--line);
  color: var(--ink-2);
  vertical-align: top;
  line-height: 1.65;
}

.logs-table tbody tr:last-child td {
  border-bottom: none;
}

.logs-table tbody tr:hover td {
  background: var(--surface-soft);
}

.cell-time,
.cell-actor,
.cell-target {
  white-space: nowrap;
}

.cell-actor {
  color: var(--ink);
  font-weight: 600;
}

.cell-detail {
  max-width: 420px;
  word-break: break-word;
}

.action-code {
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Consolas, monospace);
  font-size: 11.5px;
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--ink-2);
  white-space: nowrap;
}

@media (max-width: 900px) {
  .model-summary,
  .model-details {
    grid-template-columns: minmax(0, 1fr);
  }

  .metrics-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 680px) {
  .settings-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
