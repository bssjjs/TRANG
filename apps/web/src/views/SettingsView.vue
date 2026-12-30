<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import { auth, isAdmin } from '../auth'
import { roleLabel } from '../labels'
import { toast } from '../ui'
import { formatDateTime, formatPercent, formatThreshold } from '../util'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'

interface ThresholdMetrics {
  precision?: number | null
  recall?: number | null
  f1?: number | null
  localization_recall?: number | null
  tp?: number | null
  fp?: number | null
  fn?: number | null
  [key: string]: unknown
}

interface ThresholdInfo {
  selected?: number | null
  effective?: number | null
  override?: number | null
  is_overridden?: boolean
  criterion?: string | null
  iou?: number | null
  selected_metrics?: ThresholdMetrics | null
  fallback?: unknown
}

interface ValInfo {
  metrics?: Record<string, unknown> | null
  source?: string | null
}

interface TestOverall {
  images?: number | null
  gt?: number | null
  pred?: number | null
  tp?: number | null
  fp?: number | null
  fn?: number | null
  precision?: number | null
  recall?: number | null
  f1?: number | null
  localization_recall?: number | null
  [key: string]: unknown
}

interface TestInfo {
  run_id?: string | null
  evaluated_at?: string | null
  threshold?: number | null
  iou_threshold?: number | null
  nms_iou?: number | null
  metrics?: Record<string, unknown> | null
  overall?: TestOverall | null
  predictions?: string | null
  note?: string | null
}

interface OnnxInfo {
  path?: string | null
  input?: unknown
  opset?: number | null
  [key: string]: unknown
}

interface ModelInfo {
  dataset?: string | null
  model?: string | null
  model_dir?: string | null
  num_classes?: number | null
  classes?: unknown
  created_at?: string | null
  source_run?: string | null
  aliases?: unknown
  threshold?: ThresholdInfo | null
  val?: ValInfo | null
  test?: TestInfo | null
  onnx?: OnnxInfo | null
  note?: string | null
}

interface HealthInfo {
  status?: string
  service?: string
  version?: string
}

interface AliasItem {
  key: string
  name: string
  target: string
}

interface MetricItem {
  key: string
  label: string
  display: string
  raw: string
  missing: boolean
}

interface MetricDefinition {
  key: string
  label: string
  kind: 'percent' | 'count' | 'decimal'
}

const VAL_METRICS: MetricDefinition[] = [
  { key: 'mAP50', label: 'mAP@0.5', kind: 'percent' },
  { key: 'mAP50_95', label: 'mAP@0.5:0.95', kind: 'percent' },
  { key: 'precision', label: 'Precision（精确率）', kind: 'percent' },
  { key: 'recall', label: 'Recall（召回率）', kind: 'percent' },
  { key: 'fitness', label: 'Fitness（综合适应度）', kind: 'decimal' },
]

// 与归档模型卡 test.metrics 的真实结构对齐（mAP50 / mAP50_95）。
const TEST_METRICS: MetricDefinition[] = [
  { key: 'mAP50', label: 'mAP@0.5', kind: 'percent' },
  { key: 'mAP50_95', label: 'mAP@0.5:0.95', kind: 'percent' },
]

// 与 test.overall 的真实结构对齐：pred 为预测框数，localization_recall 为定位召回率。
const OVERALL_METRICS: MetricDefinition[] = [
  { key: 'images', label: '图像数', kind: 'count' },
  { key: 'gt', label: 'GT 框数', kind: 'count' },
  { key: 'pred', label: '预测框数', kind: 'count' },
  { key: 'tp', label: 'TP（真正例）', kind: 'count' },
  { key: 'fp', label: 'FP（假正例）', kind: 'count' },
  { key: 'fn', label: 'FN（假负例）', kind: 'count' },
  { key: 'precision', label: 'Precision（精确率）', kind: 'percent' },
  { key: 'recall', label: 'Recall（召回率）', kind: 'percent' },
  { key: 'f1', label: 'F1', kind: 'percent' },
  { key: 'localization_recall', label: '定位召回率', kind: 'percent' },
]

// 与 threshold.selected_metrics 的真实结构对齐（precision/recall/f1/localization_recall + TP/FP/FN）。
const THRESHOLD_METRICS: MetricDefinition[] = [
  { key: 'precision', label: 'Precision（精确率）', kind: 'percent' },
  { key: 'recall', label: 'Recall（召回率）', kind: 'percent' },
  { key: 'f1', label: 'F1', kind: 'percent' },
  { key: 'localization_recall', label: '定位召回率', kind: 'percent' },
  { key: 'tp', label: 'TP（真正例）', kind: 'count' },
  { key: 'fp', label: 'FP（假正例）', kind: 'count' },
  { key: 'fn', label: 'FN（假负例）', kind: 'count' },
]

/* ------------------------------ 模型与健康状态 ------------------------------ */

const model = ref<ModelInfo | null>(null)
const health = ref<HealthInfo | null>(null)
const loading = ref(true)
const loadError = ref('')
const loadErrorHint = ref('')
let loadSeq = 0

const admin = computed<boolean>(() => isAdmin())

function toFiniteNumber(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

function formatText(value: unknown, fallback = '—'): string {
  if (value === null || value === undefined) return fallback
  if (typeof value === 'string') return value.trim() ? value : fallback
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : fallback
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (Array.isArray(value)) {
    const parts = value.map((item) => formatText(item, '')).filter((item) => item !== '')
    return parts.length ? parts.join(' / ') : fallback
  }
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value)
    } catch {
      return fallback
    }
  }
  return fallback
}

function formatRawNumber(value: number): string {
  return String(Number(value.toFixed(4)))
}

function formatMetric(def: MetricDefinition, value: unknown): MetricItem {
  const num = toFiniteNumber(value)
  if (num === null) {
    return { key: def.key, label: def.label, display: '—', raw: '未记录', missing: true }
  }
  let display = ''
  let raw = ''
  if (def.kind === 'percent') {
    display = formatPercent(num, 2)
    raw = `原始值 ${formatRawNumber(num)}（0–1）`
  } else if (def.kind === 'count') {
    display = String(Math.round(num))
  } else {
    display = formatRawNumber(num)
    raw = `原始值 ${formatRawNumber(num)}`
  }
  return { key: def.key, label: def.label, display, raw, missing: false }
}

function hasMetricSource(source: unknown): source is Record<string, unknown> {
  return Boolean(source && typeof source === 'object' && !Array.isArray(source) && Object.keys(source).length > 0)
}

function buildMetrics(
  source: Record<string, unknown> | null | undefined,
  defs: MetricDefinition[],
): MetricItem[] {
  if (!hasMetricSource(source)) return []
  // 只要模型卡提供了该组指标对象，就保留全部定义指标；缺失项显示占位符，避免误报整组为空。
  return defs.map((def) => formatMetric(def, source[def.key]))
}

const threshold = computed<ThresholdInfo>(() => model.value?.threshold ?? {})

const aliases = computed<AliasItem[]>(() => {
  const raw = model.value?.aliases
  if (!raw) return []
  if (Array.isArray(raw)) {
    const items: AliasItem[] = []
    raw.forEach((entry, index) => {
      if (typeof entry === 'string') {
        if (entry.trim()) items.push({ key: `alias-${index}`, name: entry, target: '' })
        return
      }
      if (entry && typeof entry === 'object') {
        const record = entry as Record<string, unknown>
        const name = formatText(record.name ?? record.alias ?? record.key, '')
        if (!name) return
        const target = formatText(record.target ?? record.model ?? record.value ?? record.path, '')
        items.push({ key: `alias-${index}-${name}`, name, target })
      }
    })
    return items
  }
  if (typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>).map(([name, value]) => ({
      key: `alias-${name}`,
      name,
      target: formatText(value, ''),
    }))
  }
  return []
})

const classes = computed<string[]>(() => {
  const raw = model.value?.classes
  if (!Array.isArray(raw)) return []
  return raw.map((item) => String(item))
})

const classCount = computed<number | null>(() => {
  const num = toFiniteNumber(model.value?.num_classes)
  return num === null ? null : Math.round(num)
})

const classRangeLabel = computed<string>(() => {
  if (!classes.value.length) return ''
  const first = classes.value[0] ?? ''
  const last = classes.value[classes.value.length - 1] ?? ''
  return classes.value.length === 1 ? first : `${first} 至 ${last}`
})

const valMetrics = computed<MetricItem[]>(() => buildMetrics(model.value?.val?.metrics, VAL_METRICS))
const valSource = computed<string>(() => formatText(model.value?.val?.source, ''))

const testMetrics = computed<MetricItem[]>(() =>
  buildMetrics(model.value?.test?.metrics, TEST_METRICS),
)

const overallMetrics = computed<MetricItem[]>(() => {
  const overall = model.value?.test?.overall
  if (!hasMetricSource(overall)) return []
  return buildMetrics(overall as Record<string, unknown>, OVERALL_METRICS)
})

const thresholdMetrics = computed<MetricItem[]>(() => {
  const metrics = threshold.value.selected_metrics
  if (!hasMetricSource(metrics)) return []
  return buildMetrics(metrics as Record<string, unknown>, THRESHOLD_METRICS)
})

const hasTestInfo = computed<boolean>(() => {
  const test = model.value?.test
  if (!test || typeof test !== 'object') return false
  return (
    testMetrics.value.length > 0 ||
    overallMetrics.value.length > 0 ||
    Boolean(test.run_id) ||
    Boolean(test.evaluated_at) ||
    Boolean(test.predictions) ||
    typeof test.threshold === 'number' ||
    typeof test.iou_threshold === 'number' ||
    typeof test.nms_iou === 'number'
  )
})

const testNote = computed<string>(() => {
  const note = formatText(model.value?.test?.note, '')
  return note || '测试集仅在最终阶段评估一次，不参与模型选择或阈值调参；Web 修改阈值不会自动重评测试集。'
})

const hasOnnxInfo = computed<boolean>(() => {
  const raw = model.value?.onnx
  if (!raw) return false
  return (
    Boolean(formatText(raw.path, '')) ||
    Boolean(formatText(raw.input, '')) ||
    typeof raw.opset === 'number' ||
    Boolean(formatText(raw.opset, ''))
  )
})

const modelNote = computed<string>(() => formatText(model.value?.note, ''))
const thresholdFallback = computed<boolean>(() => Boolean(threshold.value.fallback))

const healthOk = computed<boolean>(() => health.value?.status === 'ok')
const versionLabel = computed<string>(() => {
  const version = formatText(health.value?.version, '')
  return version ? `ODPlatform v${version}` : '版本信息暂未获取'
})

const accountName = computed<string>(() => auth.user?.display_name || auth.user?.username || '未登录')
const accountUsername = computed<string>(() => auth.user?.username ?? '')
const accountRole = computed<string>(() => (auth.user?.role ? roleLabel(auth.user.role) : '未登录'))
const accountInitial = computed<string>(() => {
  const name = accountName.value.trim()
  return name ? (Array.from(name)[0] ?? '我') : '我'
})

const initialLoading = computed<boolean>(() => loading.value && !model.value && !loadError.value)

/* ------------------------------ 阈值表单 ------------------------------ */

const thresholdInput = ref<string | number>('')
const savingThreshold = ref(false)
const resettingThreshold = ref(false)
const thresholdError = ref('')
const thresholdErrorHint = ref('')
const thresholdBusy = computed<boolean>(() => savingThreshold.value || resettingThreshold.value)

function thresholdText(): string {
  // `<input type="number">` 的 v-model 可能把输入转成 number，统一转回字符串再校验。
  return thresholdInput.value === '' || thresholdInput.value === null || thresholdInput.value === undefined
    ? ''
    : String(thresholdInput.value).trim()
}

function parseThresholdInput(): { value: number | null; error: string } {
  const raw = thresholdText()
  if (!raw) return { value: null, error: '请输入新的识别阈值' }
  const value = Number(raw)
  if (!Number.isFinite(value)) return { value: null, error: '请输入有效的数字，例如 0.2' }
  if (value < 0.0001 || value > 1) {
    return { value: null, error: '识别阈值需在 0.0001 到 1 之间（含边界）' }
  }
  return { value, error: '' }
}

const thresholdInputError = computed<string>(() => {
  const raw = thresholdText()
  if (!raw) return ''
  return parseThresholdInput().error
})

const thresholdInputValid = computed<boolean>(() => parseThresholdInput().error === '')

function onThresholdInput(): void {
  thresholdError.value = ''
  thresholdErrorHint.value = ''
}

function applyModelUpdate(updated: ModelInfo, message: string): void {
  model.value = updated
  thresholdInput.value = ''
  thresholdError.value = ''
  thresholdErrorHint.value = ''
  toast(message, 'success')
}

async function saveThreshold(): Promise<void> {
  if (!admin.value || thresholdBusy.value) return
  const parsed = parseThresholdInput()
  if (parsed.error || parsed.value === null) {
    thresholdError.value = parsed.error || '请输入新的识别阈值'
    thresholdErrorHint.value = ''
    return
  }
  savingThreshold.value = true
  thresholdError.value = ''
  thresholdErrorHint.value = ''
  try {
    const updated = await api.put<ModelInfo>('/system/model/threshold', { threshold: parsed.value })
    const effective = formatThreshold(updated.threshold?.effective ?? parsed.value)
    applyModelUpdate(updated, `识别阈值已保存，当前生效阈值 ${effective}；仅影响之后新完成的识别`)
  } catch (error) {
    thresholdError.value = errorMessage(error)
    thresholdErrorHint.value = errorHint(error)
    toast(thresholdError.value, 'error')
  } finally {
    savingThreshold.value = false
  }
}

async function restoreDefaultThreshold(): Promise<void> {
  if (!admin.value || thresholdBusy.value || !threshold.value.is_overridden) return
  resettingThreshold.value = true
  thresholdError.value = ''
  thresholdErrorHint.value = ''
  try {
    const updated = await api.put<ModelInfo>('/system/model/threshold', { threshold: null })
    const fallbackValue =
      updated.threshold?.selected ?? updated.threshold?.effective ?? threshold.value.selected
    applyModelUpdate(
      updated,
      `已恢复模型卡默认阈值 ${formatThreshold(fallbackValue)}；仅影响之后新完成的识别`,
    )
  } catch (error) {
    thresholdError.value = errorMessage(error)
    thresholdErrorHint.value = errorHint(error)
    toast(thresholdError.value, 'error')
  } finally {
    resettingThreshold.value = false
  }
}

/* ------------------------------ 加载 ------------------------------ */

/* ------------------------------ 操作留痕 ------------------------------ */

interface AuditLog {
  id: number
  actor_username: string
  actor_role: string
  action: string
  target_type: string
  target_id: string
  detail: string
  ip: string
  created_at: string
}

interface AuditPage {
  items: AuditLog[]
  total: number
}

const AUDIT_PAGE_SIZE = 20
const AUDIT_ACTION_LABELS: Record<string, string> = {
  'auth.login': '登录',
  'auth.login_failed': '登录失败',
  'auth.logout': '退出登录',
  'auth.change_password': '修改密码',
  'user.create': '新增账号',
  'user.update': '修改账号',
  'user.reset_password': '重置密码',
  'student.create': '新增学生',
  'student.update': '修改学生',
  'student.delete': '删除学生',
  'textbook.create': '新增教材',
  'textbook.update': '修改教材',
  'textbook.delete': '删除教材',
  'textbook.favorite': '收藏教材',
  'textbook.unfavorite': '取消收藏',
  'recognition.create': '提交识别',
  'recognition.update': '修改识别记录',
  'recognition.rerun': '重新识别',
  'assignment.create': '创建作业',
  'assignment.update': '修改作业',
  'assignment.delete': '删除作业',
  'assignment.export': '导出结果',
  'grading_error.create': '标记错点',
  'grading_error.update': '修改错点',
  'grading_error.delete': '删除错点',
  'system.threshold_update': '调整阈值',
}
const AUDIT_ACTION_OPTIONS = [
  { value: '', label: '全部操作' },
  { value: 'auth.', label: '登录与账号' },
  { value: 'user.', label: '账号管理' },
  { value: 'student.', label: '学生档案' },
  { value: 'textbook.', label: '教材与收藏' },
  { value: 'recognition.', label: '实时识别' },
  { value: 'assignment.', label: '作业与导出' },
  { value: 'grading_error.', label: '错点标记' },
  { value: 'system.', label: '系统设置' },
]

const auditLogs = ref<AuditLog[]>([])
const auditTotal = ref(0)
const auditOffset = ref(0)
const auditLoading = ref(false)
const auditError = ref('')
const auditAction = ref('')
const auditActor = ref('')
let auditSeq = 0

const auditPage = computed(() => Math.floor(auditOffset.value / AUDIT_PAGE_SIZE) + 1)
const auditPageCount = computed(() => Math.max(1, Math.ceil(auditTotal.value / AUDIT_PAGE_SIZE)))

function auditActionLabel(action: string): string {
  return AUDIT_ACTION_LABELS[action] || action
}

async function fetchAuditLogs(nextOffset: number): Promise<void> {
  const seq = ++auditSeq
  auditLoading.value = true
  auditError.value = ''
  try {
    const params = new URLSearchParams()
    params.set('limit', String(AUDIT_PAGE_SIZE))
    params.set('offset', String(Math.max(0, nextOffset)))
    if (auditAction.value) params.set('action', auditAction.value)
    const actor = auditActor.value.trim()
    if (actor) params.set('actor', actor)
    const result = await api.get<AuditPage>(`/system/logs?${params.toString()}`)
    if (seq !== auditSeq) return
    auditLogs.value = result.items
    auditTotal.value = result.total
    auditOffset.value = Math.max(0, nextOffset)
  } catch (error) {
    if (seq !== auditSeq) return
    auditError.value = errorMessage(error)
  } finally {
    if (seq === auditSeq) auditLoading.value = false
  }
}

function applyAuditFilters(): void {
  void fetchAuditLogs(0)
}

function clearAuditFilters(): void {
  auditAction.value = ''
  auditActor.value = ''
  void fetchAuditLogs(0)
}

function refreshAuditLogs(): void {
  void fetchAuditLogs(auditOffset.value)
}

async function loadSettings(): Promise<void> {
  const seq = ++loadSeq
  loading.value = true
  loadError.value = ''
  loadErrorHint.value = ''
  try {
    const [modelResult, healthResult] = await Promise.allSettled([
      api.get<ModelInfo>('/system/model'),
      api.get<HealthInfo>('/health', { auth: false }),
    ])
    if (seq !== loadSeq) return
    if (healthResult.status === 'fulfilled') health.value = healthResult.value
    if (modelResult.status === 'rejected') throw modelResult.reason
    model.value = modelResult.value
  } catch (error) {
    if (seq !== loadSeq) return
    loadError.value = errorMessage(error)
    loadErrorHint.value = errorHint(error)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

onMounted(() => {
  void loadSettings()
  if (admin.value) void fetchAuditLogs(0)
})
</script>

<template>
  <section class="page settings-page">
    <header class="page-head">
      <div class="page-head-main">
        <p class="eyebrow">MODEL &amp; SETTINGS</p>
        <h1 class="page-title">模型与<em>设置</em></h1>
        <p class="page-desc">
          查看本机真实归档的生产模型档案、验证集/测试集评估与阈值策略；管理员可调整之后新识别使用的置信度阈值，也可在此了解局域网访问方式与当前账号信息。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn btn-ghost" type="button" :disabled="loading" @click="loadSettings">
          <span v-if="loading" class="spinner spinner-sm"></span>
          <AppIcon v-else name="refresh" :size="16" />
          {{ loading ? '正在刷新…' : '刷新模型信息' }}
        </button>
      </div>
    </header>

    <!-- 首次加载 -->
    <div v-if="initialLoading" class="card state-card">
      <div class="loading-block">
        <span class="spinner"></span>
        <span>正在读取本机模型档案与设置…</span>
      </div>
    </div>

    <template v-else>
      <div v-if="loadError" class="form-alert form-alert-error error-banner" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ model ? '模型信息刷新失败，以下展示的是上次成功加载的内容' : '模型信息加载失败' }}</strong>
          <p>{{ loadError }}<template v-if="loadErrorHint">：{{ loadErrorHint }}</template></p>
        </div>
        <button class="btn btn-sm btn-ghost banner-btn" type="button" :disabled="loading" @click="loadSettings">
          重试
        </button>
      </div>

      <div v-if="model" class="settings-content" :class="{ 'is-refreshing': loading }">
        <!-- 生产模型档案 -->
        <section class="card card-pad model-card">
          <div class="section-head model-head">
            <div>
              <p class="eyebrow">PRODUCTION MODEL</p>
              <h2 class="section-title">
                生产模型档案
                <span class="badge badge-green badge-dot">真实归档模型</span>
              </h2>
              <p class="section-sub">
                以下信息读取自本机归档模型卡，是真实训练并归档的生产模型，不是演示数据或占位假数据；页面不会在浏览器端训练或修改模型。
              </p>
            </div>
            <span class="badge badge-blue">
              <AppIcon name="shield" :size="13" />
              只读模型卡
            </span>
          </div>

          <div class="model-hero">
            <div class="model-mark" aria-hidden="true">
              <AppIcon name="braille" :size="32" :stroke-width="1.9" />
            </div>
            <div class="model-hero-main">
              <div class="model-hero-title">
                <strong>{{ formatText(model.model) }}</strong>
                <span class="model-hero-sub">盲符目标检测 · 生产归档模型</span>
              </div>
              <div class="model-tags">
                <span class="chip">
                  <AppIcon name="bookOpen" :size="13" />
                  数据集 {{ formatText(model.dataset) }}
                </span>
                <span class="chip">
                  <AppIcon name="sparkles" :size="13" />
                  {{ classCount === null ? '—' : classCount }} 个盲符类别
                </span>
                <span class="chip">
                  <AppIcon name="clock" :size="13" />
                  来源运行 {{ formatText(model.source_run) }}
                </span>
                <span v-if="threshold.is_overridden" class="chip chip-warn">
                  <AppIcon name="alert" :size="13" />
                  运行时阈值覆盖生效中
                </span>
              </div>
            </div>
          </div>

          <dl class="info-grid">
            <div class="info-item">
              <dt>模型名称</dt>
              <dd><span class="mono break">{{ formatText(model.model) }}</span></dd>
            </div>
            <div class="info-item">
              <dt>数据集</dt>
              <dd>{{ formatText(model.dataset) }}</dd>
            </div>
            <div class="info-item">
              <dt>模型目录</dt>
              <dd><span class="mono break">{{ formatText(model.model_dir) }}</span></dd>
            </div>
            <div class="info-item">
              <dt>来源运行</dt>
              <dd><span class="mono break">{{ formatText(model.source_run) }}</span></dd>
            </div>
            <div class="info-item">
              <dt>创建时间</dt>
              <dd>{{ formatDateTime(model.created_at) }}</dd>
            </div>
            <div class="info-item">
              <dt>类别数</dt>
              <dd>
                {{ classCount === null ? '—' : classCount }} 类
                <template v-if="classCount !== null && classes.length && classes.length !== classCount">
                  （已列出 {{ classes.length }} 类）
                </template>
              </dd>
            </div>
            <div class="info-item info-item-wide">
              <dt>模型别名</dt>
              <dd>
                <template v-if="aliases.length">
                  <span v-for="alias in aliases" :key="alias.key" class="chip alias-chip">
                    <span class="mono">{{ alias.name }}</span>
                    <template v-if="alias.target">
                      <span class="alias-arrow" aria-hidden="true">→</span>
                      <span class="mono">{{ alias.target }}</span>
                    </template>
                  </span>
                </template>
                <span v-else class="muted">模型卡未登记别名</span>
              </dd>
            </div>
            <div class="info-item info-item-wide">
              <dt>架构与输入</dt>
              <dd>
                盲符目标检测模型（逐盲符输出检测框与类别）
                <template v-if="formatText(model.onnx?.input, '')">
                  ，推理输入张量 <span class="mono break">{{ formatText(model.onnx?.input) }}</span>
                </template>
                <template v-if="classRangeLabel">
                  ；类别标识范围 <span class="mono">{{ classRangeLabel }}</span>
                </template>
                。训练、导出与归档记录以本机模型卡为准。
              </dd>
            </div>
          </dl>

          <div v-if="classes.length" class="class-block">
            <details class="class-details">
              <summary>
                <span class="details-title">
                  <AppIcon name="textbook" :size="16" />
                  类别列表（{{ classes.length }} 类：{{ classRangeLabel }}）
                </span>
                <span class="details-tip">点击展开 / 收起</span>
              </summary>
              <div class="class-chips">
                <span v-for="item in classes" :key="item" class="class-chip mono">{{ item }}</span>
              </div>
            </details>
          </div>
          <p v-else class="class-empty muted small">模型卡未提供类别列表。</p>
        </section>

        <!-- 阈值设置 -->
        <section class="card card-pad threshold-card">
          <div class="section-head threshold-head">
            <div>
              <h2 class="section-title">识别阈值设置</h2>
              <p class="section-sub">阈值只影响之后新完成的识别，不回溯已有记录；保存后以返回的模型信息实时更新本页。</p>
            </div>
            <span class="badge badge-dot" :class="threshold.is_overridden ? 'badge-gold' : 'badge-green'">
              {{ threshold.is_overridden ? '运行时覆盖生效中' : '使用模型卡默认阈值' }}
            </span>
          </div>

          <div class="threshold-layout">
            <div class="threshold-main">
              <div class="threshold-hero">
                <span class="threshold-hero-label">当前生效阈值</span>
                <strong class="threshold-hero-value">{{ formatThreshold(threshold.effective) }}</strong>
                <p class="threshold-hero-note">
                  <template v-if="threshold.is_overridden">
                    已设置运行时覆盖值 {{ formatThreshold(threshold.override) }}，模型卡记录的选择阈值为
                    {{ formatThreshold(threshold.selected) }}。
                  </template>
                  <template v-else>
                    未设置运行时覆盖，正在使用模型卡记录的选择阈值 {{ formatThreshold(threshold.selected) }}。
                  </template>
                </p>
              </div>

              <dl class="threshold-facts">
                <div class="fact-item">
                  <dt>模型卡已选阈值</dt>
                  <dd>{{ formatThreshold(threshold.selected) }}</dd>
                </div>
                <div class="fact-item">
                  <dt>运行时覆盖值</dt>
                  <dd>{{ threshold.is_overridden ? formatThreshold(threshold.override) : '未设置' }}</dd>
                </div>
                <div class="fact-item">
                  <dt>是否被运行时覆盖</dt>
                  <dd>{{ threshold.is_overridden ? '是' : '否' }}</dd>
                </div>
                <div class="fact-item">
                  <dt>阈值选择准则</dt>
                  <dd>{{ formatText(threshold.criterion) }}</dd>
                </div>
                <div class="fact-item">
                  <dt>匹配 IoU</dt>
                  <dd>{{ formatThreshold(threshold.iou) }}</dd>
                </div>
              </dl>

              <div v-if="thresholdFallback" class="form-alert form-alert-info threshold-fallback">
                <AppIcon name="alert" :size="17" />
                <div>
                  <strong>阈值选择发生过回退</strong>
                  <p>模型卡标记该阈值来自回退策略（验证集 F1 全为 0 时回退），请结合验证集指标留意模型质量。</p>
                </div>
              </div>

              <div class="selected-metrics">
                <h3 class="sub-title">阈值选择指标</h3>
                <p class="sub-note">
                  模型卡在选择阈值时记录的验证集指标（匹配 IoU = {{ formatThreshold(threshold.iou) }}）。
                </p>
                <div v-if="thresholdMetrics.length" class="metric-tiles metric-tiles-compact">
                  <div
                    v-for="item in thresholdMetrics"
                    :key="item.key"
                    class="metric-tile"
                    :class="{ 'is-missing': item.missing }"
                  >
                    <span class="metric-tile-label">{{ item.label }}</span>
                    <strong class="metric-tile-value">{{ item.display }}</strong>
                    <span v-if="item.raw" class="metric-tile-raw">{{ item.raw }}</span>
                  </div>
                </div>
                <p v-else class="empty-inline">
                  <AppIcon name="info" :size="16" />
                  模型卡未提供阈值选择指标明细（threshold.selected_metrics 为空）。
                </p>
              </div>
            </div>

            <aside class="threshold-panel" aria-label="阈值操作与说明">
              <template v-if="admin">
                <h3 class="sub-title">
                  <AppIcon name="settings" :size="16" />
                  管理员设置
                </h3>
                <form class="threshold-form" novalidate @submit.prevent="saveThreshold">
                  <label class="field" for="threshold-input">
                    <span>新的识别阈值 <em>*</em></span>
                    <input
                      id="threshold-input"
                      v-model="thresholdInput"
                      type="number"
                      inputmode="decimal"
                      min="0.0001"
                      max="1"
                      step="any"
                      placeholder="例如 0.2"
                      :disabled="thresholdBusy"
                      autocomplete="off"
                      @input="onThresholdInput"
                    />
                    <small>
                      允许范围 0.0001–1（含边界），由后端校验；数值越大，保留的检测框越少、判定越严格。
                    </small>
                  </label>
                  <p v-if="thresholdInputError" class="field-inline-error" role="alert">
                    <AppIcon name="alert" :size="14" />
                    {{ thresholdInputError }}
                  </p>
                  <div class="threshold-buttons">
                    <button
                      class="btn btn-primary"
                      type="submit"
                      :disabled="thresholdBusy || !thresholdInputValid"
                    >
                      <span v-if="savingThreshold" class="spinner spinner-sm spinner-light"></span>
                      <AppIcon v-else name="save" :size="16" />
                      {{ savingThreshold ? '正在保存…' : '保存阈值' }}
                    </button>
                    <button
                      class="btn btn-ghost"
                      type="button"
                      :disabled="thresholdBusy || !threshold.is_overridden"
                      :title="
                        threshold.is_overridden
                          ? '清除运行时覆盖，恢复模型卡默认阈值'
                          : '当前已使用模型卡默认阈值'
                      "
                      @click="restoreDefaultThreshold"
                    >
                      <span v-if="resettingThreshold" class="spinner spinner-sm"></span>
                      <AppIcon v-else name="refresh" :size="16" />
                      {{ resettingThreshold ? '正在恢复…' : '恢复模型默认' }}
                    </button>
                  </div>
                </form>

                <div v-if="thresholdError" class="form-alert form-alert-error threshold-error" role="alert">
                  <AppIcon name="alert" :size="17" />
                  <div>
                    <strong>阈值更新失败</strong>
                    <p>
                      {{ thresholdError }}<template v-if="thresholdErrorHint">：{{ thresholdErrorHint }}</template>
                    </p>
                  </div>
                </div>

                <div class="notice threshold-notice">
                  <AppIcon name="info" :size="16" />
                  <div>
                    <strong>只影响之后新完成的识别</strong>
                    保存阈值或恢复模型默认后，仅之后新上传、新完成的识别使用新阈值；不会回溯修改已有识别记录、归档模型卡、模型评估指标或已生成的导出文件。
                  </div>
                </div>
              </template>

              <template v-else>
                <h3 class="sub-title">
                  <AppIcon name="lock" :size="16" />
                  仅管理员可修改
                </h3>
                <div class="notice threshold-notice">
                  <AppIcon name="lock" :size="16" />
                  <div>
                    <strong>当前账号为只读权限（{{ accountRole }}）</strong>
                    运行时阈值仅管理员可以调整。你仍可查看当前生效阈值、模型卡默认阈值、选择准则与全部评估指标。
                  </div>
                </div>
                <div class="notice threshold-notice">
                  <AppIcon name="info" :size="16" />
                  <div>
                    <strong>阈值的作用范围</strong>
                    阈值只影响之后新完成的识别，不回溯已有记录；模型评估指标与测试报告保持归档时的结果。
                  </div>
                </div>
              </template>
            </aside>
          </div>
        </section>

        <!-- 验证集评估 -->
        <section class="card card-pad">
          <div class="section-head eval-head">
            <div>
              <h2 class="section-title">
                验证集评估
                <span class="badge badge-green">用于模型选优与阈值选择</span>
              </h2>
              <p class="section-sub">
                模型卡记录的验证集指标（val.metrics）；mAP@0.5、mAP@0.5:0.95、Precision、Recall 按 0–1 原始值换算为百分比并保留两位小数，Fitness 按小数原值展示，缺失值以“—”占位。
              </p>
            </div>
          </div>

          <template v-if="valMetrics.length">
            <div class="metric-tiles">
              <div
                v-for="item in valMetrics"
                :key="item.key"
                class="metric-tile"
                :class="{ 'is-missing': item.missing }"
              >
                <span class="metric-tile-label">{{ item.label }}</span>
                <strong class="metric-tile-value">{{ item.display }}</strong>
                <span v-if="item.raw" class="metric-tile-raw">{{ item.raw }}</span>
              </div>
            </div>
          </template>
          <p v-else class="empty-inline">
            <AppIcon name="info" :size="16" />
            模型卡未提供验证集指标（val.metrics 为空），暂时无法展示验证集评估结果。
          </p>

          <dl class="eval-meta">
            <div>
              <dt>验证集数据来源</dt>
              <dd>
                <span v-if="valSource" class="mono break">{{ valSource }}</span>
                <span v-else class="muted">模型卡未记录验证集数据来源（val.source 为空）</span>
              </dd>
            </div>
            <div>
              <dt>指标口径</dt>
              <dd>
                mAP、Precision、Recall、F1、定位召回率按 0–1 原始值换算为百分比并保留两位小数；Fitness 等小数值最多保留四位小数，计数按整数展示；每个指标卡下方附原始值，模型卡未记录的指标显示“—”。
              </dd>
            </div>
          </dl>
          <p class="eval-footnote">
            验证集指标与数据来源路径均来自归档模型卡；Web 端不重新训练或重算验证集指标。
          </p>
        </section>

        <!-- 独立测试集评估 -->
        <section class="card card-pad">
          <div class="section-head eval-head">
            <div>
              <h2 class="section-title">
                独立测试集评估
                <span class="badge" :class="hasTestInfo ? 'badge-gold' : 'badge-gray'">
                  {{ hasTestInfo ? '仅评估一次 · 不参与调参' : '暂无评估记录' }}
                </span>
              </h2>
              <p class="section-sub">
                测试集仅在最终阶段评估一次，不参与模型选择或阈值调参；修改 Web 运行时阈值不会自动重评测试集。
              </p>
            </div>
          </div>

          <template v-if="hasTestInfo">
            <dl class="eval-facts">
              <div class="fact">
                <dt>评估运行</dt>
                <dd><span class="mono break">{{ formatText(model.test?.run_id) }}</span></dd>
              </div>
              <div class="fact">
                <dt>评估时间</dt>
                <dd>{{ formatDateTime(model.test?.evaluated_at) }}</dd>
              </div>
              <div class="fact">
                <dt>测试阈值</dt>
                <dd>{{ formatThreshold(model.test?.threshold) }}</dd>
              </div>
              <div class="fact">
                <dt>匹配 IoU</dt>
                <dd>{{ formatThreshold(model.test?.iou_threshold) }}</dd>
              </div>
              <div class="fact">
                <dt>NMS IoU</dt>
                <dd>{{ formatThreshold(model.test?.nms_iou) }}</dd>
              </div>
              <div class="fact">
                <dt>预测结果文件</dt>
                <dd><span class="mono break">{{ formatText(model.test?.predictions) }}</span></dd>
              </div>
            </dl>

            <div class="eval-block">
              <h3 class="sub-title">检测指标 <span class="sub-hint">test.metrics</span></h3>
              <div v-if="testMetrics.length" class="metric-tiles">
                <div
                  v-for="item in testMetrics"
                  :key="item.key"
                  class="metric-tile"
                  :class="{ 'is-missing': item.missing }"
                >
                  <span class="metric-tile-label">{{ item.label }}</span>
                  <strong class="metric-tile-value">{{ item.display }}</strong>
                  <span v-if="item.raw" class="metric-tile-raw">{{ item.raw }}</span>
                </div>
              </div>
              <p v-else class="empty-inline">
                <AppIcon name="info" :size="16" />
                模型卡未记录任何测试集检测指标（test.metrics 为空或缺失）。
              </p>
            </div>

            <div class="eval-block">
              <h3 class="sub-title">整体统计 <span class="sub-hint">test.overall</span></h3>
              <div v-if="overallMetrics.length" class="metric-tiles metric-tiles-dense">
                <div
                  v-for="item in overallMetrics"
                  :key="item.key"
                  class="metric-tile"
                  :class="{ 'is-missing': item.missing }"
                >
                  <span class="metric-tile-label">{{ item.label }}</span>
                  <strong class="metric-tile-value">{{ item.display }}</strong>
                  <span v-if="item.raw" class="metric-tile-raw">{{ item.raw }}</span>
                </div>
              </div>
              <p v-else class="empty-inline">
                <AppIcon name="info" :size="16" />
                模型卡未记录任何测试集整体统计（test.overall 为空或缺失）。
              </p>
            </div>

            <div class="notice notice-warn test-note">
              <AppIcon name="alert" :size="16" />
              <div>
                <strong>测试集使用说明</strong>
                {{ testNote }}
              </div>
            </div>
          </template>

          <div v-else class="empty-panel">
            <AppIcon name="info" :size="22" />
            <div>
              <strong>模型卡尚未记录独立测试集评估结果</strong>
              <p>
                没有可展示的 test.metrics / test.overall 数据；Web 端不会自动触发重评，测试集仅在最终阶段评估一次且不参与调参。
              </p>
            </div>
          </div>

          <p class="eval-footnote">
            百分比指标按 0–1 原始值换算为百分比并保留两位小数；图像数、GT 框数、预测框数与 TP/FP/FN 为计数原值；模型卡未记录的指标以“—”占位；测试集仅作最终泛化评估，不参与调参。
          </p>
        </section>

        <!-- ONNX 与模型局限 -->
        <div class="grid-2 info-columns">
          <section class="card card-pad">
            <div class="section-head eval-head">
              <div>
                <h2 class="section-title">ONNX 导出信息</h2>
                <p class="section-sub">归档模型目录中记录的 ONNX 推理文件与输入规格（model.onnx）。</p>
              </div>
              <span class="badge" :class="hasOnnxInfo ? 'badge-green' : 'badge-gray'">
                {{ hasOnnxInfo ? '已记录 ONNX' : '未记录' }}
              </span>
            </div>
            <dl class="onnx-list">
              <div>
                <dt>ONNX 文件路径</dt>
                <dd><span class="mono break">{{ formatText(model.onnx?.path) }}</span></dd>
              </div>
              <div>
                <dt>输入张量 / 尺寸</dt>
                <dd><span class="mono break">{{ formatText(model.onnx?.input) }}</span></dd>
              </div>
              <div>
                <dt>算子集版本（opset）</dt>
                <dd>{{ formatText(model.onnx?.opset) }}</dd>
              </div>
            </dl>
            <p v-if="!hasOnnxInfo" class="eval-footnote">
              模型卡未记录 ONNX 导出路径、输入规格或 opset，当前可能仅归档了训练权重。
            </p>
            <p v-else class="eval-footnote">
              路径为归档模型目录内的相对路径；本页只展示模型卡记录的信息，不在此执行导出或重新转换。
            </p>
          </section>

          <section class="card card-pad">
            <div class="section-head eval-head">
              <div>
                <h2 class="section-title">模型说明与使用局限</h2>
                <p class="section-sub">只陈述归档模型卡与当前系统的真实能力边界，不夸张宣传。</p>
              </div>
              <span class="badge badge-gold">
                <AppIcon name="alert" :size="13" />
                使用前请阅读
              </span>
            </div>
            <ul class="limit-list">
              <li>
                <span class="limit-icon"><AppIcon name="alert" :size="16" /></span>
                <div>
                  <strong>端到端自动转写文本必须人工校对</strong>
                  <p>
                    端到端自动转写文本仍受上游盲符检测的误检与漏检影响，系统不宣称中文转写准确率；转写内容只能作为辅助初稿，必须结合原图人工校对后再用于教学批改。
                  </p>
                </div>
              </li>
              <li>
                <span class="limit-icon"><AppIcon name="scan" :size="16" /></span>
                <div>
                  <strong>上游误检会传递到后续结果</strong>
                  <p>
                    盲符检测环节的漏检、误识与多余框会直接影响转写与批改文本；批改与统计时应区分系统识别问题与学生书写错点，避免把模型错误算到学生头上。
                  </p>
                </div>
              </li>
              <li>
                <span class="limit-icon"><AppIcon name="chart" :size="16" /></span>
                <div>
                  <strong>指标来自归档模型卡</strong>
                  <p>
                    页面展示的验证集、测试集与阈值指标均为归档模型卡记录值；Web 端不训练、不调参、不自动重评，修改运行时阈值也不会改写模型卡或测试集报告。
                  </p>
                </div>
              </li>
              <li>
                <span class="limit-icon"><AppIcon name="image" :size="16" /></span>
                <div>
                  <strong>识别效果受拍摄与书写条件影响</strong>
                  <p>
                    纸张清晰度、光照、倾斜、遮挡与书写规范程度都会影响检测和转写效果；建议保留原图供人工核对，并在批改时留意上游识别的置信度与错点归类。
                  </p>
                </div>
              </li>
            </ul>
            <div class="notice model-note">
              <AppIcon name="info" :size="16" />
              <div>
                <strong>模型卡说明</strong>
                {{ modelNote || '指标来自归档模型卡；Web 端不做训练或自动重评。' }}
              </div>
            </div>
          </section>
        </div>

        <!-- 本机使用信息 -->
        <section class="card card-pad usage-card">
          <div class="section-head eval-head">
            <div>
              <h2 class="section-title">本机使用信息</h2>
              <p class="section-sub">局域网访问方式、当前登录账号与数据保存位置。</p>
            </div>
            <span class="badge badge-dot" :class="healthOk ? 'badge-green' : 'badge-gray'">
              {{ healthOk ? '服务运行正常' : health ? '服务状态未知' : '未获取到服务信息' }}
            </span>
          </div>

          <div class="usage-grid">
            <div class="usage-block">
              <h3 class="usage-title">
                <AppIcon name="info" :size="17" />
                手机与电脑同一局域网访问
              </h3>
              <p class="usage-text">
                让运行本服务的电脑与手机连接同一 WiFi / 局域网，在项目根目录用以下命令启动局域网监听（Windows 下先激活虚拟环境或使用 <code class="inline-code">uv run</code>）：
              </p>
              <code class="cmd-block">uv run odp web serve --host 0.0.0.0 --port 8000</code>
              <p class="usage-text">
                然后在手机或电脑浏览器打开 <code class="inline-code">http://&lt;电脑局域网 IP&gt;:8000</code>。
                不加 <code class="inline-code">--host 0.0.0.0</code> 时默认只监听 127.0.0.1，仅本机可访问。
              </p>
              <p class="usage-note">
                页面与接口不依赖公网服务；若手机打不开，请检查电脑防火墙是否放行 8000 端口、手机与电脑是否处于同一网段。
              </p>
            </div>

            <div class="usage-block">
              <h3 class="usage-title">
                <AppIcon name="shield" :size="17" />
                当前账号与本机数据
              </h3>
              <div class="account-row">
                <span class="account-avatar" aria-hidden="true">{{ accountInitial }}</span>
                <div class="account-main">
                  <strong>{{ accountName }}</strong>
                  <span class="account-sub">
                    {{ accountUsername ? `@${accountUsername} · ` : '' }}{{ accountRole }}
                  </span>
                </div>
                <span class="badge" :class="admin ? 'badge-gold' : 'badge-gray'">{{ accountRole }}</span>
              </div>
              <dl class="usage-list">
                <div>
                  <dt>账号角色</dt>
                  <dd>
                    {{ accountRole }} · {{ admin ? '管理员，可调整运行时阈值' : '只读查看模型与阈值，不能修改' }}
                  </dd>
                </div>
                <div>
                  <dt>系统版本</dt>
                  <dd><span class="mono">{{ versionLabel }}</span></dd>
                </div>
                <div>
                  <dt>数据保存</dt>
                  <dd>
                    账号、学生、作业、批改与导出记录保存在本机数据库；图片、模型与导出文件保存在本机工作区，不上传到公网服务。
                  </dd>
                </div>
              </dl>
              <p class="usage-note">
                修改密码可在侧边栏账号区的“修改密码”入口完成；退出登录后需要重新验证身份。
              </p>
            </div>
          </div>
        </section>

        <!-- 操作留痕（仅管理员可见） -->
        <section v-if="admin" class="card card-pad audit-card">
          <div class="section-head eval-head">
            <div>
              <h2 class="section-title">操作留痕</h2>
              <p class="section-sub">
                登录、建档、识别、批改与导出等关键操作会写入本机审计日志；不记录密码、图片内容或教材正文。
              </p>
            </div>
            <span class="badge badge-dot badge-green">共 {{ auditTotal }} 条</span>
          </div>

          <form class="audit-toolbar" @submit.prevent="applyAuditFilters">
            <select v-model="auditAction" class="select-sm" aria-label="按操作类型筛选" @change="applyAuditFilters">
              <option v-for="option in AUDIT_ACTION_OPTIONS" :key="option.value" :value="option.value">
                {{ option.label }}
              </option>
            </select>
            <input
              v-model="auditActor"
              class="audit-input"
              type="search"
              maxlength="50"
              placeholder="按操作者用户名筛选"
              aria-label="按操作者筛选"
            />
            <button class="btn btn-sm btn-primary" type="submit" :disabled="auditLoading">查询</button>
            <button
              v-if="auditAction || auditActor.trim()"
              class="btn btn-sm btn-ghost"
              type="button"
              :disabled="auditLoading"
              @click="clearAuditFilters"
            >
              重置
            </button>
            <button class="btn btn-sm btn-ghost audit-refresh" type="button" :disabled="auditLoading" @click="refreshAuditLogs">
              <AppIcon name="refresh" :size="14" />
              刷新
            </button>
          </form>

          <div v-if="auditError" class="form-alert form-alert-error" role="alert">
            <AppIcon name="alert" :size="16" />
            <span>操作日志加载失败：{{ auditError }}</span>
          </div>

          <div class="audit-table-wrap">
            <table v-if="auditLogs.length" class="audit-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>操作者</th>
                  <th>操作</th>
                  <th>对象</th>
                  <th>说明</th>
                  <th>来源 IP</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="log in auditLogs" :key="log.id">
                  <td class="audit-time">{{ formatDateTime(log.created_at) }}</td>
                  <td>{{ log.actor_username || '—' }}</td>
                  <td>
                    <span class="audit-action">{{ auditActionLabel(log.action) }}</span>
                  </td>
                  <td class="audit-target">
                    {{ log.target_type ? `${log.target_type}${log.target_id ? ` #${log.target_id}` : ''}` : '—' }}
                  </td>
                  <td class="audit-detail">{{ log.detail || '—' }}</td>
                  <td class="audit-ip">{{ log.ip || '—' }}</td>
                </tr>
              </tbody>
            </table>
            <p v-else-if="auditLoading" class="audit-empty">正在加载操作日志…</p>
            <p v-else class="audit-empty">暂无符合条件的操作记录。</p>
          </div>

          <div v-if="auditTotal > AUDIT_PAGE_SIZE" class="audit-pager">
            <button
              class="btn btn-sm btn-ghost"
              type="button"
              :disabled="auditLoading || auditOffset === 0"
              @click="fetchAuditLogs(auditOffset - AUDIT_PAGE_SIZE)"
            >
              上一页
            </button>
            <span>第 {{ auditPage }} / {{ auditPageCount }} 页</span>
            <button
              class="btn btn-sm btn-ghost"
              type="button"
              :disabled="auditLoading || auditOffset + AUDIT_PAGE_SIZE >= auditTotal"
              @click="fetchAuditLogs(auditOffset + AUDIT_PAGE_SIZE)"
            >
              下一页
            </button>
          </div>
        </section>
      </div>

      <section v-else-if="loadError" class="card state-card">
        <EmptyState
          icon="alert"
          title="暂时无法读取模型与设置"
          :description="`${loadError}${loadErrorHint ? `：${loadErrorHint}` : ''}`"
        >
          <button class="btn btn-primary btn-sm" type="button" :disabled="loading" @click="loadSettings">
            <AppIcon name="refresh" :size="15" />
            重新加载
          </button>
        </EmptyState>
      </section>
    </template>
  </section>
</template>

<style scoped>
.settings-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.settings-page > .page-head {
  margin-bottom: 4px;
}

.settings-content {
  display: flex;
  flex-direction: column;
  gap: 18px;
  transition: opacity 0.2s ease;
}

.settings-content.is-refreshing {
  opacity: 0.62;
}

.state-card {
  overflow: hidden;
  padding: 8px 0;
}

.error-banner {
  display: flex;
  align-items: center;
  gap: 10px;
}

.error-banner > div {
  flex: 1;
  min-width: 0;
  word-break: break-word;
}

.banner-btn {
  flex-shrink: 0;
}

/* 通用小节 */
.model-head,
.threshold-head,
.eval-head {
  align-items: flex-start;
  flex-wrap: wrap;
}

.model-head .section-title,
.threshold-head .section-title,
.eval-head .section-title {
  flex-wrap: wrap;
  margin-bottom: 5px;
}

.section-head > div {
  min-width: 0;
}

.section-title .badge {
  font-family: var(--font-sans);
  font-weight: 600;
  letter-spacing: 0.02em;
}

.sub-title {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--ink);
}

.sub-title .app-icon {
  color: var(--gold-deep);
  flex-shrink: 0;
}

.sub-hint {
  font-family: 'Cascadia Code', 'JetBrains Mono', Consolas, monospace;
  font-size: 11px;
  font-weight: 500;
  color: var(--faint);
}

.sub-note {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--muted);
}

.break {
  word-break: break-all;
  overflow-wrap: anywhere;
}

/* 生产模型档案 */
.model-hero {
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 18px 20px;
  border-radius: 20px;
  background:
    radial-gradient(circle at 92% 10%, rgba(177, 122, 44, 0.16), transparent 42%),
    linear-gradient(135deg, #f6efe1 0%, #fbf5ea 55%, #f3ead9 100%);
  border: 1px solid rgba(177, 122, 44, 0.18);
}

.model-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  flex-shrink: 0;
  border-radius: 20px;
  color: #f1cf96;
  background:
    radial-gradient(circle at 24% 18%, rgba(214, 173, 103, 0.28), transparent 46%),
    linear-gradient(150deg, #1f5544, #12362b);
  box-shadow: 0 14px 28px -16px rgba(18, 54, 43, 0.7), inset 0 1px 0 rgba(255, 255, 255, 0.16);
  transform: rotate(-3deg);
}

.model-hero-main {
  min-width: 0;
  flex: 1;
}

.model-hero-title {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px 12px;
}

.model-hero-title strong {
  font-family: var(--font-serif);
  font-size: 23px;
  font-weight: 700;
  letter-spacing: 0.01em;
  line-height: 1.25;
  color: var(--ink);
  word-break: break-word;
}

.model-hero-sub {
  color: var(--muted);
  font-size: 12px;
  letter-spacing: 0.04em;
}

.model-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 10px;
}

.model-tags .chip {
  background: rgba(255, 253, 248, 0.78);
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin: 16px 0 0;
}

.info-item {
  min-width: 0;
  padding: 11px 14px;
  border-radius: 14px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.info-item-wide {
  grid-column: span 3;
}

.info-item dt {
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
}

.info-item dd {
  margin: 4px 0 0;
  color: var(--ink);
  font-size: 13.5px;
  line-height: 1.65;
  word-break: break-word;
}

.alias-chip {
  margin: 0 6px 6px 0;
  background: var(--surface);
  border-color: var(--line-strong);
  color: var(--ink-2);
}

.alias-arrow {
  color: var(--gold-deep);
  font-size: 11px;
}

.class-block {
  margin-top: 14px;
}

.class-details {
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--surface-soft);
  overflow: hidden;
}

.class-details summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 13px 16px;
  cursor: pointer;
  list-style: none;
  user-select: none;
}

.class-details summary::-webkit-details-marker {
  display: none;
}

.details-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--ink-2);
  font-size: 13.5px;
  font-weight: 600;
}

.details-title .app-icon {
  color: var(--gold-deep);
  flex-shrink: 0;
}

.details-tip {
  color: var(--muted);
  font-size: 11.5px;
  white-space: nowrap;
}

.class-details[open] .details-tip {
  color: var(--green);
}

.class-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  padding: 2px 16px 16px;
  border-top: 1px dashed var(--line);
  padding-top: 12px;
  margin: 0 0;
}

.class-chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 46px;
  padding: 4px 10px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: #fffefa;
  color: var(--green-deep);
  font-size: 12px;
  font-weight: 600;
}

.class-empty {
  margin-top: 12px;
}

/* 阈值设置 */
.threshold-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}

.threshold-main {
  min-width: 0;
}

.threshold-hero {
  position: relative;
  overflow: hidden;
  padding: 18px 20px;
  border-radius: 20px;
  color: #f5efe2;
  background:
    radial-gradient(circle at 94% 8%, rgba(214, 173, 103, 0.26), transparent 42%),
    linear-gradient(150deg, #1c5140 0%, #143c30 55%, #103329 100%);
  box-shadow: 0 18px 36px -26px rgba(12, 40, 32, 0.9), inset 0 1px 0 rgba(255, 255, 255, 0.12);
}

.threshold-hero::after {
  content: '';
  position: absolute;
  right: -28px;
  bottom: -36px;
  width: 124px;
  height: 124px;
  border-radius: 50%;
  border: 1px solid rgba(241, 207, 150, 0.24);
  pointer-events: none;
}

.threshold-hero-label {
  display: block;
  color: rgba(245, 239, 226, 0.7);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.12em;
}

.threshold-hero-value {
  display: block;
  margin: 3px 0 6px;
  font-family: var(--font-serif);
  font-size: 42px;
  font-weight: 700;
  line-height: 1.12;
  color: #f4d7a2;
  letter-spacing: 0.01em;
}

.threshold-hero-note {
  position: relative;
  z-index: 1;
  max-width: 98%;
  color: rgba(245, 239, 226, 0.82);
  font-size: 12.5px;
  line-height: 1.75;
}

.threshold-facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 20px;
  margin: 16px 0 0;
  padding: 14px 16px;
  border-radius: 16px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.fact-item {
  min-width: 0;
}

.fact-item dt {
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.fact-item dd {
  margin: 3px 0 0;
  color: var(--ink);
  font-size: 13.5px;
  line-height: 1.6;
  word-break: break-word;
}

.threshold-fallback {
  margin-top: 12px;
}

.selected-metrics {
  margin-top: 18px;
}

.selected-metrics .sub-note {
  margin-bottom: 10px;
}

.threshold-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  padding: 18px;
  border-radius: 20px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.threshold-form {
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.threshold-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
}

.threshold-buttons .btn {
  flex: 1 1 140px;
}

.field-inline-error {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: -3px 0 0;
  color: var(--danger);
  font-size: 12.5px;
  line-height: 1.55;
}

.field-inline-error .app-icon {
  flex-shrink: 0;
}

.threshold-error {
  margin: 0;
}

.threshold-notice {
  padding: 12px 13px;
  font-size: 12.5px;
  line-height: 1.72;
}

.threshold-notice strong {
  margin-bottom: 2px;
}

/* 指标卡与评估 */
.metric-tiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(148px, 1fr));
  gap: 10px;
}

.metric-tiles-compact {
  grid-template-columns: repeat(auto-fit, minmax(122px, 1fr));
}

.metric-tiles-dense {
  grid-template-columns: repeat(auto-fit, minmax(128px, 1fr));
}

.metric-tile {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.metric-tiles-compact .metric-tile {
  padding: 10px 12px;
  background: var(--surface);
}

.metric-tile-label {
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.45;
  word-break: break-word;
}

.metric-tile-value {
  font-family: var(--font-serif);
  font-size: 22px;
  font-weight: 700;
  line-height: 1.22;
  color: var(--ink);
  word-break: break-word;
}

.metric-tiles-compact .metric-tile-value {
  font-size: 19px;
}

.metric-tile.is-missing .metric-tile-value {
  color: var(--faint);
}

.metric-tile-raw {
  color: var(--faint);
  font-size: 10.5px;
  line-height: 1.4;
}

.empty-inline {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px dashed var(--line-strong);
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 13px;
  line-height: 1.65;
}

.empty-inline .app-icon {
  flex-shrink: 0;
  color: var(--gold-deep);
}

.eval-meta {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 22px;
  margin: 16px 0 0;
  padding-top: 14px;
  border-top: 1px dashed var(--line-strong);
}

.eval-meta dt,
.eval-facts dt,
.onnx-list dt,
.usage-list dt {
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.eval-meta dd {
  margin: 3px 0 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.7;
  word-break: break-word;
}

.eval-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px 18px;
  margin: 0 0 16px;
  padding: 14px 16px;
  border-radius: 16px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.fact {
  min-width: 0;
}

.fact dd {
  margin: 3px 0 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.6;
  word-break: break-word;
}

.eval-block {
  margin-top: 16px;
}

.eval-block .sub-title {
  margin-bottom: 9px;
}

.test-note {
  margin-top: 16px;
}

.eval-footnote {
  margin: 14px 0 0;
  color: var(--faint);
  font-size: 11.5px;
  line-height: 1.7;
}

.empty-panel {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 16px 18px;
  border-radius: 16px;
  border: 1px dashed var(--line-strong);
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}

.empty-panel .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--gold-deep);
}

.empty-panel strong {
  display: block;
  color: var(--ink-2);
  font-size: 13.5px;
}

.empty-panel p {
  margin: 2px 0 0;
  font-size: 12.5px;
}

/* ONNX、局限、本机使用 */
.info-columns {
  align-items: stretch;
}

.info-columns > .card {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.onnx-list {
  margin: 0;
  padding: 2px 14px;
  border-radius: 16px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.onnx-list > div {
  padding: 11px 0;
  border-bottom: 1px dashed var(--line);
}

.onnx-list > div:last-child {
  border-bottom: none;
}

.onnx-list dd {
  margin: 3px 0 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.65;
  word-break: break-word;
}

.limit-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: 0;
}

.limit-list li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.limit-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  border-radius: 10px;
  background: var(--gold-soft);
  color: var(--gold-deep);
  border: 1px solid rgba(177, 122, 44, 0.14);
}

.limit-list strong {
  display: block;
  color: var(--ink);
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.55;
}

.limit-list p {
  margin: 3px 0 0;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.72;
}

.model-note {
  margin-top: auto;
  padding-top: 12px;
  padding-bottom: 12px;
  font-size: 12.5px;
  line-height: 1.72;
}

.info-columns .model-note {
  margin-top: 14px;
}

.info-columns .eval-footnote {
  margin-top: auto;
  padding-top: 12px;
}

.usage-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.usage-block {
  min-width: 0;
  padding: 16px 18px;
  border-radius: 18px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.usage-title {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 9px;
  color: var(--ink);
  font-size: 13.5px;
  font-weight: 700;
}

.usage-title .app-icon {
  color: var(--gold-deep);
  flex-shrink: 0;
}

.usage-text {
  margin: 0 0 8px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.75;
}

.cmd-block {
  display: block;
  margin: 0 0 10px;
  padding: 11px 14px;
  border-radius: 12px;
  background: linear-gradient(150deg, #1b4a3b, #12362b);
  color: #f6e8cb;
  font-family: 'Cascadia Code', 'JetBrains Mono', Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.7;
  white-space: nowrap;
  overflow-x: auto;
  user-select: all;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.inline-code {
  padding: 1px 5px;
  border-radius: 6px;
  background: rgba(23, 38, 31, 0.07);
  color: var(--ink-2);
  font-family: 'Cascadia Code', 'JetBrains Mono', Consolas, monospace;
  font-size: 11.5px;
  word-break: break-all;
}

.usage-note {
  margin: 8px 0 0;
  color: var(--faint);
  font-size: 11.5px;
  line-height: 1.7;
}

.account-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  margin-bottom: 10px;
  border-radius: 14px;
  background: var(--surface);
  border: 1px solid var(--line);
}

.account-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  border-radius: 12px;
  background: linear-gradient(145deg, #e9c88f, #c3924b);
  color: #2c1e0d;
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.55);
}

.account-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  line-height: 1.4;
}

.account-main strong {
  color: var(--ink);
  font-size: 13.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.account-sub {
  color: var(--muted);
  font-size: 11.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.usage-list {
  margin: 0;
}

.usage-list > div {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--line);
}

.usage-list > div:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

.usage-list dt {
  width: 68px;
  flex-shrink: 0;
  padding-top: 1px;
}

.usage-list dd {
  flex: 1;
  min-width: 0;
  margin: 0;
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.65;
  word-break: break-word;
}

/* 响应式 */
@media (max-width: 1024px) {
  .info-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .info-item-wide {
    grid-column: span 2;
  }

  .threshold-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .eval-facts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .usage-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .model-hero {
    align-items: flex-start;
    gap: 12px;
    padding: 15px 15px;
  }

  .model-mark {
    width: 50px;
    height: 50px;
    border-radius: 16px;
  }

  .model-hero-title strong {
    font-size: 19px;
  }

  .info-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .info-item-wide {
    grid-column: auto;
  }

  .threshold-hero {
    padding: 15px 16px;
  }

  .threshold-hero-value {
    font-size: 34px;
  }

  .threshold-facts,
  .eval-facts,
  .eval-meta {
    grid-template-columns: minmax(0, 1fr);
  }

  .threshold-buttons .btn {
    flex: 1 1 100%;
  }

  .class-details summary {
    align-items: flex-start;
    flex-direction: column;
    gap: 4px;
  }

  .metric-tiles,
  .metric-tiles-compact,
  .metric-tiles-dense {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .metric-tile-value {
    font-size: 19px;
  }

  .metric-tiles-compact .metric-tile-value {
    font-size: 17px;
  }

  .usage-block {
    padding: 14px 14px;
  }

  .info-columns {
    grid-template-columns: minmax(0, 1fr);
  }

  .error-banner {
    align-items: flex-start;
    flex-wrap: wrap;
  }
}

@media (max-width: 380px) {
  .metric-tiles,
  .metric-tiles-compact,
  .metric-tiles-dense {
    grid-template-columns: minmax(0, 1fr);
  }
}

.audit-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 14px 0 12px;
}

.audit-input {
  flex: 1 1 200px;
  min-width: 160px;
  max-width: 300px;
  height: 42px;
  padding: 0 14px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: var(--surface);
  font-family: inherit;
  font-size: 13px;
  color: var(--ink-2);
}

.audit-input:focus {
  outline: none;
  border-color: var(--green);
  box-shadow: 0 0 0 3px rgba(27, 77, 61, 0.1);
}

.audit-refresh {
  margin-left: auto;
}

.audit-table-wrap {
  overflow-x: auto;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
}

.audit-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.audit-table th {
  padding: 10px 12px;
  text-align: left;
  font-weight: 600;
  color: var(--muted);
  font-size: 12px;
  white-space: nowrap;
  border-bottom: 1px solid var(--line);
  background: rgba(27, 77, 61, 0.04);
}

.audit-table td {
  padding: 10px 12px;
  vertical-align: top;
  border-bottom: 1px solid var(--line);
  color: var(--ink-2);
}

.audit-table tr:last-child td {
  border-bottom: none;
}

.audit-time,
.audit-ip,
.audit-target {
  white-space: nowrap;
  color: var(--muted);
  font-size: 12px;
}

.audit-action {
  display: inline-block;
  padding: 2px 9px;
  border-radius: 999px;
  background: rgba(27, 77, 61, 0.08);
  color: var(--green);
  font-size: 12px;
  white-space: nowrap;
}

.audit-detail {
  min-width: 180px;
  max-width: 340px;
  word-break: break-word;
}

.audit-empty {
  margin: 0;
  padding: 26px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

.audit-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
  margin-top: 12px;
  color: var(--muted);
  font-size: 12px;
}
</style>
