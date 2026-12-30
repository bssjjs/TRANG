<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import { navigate } from '../router'
import { toast } from '../ui'
import { formatDateTime, formatThreshold } from '../util'
import {
  MEDIA_KINDS,
  MEDIA_LABELS,
  recognitionStatusLabel,
  recognitionStatusTone,
  reviewStatusLabel,
  reviewStatusTone,
  type MediaKind,
} from '../labels'
import type {
  RecognitionBox,
  RecognitionDetail,
  RecognitionLine,
  SuspiciousToken,
  Textbook,
} from '../types'
import AppIcon from '../components/AppIcon.vue'
import AuthImage from '../components/AuthImage.vue'
import EmptyState from '../components/EmptyState.vue'

const props = defineProps<{ id?: string }>()

const record = ref<RecognitionDetail | null>(null)
const loading = ref(true)
const loadError = ref('')
const textbooks = ref<Textbook[]>([])
const stageRef = ref<HTMLElement | null>(null)

const edits = reactive<Record<number, string>>({})
const noteDraft = ref('')
const expanded = reactive<Record<number, boolean>>({})
const activeMedia = ref<MediaKind>('original')
const zoom = ref(1)
const onlySuspicious = ref(false)
const lineQuery = ref('')

type TokenAnchor = { line: number; index: number }

interface OverlayLineBox {
  line: number
  box: RecognitionBox
  suspiciousCount: number
}

interface OverlayDetectionBox {
  key: string
  line: number
  cell: number
  label: string
  confidence: number | null
  box: RecognitionBox
}

interface OverlayTokenBox {
  key: string
  line: number
  tokenIndex: number
  text: string
  label: string
  cell: number | null
  confidence: number | null
  box: RecognitionBox
}

interface OverlayGeometry {
  left: number
  top: number
  width: number
  height: number
  coordWidth: number
  coordHeight: number
}

const saving = ref(false)
const savingMode = ref<'' | 'save' | 'review'>('')
const saveError = ref('')

const rerunOpen = ref(false)
const rerunBusy = ref(false)
const rerunError = ref('')
const rerun = reactive({
  threshold: '' as string | number,
  use_textbook: true,
  textbook_id: '' as number | '',
})

let pollTimer: number | undefined
let overlayResizeObserver: ResizeObserver | null = null
let overlayFrame = 0

const selectedToken = ref<TokenAnchor | null>(null)
const hoveredToken = ref<TokenAnchor | null>(null)
const activeLine = ref<number | null>(null)
const imageNatural = ref<{ naturalWidth: number; naturalHeight: number } | null>(null)
const overlayGeometry = ref<OverlayGeometry | null>(null)

const recordId = computed(() => {
  const parsed = Number(props.id)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null
})

const availableMedia = computed<MediaKind[]>(() => {
  const images = record.value?.images
  if (!images) return []
  return MEDIA_KINDS.filter((kind) => Boolean(images[kind]))
})

const activeMediaUrl = computed(() => {
  if (!record.value) return null
  return record.value.images[activeMedia.value] || null
})

const isReviewed = computed(() => record.value?.review_status === 'reviewed')

function currentText(line: RecognitionLine): string {
  const value = edits[line.line]
  return value === undefined ? line.text : value
}

const dirtyLines = computed(() => {
  if (!record.value) return []
  return record.value.lines.filter((line) => currentText(line) !== line.text)
})

const hasLineEdits = computed(() => dirtyLines.value.length > 0)
const hasNoteEdit = computed(() => Boolean(record.value) && noteDraft.value.trim() !== (record.value?.note || '').trim())
const dirty = computed(() => hasLineEdits.value || hasNoteEdit.value)
const dirtyLabel = computed(() => {
  if (hasLineEdits.value && hasNoteEdit.value) return `有 ${dirtyLines.value.length} 行文本和备注尚未保存`
  if (hasLineEdits.value) return `有 ${dirtyLines.value.length} 行文本尚未保存`
  return '有备注尚未保存'
})

const filteredLines = computed(() => {
  const lines = record.value?.lines || []
  const query = lineQuery.value.trim().toLowerCase()
  return lines.filter((line) => {
    if (onlySuspicious.value && !line.suspicious) return false
    if (!query) return true
    const haystack = [
      line.line.toString(),
      line.original,
      currentText(line),
      ...line.suspicious_tokens.flatMap((token) => [token.text, token.pinyin || '', ...token.labels, ...token.reasons]),
    ]
      .join(' ')
      .toLowerCase()
    return haystack.includes(query)
  })
})

const supportsOverlayMedia = computed(
  () => activeMedia.value === 'original' || activeMedia.value === 'annotated',
)

function tokenHasBox(token: SuspiciousToken): boolean {
  return Boolean(token.box) || (token.cell_boxes?.length ?? 0) > 0
}

const hasBoxData = computed(() => {
  const lines = record.value?.lines || []
  return lines.some(
    (line) =>
      Boolean(line.line_box) ||
      (line.boxes?.length ?? 0) > 0 ||
      line.suspicious_tokens.some((token) => tokenHasBox(token)),
  )
})

const overlayLineBoxes = computed<OverlayLineBox[]>(() => {
  if (!supportsOverlayMedia.value || !hasBoxData.value) return []
  return filteredLines.value.flatMap((line) =>
    line.line_box
      ? [{ line: line.line, box: line.line_box, suspiciousCount: line.suspicious_tokens.length }]
      : [],
  )
})

const overlayDetectionBoxes = computed<OverlayDetectionBox[]>(() => {
  if (!supportsOverlayMedia.value || !hasBoxData.value) return []
  const boxes: OverlayDetectionBox[] = []
  for (const line of filteredLines.value) {
    for (const cell of line.boxes ?? []) {
      boxes.push({
        key: `detect-${line.line}-${cell.cell}`,
        line: line.line,
        cell: cell.cell,
        label: cell.label,
        confidence: cell.confidence,
        box: cell.box,
      })
    }
  }
  return boxes
})

const overlayTokenBoxes = computed<OverlayTokenBox[]>(() => {
  if (!supportsOverlayMedia.value || !hasBoxData.value) return []
  const boxes: OverlayTokenBox[] = []
  for (const line of filteredLines.value) {
    line.suspicious_tokens.forEach((token, tokenIndex) => {
      const cellBoxes = token.cell_boxes ?? []
      if (cellBoxes.length > 0) {
        for (const cell of cellBoxes) {
          boxes.push({
            key: `${line.line}-${tokenIndex}-${cell.cell}`,
            line: line.line,
            tokenIndex,
            text: token.text,
            label: cell.label,
            cell: cell.cell,
            confidence: cell.confidence,
            box: cell.box,
          })
        }
      } else if (token.box) {
        boxes.push({
          key: `${line.line}-${tokenIndex}-box`,
          line: line.line,
          tokenIndex,
          text: token.text,
          label: '',
          cell: null,
          confidence: null,
          box: token.box,
        })
      }
    })
  }
  return boxes
})

const emphasizedToken = computed<TokenAnchor | null>(
  () => hoveredToken.value ?? selectedToken.value,
)

const selectedTokenMissingBox = computed(() => {
  const anchor = selectedToken.value
  if (!anchor || !record.value) return false
  const line = record.value.lines.find((item) => item.line === anchor.line)
  const token = line?.suspicious_tokens[anchor.index]
  return Boolean(token) && !tokenHasBox(token as SuspiciousToken)
})

const overlayStyle = computed<Record<string, string>>((): Record<string, string> => {
  const geometry = overlayGeometry.value
  if (!geometry) return {}
  return {
    left: `${geometry.left}px`,
    top: `${geometry.top}px`,
    width: `${geometry.width}px`,
    height: `${geometry.height}px`,
  }
})

function boxStyle(box: RecognitionBox): Record<string, string> {
  const geometry = overlayGeometry.value
  if (!geometry || !Array.isArray(box) || box.length !== 4) return { display: 'none' }
  const [x1, y1, x2, y2] = box
  if (![x1, y1, x2, y2].every((value) => Number.isFinite(value))) return { display: 'none' }
  const clamp = (value: number) => Math.min(1, Math.max(0, value))
  const left = clamp(x1 / geometry.coordWidth)
  const top = clamp(y1 / geometry.coordHeight)
  const right = clamp(x2 / geometry.coordWidth)
  const bottom = clamp(y2 / geometry.coordHeight)
  if (right <= left || bottom <= top) return { display: 'none' }
  return {
    left: `${left * 100}%`,
    top: `${top * 100}%`,
    width: `${(right - left) * 100}%`,
    height: `${(bottom - top) * 100}%`,
  }
}

function motionBehavior(): ScrollBehavior {
  if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
    return 'auto'
  }
  return 'smooth'
}

function centerStageOn(target: HTMLElement) {
  const stage = stageRef.value
  if (!stage) return
  const stageRect = stage.getBoundingClientRect()
  const targetRect = target.getBoundingClientRect()
  const left = stage.scrollLeft + targetRect.left - stageRect.left - stage.clientWidth / 2 + targetRect.width / 2
  const top = stage.scrollTop + targetRect.top - stageRect.top - stage.clientHeight / 2 + targetRect.height / 2
  stage.scrollTo({
    left: Math.max(0, left),
    top: Math.max(0, top),
    behavior: motionBehavior(),
  })
}

function scrollTokenBoxIntoView(anchor: TokenAnchor) {
  const stage = stageRef.value
  if (!stage || !supportsOverlayMedia.value) return
  const target = stage.querySelector<HTMLElement>(`[data-token-box="${anchor.line}-${anchor.index}"]`)
  if (target) centerStageOn(target)
}

function scrollLineBoxIntoView(line: number) {
  const stage = stageRef.value
  if (!stage || !supportsOverlayMedia.value) return
  const target = stage.querySelector<HTMLElement>(`[data-line-box="${line}"]`)
  if (target) centerStageOn(target)
}

function scrollChipIntoView(line: number, index: number) {
  const target = document.querySelector<HTMLElement>(`[data-chip-key="${line}-${index}"]`)
  target?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: motionBehavior() })
}

function scrollLineRowIntoView(line: number) {
  const target = document.querySelector<HTMLElement>(`[data-line-row="${line}"]`)
  target?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: motionBehavior() })
}

function updateOverlayGeometry() {
  const stage = stageRef.value
  const img = stage?.querySelector<HTMLImageElement>('.auth-image img')
  if (!stage || !img || img.complete === false) {
    overlayGeometry.value = null
    return
  }
  const naturalWidth = img.naturalWidth || imageNatural.value?.naturalWidth || 0
  const naturalHeight = img.naturalHeight || imageNatural.value?.naturalHeight || 0
  if (naturalWidth <= 0 || naturalHeight <= 0) {
    overlayGeometry.value = null
    return
  }
  const stageRect = stage.getBoundingClientRect()
  const imgRect = img.getBoundingClientRect()
  if (imgRect.width <= 0 || imgRect.height <= 0) {
    overlayGeometry.value = null
    return
  }
  let contentLeft = imgRect.left
  let contentTop = imgRect.top
  let contentWidth = imgRect.width
  let contentHeight = imgRect.height
  const objectFit = window.getComputedStyle(img).objectFit
  if (objectFit === 'contain' || objectFit === 'scale-down') {
    const scale = Math.min(imgRect.width / naturalWidth, imgRect.height / naturalHeight)
    contentWidth = naturalWidth * scale
    contentHeight = naturalHeight * scale
    contentLeft += (imgRect.width - contentWidth) / 2
    contentTop += (imgRect.height - contentHeight) / 2
  }
  const recordWidth = record.value?.width
  const recordHeight = record.value?.height
  const coordWidth =
    typeof recordWidth === 'number' && Number.isFinite(recordWidth) && recordWidth > 0
      ? recordWidth
      : naturalWidth
  const coordHeight =
    typeof recordHeight === 'number' && Number.isFinite(recordHeight) && recordHeight > 0
      ? recordHeight
      : naturalHeight
  overlayGeometry.value = {
    left: contentLeft - stageRect.left - stage.clientLeft + stage.scrollLeft,
    top: contentTop - stageRect.top - stage.clientTop + stage.scrollTop,
    width: contentWidth,
    height: contentHeight,
    coordWidth,
    coordHeight,
  }
}

function scheduleOverlayGeometry() {
  if (overlayFrame) window.cancelAnimationFrame(overlayFrame)
  overlayFrame = window.requestAnimationFrame(() => {
    overlayFrame = 0
    updateOverlayGeometry()
  })
}

function bindOverlayObserver() {
  overlayResizeObserver?.disconnect()
  overlayResizeObserver = null
  const stage = stageRef.value
  if (!stage || typeof ResizeObserver === 'undefined') return
  overlayResizeObserver = new ResizeObserver(() => scheduleOverlayGeometry())
  overlayResizeObserver.observe(stage)
  const img = stage.querySelector<HTMLImageElement>('.auth-image img')
  if (img) overlayResizeObserver.observe(img)
}

function handleImageLoad(size: { naturalWidth: number; naturalHeight: number }) {
  imageNatural.value = size
  nextTick(() => {
    bindOverlayObserver()
    updateOverlayGeometry()
    if (!supportsOverlayMedia.value) return
    if (selectedToken.value) {
      nextTick(() => {
        if (selectedToken.value) scrollTokenBoxIntoView(selectedToken.value)
      })
    } else if (activeLine.value !== null) {
      const line = activeLine.value
      nextTick(() => scrollLineBoxIntoView(line))
    }
  })
}

function ensureOverlayMedia() {
  if (supportsOverlayMedia.value) return
  const fallback: MediaKind | null = availableMedia.value.includes('original')
    ? 'original'
    : availableMedia.value.includes('annotated')
      ? 'annotated'
      : null
  if (fallback) selectMedia(fallback)
}

function isTokenSelected(line: number, index: number): boolean {
  return selectedToken.value?.line === line && selectedToken.value.index === index
}

function isTokenEmphasized(line: number, index: number): boolean {
  return emphasizedToken.value?.line === line && emphasizedToken.value.index === index
}

function setHoveredToken(line: number, index: number) {
  hoveredToken.value = { line, index }
}

function clearHoveredToken(line: number, index: number) {
  if (hoveredToken.value?.line === line && hoveredToken.value.index === index) {
    hoveredToken.value = null
  }
}

function selectToken(line: RecognitionLine, index: number, origin: 'chip' | 'box' = 'chip') {
  const token = line.suspicious_tokens[index]
  if (!token) return
  const current = selectedToken.value
  if (origin === 'chip' && current?.line === line.line && current.index === index) {
    selectedToken.value = null
    if (activeLine.value === line.line) activeLine.value = null
    return
  }
  selectedToken.value = { line: line.line, index }
  activeLine.value = line.line
  if (hasBoxData.value && tokenHasBox(token)) ensureOverlayMedia()
  nextTick(() => {
    const anchor = selectedToken.value
    if (!anchor) return
    if (origin === 'chip') scrollTokenBoxIntoView(anchor)
    else scrollChipIntoView(line.line, index)
  })
}

function selectTokenFromBox(lineNumber: number, tokenIndex: number) {
  const line = record.value?.lines.find((item) => item.line === lineNumber)
  if (line) selectToken(line, tokenIndex, 'box')
}

function toggleLineBox(lineNumber: number) {
  if (activeLine.value === lineNumber && !selectedToken.value) {
    activeLine.value = null
    return
  }
  activeLine.value = lineNumber
  selectedToken.value = null
  nextTick(() => scrollLineRowIntoView(lineNumber))
}

function locateLine(line: RecognitionLine) {
  if (!hasBoxData.value) return
  const same = activeLine.value === line.line && !selectedToken.value
  activeLine.value = same ? null : line.line
  selectedToken.value = null
  if (same) return
  ensureOverlayMedia()
  nextTick(() => scrollLineBoxIntoView(line.line))
}

function clearBoxSelection() {
  selectedToken.value = null
  hoveredToken.value = null
  activeLine.value = null
}

const qualityView = computed(() => {
  const q = record.value?.quality || {}
  const num = (value: unknown): number | null => {
    if (typeof value === 'number' && Number.isFinite(value)) return value
    const parsed = Number(value)
    return Number.isFinite(parsed) && value !== null && value !== '' ? parsed : null
  }
  const text = (value: unknown): string => (typeof value === 'string' ? value : '')
  return {
    ok: q.ok !== false,
    width: num(q.width),
    height: num(q.height),
    blurScore: num(q.blur_score),
    brightness: num(q.mean_brightness),
    contrast: num(q.contrast),
    skew: num(q.skew_angle_deg),
    polarity: text(q.polarity),
    issues: Array.isArray(q.issues) ? q.issues.map((item) => String(item)) : [],
  }
})

const polarityLabel = computed(() => {
  const polarity = qualityView.value.polarity
  if (polarity === 'dark') return '暗点（常规凸点）'
  if (polarity === 'light') return '亮点（反相）'
  return polarity || '—'
})

function mediaIcon(kind: MediaKind): string {
  if (kind === 'annotated') return 'scan'
  if (kind === 'enhanced') return 'sparkles'
  if (kind === 'binary') return 'eye'
  return 'image'
}

function numText(value: number | null, digits = 1, suffix = ''): string {
  if (value === null || !Number.isFinite(value)) return '—'
  return `${value.toFixed(digits)}${suffix}`
}

function syncEdits(next: RecognitionDetail) {
  for (const key of Object.keys(edits)) delete edits[Number(key)]
  for (const key of Object.keys(expanded)) delete expanded[Number(key)]
  for (const line of next.lines) edits[line.line] = line.text
  noteDraft.value = next.note || ''
}

function applyRecord(next: RecognitionDetail, resetEdits = true) {
  record.value = next
  if (resetEdits) syncEdits(next)
  const available = MEDIA_KINDS.filter((kind) => Boolean(next.images[kind]))
  if (!available.includes(activeMedia.value)) {
    activeMedia.value = available.includes('original') ? 'original' : available[0] || 'original'
  }
  zoom.value = 1
  clearBoxSelection()
  imageNatural.value = null
  overlayGeometry.value = null
  nextTick(() => {
    updateOverlayGeometry()
    scheduleOverlayGeometry()
  })
}

function stopPolling() {
  if (pollTimer) {
    window.clearTimeout(pollTimer)
    pollTimer = undefined
  }
}

function schedulePoll() {
  stopPolling()
  if (record.value?.status === 'processing') {
    pollTimer = window.setTimeout(() => load(true), 2500)
  }
}

async function load(silent = false) {
  if (!recordId.value) {
    loading.value = false
    loadError.value = '识别记录编号无效，请从识别记录列表重新进入'
    return
  }
  if (!silent) {
    loading.value = true
    loadError.value = ''
  }
  try {
    const data = await api.get<RecognitionDetail>(`/recognitions/${recordId.value}`)
    applyRecord(data, true)
    saveError.value = ''
    if (data.status === 'processing') schedulePoll()
    else stopPolling()
  } catch (error) {
    if (record.value && silent) {
      toast(errorMessage(error), 'error')
    } else {
      loadError.value = errorMessage(error)
      loadErrorHint.value = errorHint(error)
    }
    stopPolling()
  } finally {
    loading.value = false
  }
}

const loadErrorHint = ref('')

async function loadTextbooks() {
  try {
    const data = await api.get<{ items: Textbook[] }>('/textbooks')
    textbooks.value = data.items.filter((item) => item.is_active)
  } catch {
    /* 教材列表仅用于重识别选项，读取失败不阻塞校对 */
  }
}

function selectMedia(kind: MediaKind) {
  activeMedia.value = kind
  zoom.value = 1
  imageNatural.value = null
  overlayGeometry.value = null
  if (stageRef.value) stageRef.value.scrollTo({ top: 0, left: 0 })
  nextTick(() => {
    updateOverlayGeometry()
    scheduleOverlayGeometry()
  })
}

function handleMediaTabKeydown(event: KeyboardEvent, kind: MediaKind) {
  const kinds = availableMedia.value
  if (kinds.length < 2) return
  const index = kinds.indexOf(kind)
  let target: MediaKind | null = null
  if (event.key === 'ArrowRight') target = kinds[(index + 1) % kinds.length]
  else if (event.key === 'ArrowLeft') target = kinds[(index - 1 + kinds.length) % kinds.length]
  else if (event.key === 'Home') target = kinds[0]
  else if (event.key === 'End') target = kinds[kinds.length - 1]
  if (target === null) return
  event.preventDefault()
  selectMedia(target)
  nextTick(() => document.getElementById(`media-tab-${target}`)?.focus())
}

function setZoom(value: number) {
  zoom.value = Math.min(3, Math.max(1, value))
  if (stageRef.value) stageRef.value.scrollTo({ top: 0, left: 0 })
}

function restoreSaved(line: RecognitionLine) {
  edits[line.line] = line.text
}

function restoreOriginal(line: RecognitionLine) {
  edits[line.line] = line.original
}

function resetLineFilters() {
  lineQuery.value = ''
  onlySuspicious.value = false
}

function goBack() {
  if (dirty.value && !window.confirm('有尚未保存的校对修改，确定离开吗？')) return
  stopPolling()
  navigate('/recognitions')
}

async function save(markReviewed: boolean) {
  const current = record.value
  if (!current || saving.value) return
  const lineEdits = current.lines
    .filter((line) => currentText(line) !== line.text)
    .map((line) => ({ line: line.line, text: currentText(line) }))
  const note = noteDraft.value.trim()
  const noteChanged = note !== (current.note || '').trim()
  if (!markReviewed && lineEdits.length === 0 && !noteChanged) {
    toast('没有需要保存的修改', 'info')
    return
  }
  for (const edit of lineEdits) {
    if (edit.text.length > 2000) {
      toast(`第 ${edit.line} 行超过 2000 字上限，请精简后再保存`, 'error')
      return
    }
  }
  saving.value = true
  savingMode.value = markReviewed ? 'review' : 'save'
  saveError.value = ''
  try {
    const payload: Record<string, unknown> = { note, mark_reviewed: markReviewed }
    if (lineEdits.length > 0) payload.lines = lineEdits
    const updated = await api.patch<RecognitionDetail>(`/recognitions/${current.id}`, payload)
    const wasReviewed = current.review_status === 'reviewed'
    applyRecord(updated, true)
    if (markReviewed) {
      toast('已保存并标记为已人工校对')
    } else if (lineEdits.length > 0 && wasReviewed) {
      toast('修改已保存，记录已回到“待人工校对”，请确认后重新标记', 'info')
    } else {
      toast('修改已保存')
    }
  } catch (error) {
    const message = errorMessage(error)
    saveError.value = errorHint(error) ? `${message}：${errorHint(error)}` : message
    toast(message, 'error')
  } finally {
    saving.value = false
    savingMode.value = ''
  }
}

function toggleRerun() {
  if (rerunOpen.value) {
    rerunOpen.value = false
    return
  }
  if (!record.value || record.value.status === 'processing') return
  if (dirty.value && !window.confirm('有尚未保存的校对修改，重新识别将不会保留这些修改。继续吗？')) return
  rerun.threshold = String(record.value.threshold)
  rerun.use_textbook = record.value.use_textbook
  rerun.textbook_id = record.value.textbook_id ?? ''
  rerunError.value = ''
  rerunOpen.value = true
}

async function submitRerun() {
  const current = record.value
  if (!current || rerunBusy.value) return
  rerunError.value = ''
  const payload: Record<string, unknown> = { use_textbook: rerun.use_textbook }
  const rawThreshold = (rerun.threshold === '' ? '' : String(rerun.threshold)).trim()
  if (rawThreshold) {
    const parsed = Number(rawThreshold)
    if (!Number.isFinite(parsed) || parsed < 0.0001 || parsed > 1) {
      rerunError.value = '置信度阈值必须在 0.0001 到 1 之间'
      return
    }
    payload.threshold = parsed
  }
  if (rerun.use_textbook && rerun.textbook_id) payload.textbook_id = rerun.textbook_id
  rerunBusy.value = true
  try {
    const next = await api.post<RecognitionDetail>(`/recognitions/${current.id}/rerun`, payload)
    if (!next || typeof next.id !== 'number') {
      toast('已提交重新识别，请稍后刷新记录列表查看新记录', 'info')
      navigate('/recognitions')
      return
    }
    applyRecord(next, true)
    rerunOpen.value = false
    toast('已生成新的识别记录，原记录保持不变')
    navigate(`/recognitions/${next.id}`)
  } catch (error) {
    rerunError.value = errorHint(error) ? `${errorMessage(error)}：${errorHint(error)}` : errorMessage(error)
  } finally {
    rerunBusy.value = false
  }
}

function openAssignment() {
  const current = record.value
  if (!current) return
  if (dirty.value && !window.confirm('有尚未保存的校对修改，离开后这些修改会丢失。继续去加入批改吗？')) return
  navigate('/assignments', { recognition_id: String(current.id) })
}

function beforeUnload(event: BeforeUnloadEvent) {
  if (!dirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
  loadTextbooks()
  load()
})

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  stopPolling()
  overlayResizeObserver?.disconnect()
  overlayResizeObserver = null
  if (overlayFrame) {
    window.cancelAnimationFrame(overlayFrame)
    overlayFrame = 0
  }
})

watch(zoom, () => {
  nextTick(() => scheduleOverlayGeometry())
})

watch(
  () => props.id,
  (nextId, previousId) => {
    if (!nextId || nextId === previousId) return
    stopPolling()
    rerunOpen.value = false
    saveError.value = ''
    load()
  },
)
</script>

<template>
  <div class="page recognition-page">
    <button class="back-link" type="button" @click="goBack">
      <AppIcon name="back" :size="16" />
      返回识别记录
    </button>

    <div v-if="loading && !record" class="card card-pad state-card">
      <span class="spinner"></span>
      <p>正在读取识别记录与转写结果…</p>
    </div>

    <div v-else-if="loadError && !record" class="card card-pad state-card is-error">
      <span class="state-icon"><AppIcon name="alert" :size="26" /></span>
      <h2>无法打开这份识别记录</h2>
      <p>{{ loadError }}</p>
      <p v-if="loadErrorHint" class="state-hint">{{ loadErrorHint }}</p>
      <div class="state-actions">
        <button class="btn btn-primary" type="button" @click="load()">重新加载</button>
        <button class="btn btn-ghost" type="button" @click="goBack">返回识别记录</button>
      </div>
    </div>

    <template v-else-if="record">
      <section class="card detail-hero">
        <div class="hero-main">
          <div class="hero-title-row">
            <span class="hero-id">#{{ record.id }}</span>
            <h1 class="page-title">{{ record.title }}</h1>
          </div>
          <div class="hero-badges">
            <span class="badge badge-dot" :class="`badge-${recognitionStatusTone(record.status)}`">{{ recognitionStatusLabel(record.status) }}</span>
            <span class="badge" :class="`badge-${reviewStatusTone(record.review_status)}`">{{ reviewStatusLabel(record.review_status) }}</span>
            <span v-if="record.summary.suspicious_lines > 0 && record.status === 'completed'" class="badge badge-gold">
              <AppIcon name="alert" :size="12" />
              {{ record.summary.suspicious_lines }} 行含疑点
            </span>
            <span v-else-if="record.status === 'completed' && record.summary.changed_lines > 0" class="badge badge-blue">
              已人工修改 {{ record.summary.changed_lines }} 行
            </span>
          </div>
          <div class="hero-meta">
            <span v-if="record.student" class="meta-chip">
              <AppIcon name="students" :size="14" />
              {{ record.student.name }} · {{ record.student.class_name || '未填班级' }}
            </span>
            <span v-else class="meta-chip is-muted">
              <AppIcon name="students" :size="14" />
              未关联学生（可在加入批改时归档）
            </span>
            <span class="meta-chip">
              <AppIcon name="users" :size="14" />
              {{ record.created_by?.display_name || '未知用户' }} 创建
            </span>
            <span class="meta-chip">
              <AppIcon name="clock" :size="14" />
              {{ formatDateTime(record.created_at) }}
            </span>
            <span class="meta-chip">
              <AppIcon name="shield" :size="14" />
               阈值 {{ formatThreshold(record.threshold) }}
            </span>
            <span class="meta-chip">
              <AppIcon name="bookOpen" :size="14" />
              {{ record.use_textbook ? (record.textbook_id ? '指定教材参考' : '收藏教材参考') : '未使用教材参考' }}
            </span>
          </div>
        </div>
        <div class="hero-actions">
          <button
            class="btn btn-soft"
            type="button"
            :disabled="record.status === 'processing'"
            :aria-expanded="rerunOpen"
            @click="toggleRerun"
          >
            <AppIcon name="refresh" :size="16" />
            {{ rerunOpen ? '收起重识别' : '重新识别' }}
          </button>
          <button
            class="btn btn-primary"
            type="button"
            :disabled="record.status !== 'completed'"
            :title="record.status !== 'completed' ? '识别完成后才能加入批改' : '把这份识别结果加入学生作业'"
            @click="openAssignment"
          >
            <AppIcon name="assignments" :size="16" />
            加入批改
          </button>
        </div>
      </section>

      <section v-if="rerunOpen" class="card rerun-card">
        <div class="rerun-head">
          <div>
            <h2 class="section-title">重新识别这份原图</h2>
            <p class="section-sub">会生成一条新记录，原记录和已保存的校对不会被覆盖；可用于对比不同阈值或教材参考的效果。</p>
          </div>
          <button class="icon-btn" type="button" aria-label="收起重识别面板" @click="rerunOpen = false">
            <AppIcon name="close" :size="18" />
          </button>
        </div>
        <div class="rerun-grid">
          <label class="field">
            <span>置信度阈值</span>
            <input v-model="rerun.threshold" type="number" min="0.0001" max="1" step="0.0001" inputmode="decimal" :disabled="rerunBusy" />
              <small>原记录使用 {{ formatThreshold(record.threshold) }}；降低阈值会检出更多盲符，也可能增加误检。</small>
          </label>
          <div class="field">
            <span>教材词句参考</span>
            <div class="switch-line">
              <button
                type="button"
                class="switch"
                :class="{ on: rerun.use_textbook }"
                role="switch"
                :aria-checked="rerun.use_textbook"
                :disabled="rerunBusy"
                @click="rerun.use_textbook = !rerun.use_textbook"
              >
                <span></span>
              </button>
              <span>{{ rerun.use_textbook ? '启用教材参考' : '仅使用通用词库' }}</span>
            </div>
            <div v-if="rerun.use_textbook" class="select-wrap mt-8">
              <select v-model="rerun.textbook_id" :disabled="rerunBusy || textbooks.length === 0">
                <option value="">沿用上次教材设置{{ record.textbook_id ? '' : '（收藏教材）' }}</option>
                <option v-for="book in textbooks" :key="book.id" :value="book.id">{{ book.title }}{{ book.favorite ? ' · 已收藏' : '' }}</option>
              </select>
            </div>
          </div>
        </div>
        <div v-if="rerunError" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="17" />
          <div><strong>重新识别失败</strong><p>{{ rerunError }}</p></div>
        </div>
        <div class="rerun-actions">
          <button class="btn btn-ghost" type="button" :disabled="rerunBusy" @click="rerunOpen = false">取消</button>
          <button class="btn btn-primary" type="button" :disabled="rerunBusy" @click="submitRerun">
            <span v-if="rerunBusy" class="spinner spinner-sm"></span>
            <AppIcon v-else name="refresh" :size="16" />
            {{ rerunBusy ? '正在重新识别…' : '开始重新识别' }}
          </button>
        </div>
      </section>

      <section v-if="record.status === 'failed'" class="card card-pad failed-card">
        <span class="failed-icon"><AppIcon name="alert" :size="24" /></span>
        <div>
          <h2>这份记录识别失败</h2>
          <p>{{ record.error_message || '模型处理过程中出现错误，请检查图片后重新识别。' }}</p>
          <p class="muted-note">失败记录没有可校对的转写文本；可以调整阈值后重新识别这张原图。</p>
          <div class="state-actions">
            <button class="btn btn-primary" type="button" @click="toggleRerun">
              <AppIcon name="refresh" :size="16" />
              重新识别
            </button>
            <button class="btn btn-ghost" type="button" @click="goBack">返回列表</button>
          </div>
        </div>
      </section>

      <section v-else-if="record.status === 'processing'" class="card card-pad processing-state">
        <span class="spinner"></span>
        <h2>这份记录正在处理中</h2>
        <p>页面会自动刷新识别结果，通常只需要几秒到几十秒，请保持页面打开。</p>
      </section>

      <template v-else>
        <div class="detail-workspace">
          <div class="viewer-col">
            <section class="card viewer-card">
              <div class="viewer-head">
                <div>
                  <h2 class="section-title">原图对照</h2>
                  <p class="section-sub">对照盲文原图逐行校对；可切换原图、检测标注图、增强图与二值图，支持放大查看细节。</p>
                </div>
                <span class="badge badge-dot" :class="`badge-${recognitionStatusTone(record.status)}`">{{ recognitionStatusLabel(record.status) }}</span>
              </div>

              <div class="viewer-toolbar">
                <div class="media-tabs" role="tablist" aria-label="图片类型">
                  <button
                    v-for="kind in availableMedia"
                    :key="kind"
                    :id="`media-tab-${kind}`"
                    type="button"
                    role="tab"
                    class="media-tab"
                    :class="{ active: activeMedia === kind }"
                    :aria-selected="activeMedia === kind"
                    :aria-controls="'media-panel'"
                    :tabindex="activeMedia === kind ? 0 : -1"
                    @click="selectMedia(kind)"
                    @keydown="handleMediaTabKeydown($event, kind)"
                  >
                    <AppIcon :name="mediaIcon(kind)" :size="15" />
                    {{ MEDIA_LABELS[kind] }}
                  </button>
                </div>
                <div class="zoom-tools" aria-label="图片缩放">
                  <button type="button" class="zoom-btn" :disabled="zoom <= 1" aria-label="缩小图片" @click="setZoom(zoom - 0.5)">−</button>
                  <span class="zoom-value">{{ zoom.toFixed(1) }}×</span>
                  <button type="button" class="zoom-btn" :disabled="zoom >= 3" aria-label="放大图片" @click="setZoom(zoom + 0.5)">＋</button>
                  <button type="button" class="zoom-fit" :disabled="zoom === 1" @click="setZoom(1)">适应</button>
                </div>
              </div>

              <div
                id="media-panel"
                ref="stageRef"
                class="viewer-stage"
                :class="{ 'is-zoomed': zoom > 1 }"
                :style="{ '--zoom': zoom }"
                role="tabpanel"
                :aria-labelledby="`media-tab-${activeMedia}`"
              >
                <AuthImage
                  :src="activeMediaUrl"
                  :alt="`${record.title} · ${MEDIA_LABELS[activeMedia]}`"
                  @load="handleImageLoad"
                />
                <div
                  v-if="overlayGeometry && supportsOverlayMedia && hasBoxData"
                  class="box-overlay"
                  :style="overlayStyle"
                  role="group"
                  aria-label="图像坐标框"
                >
                  <span
                    v-for="det in overlayDetectionBoxes"
                    :key="det.key"
                    class="detect-box"
                    :style="boxStyle(det.box)"
                    aria-hidden="true"
                  ></span>
                  <button
                    v-for="lineBox in overlayLineBoxes"
                    :key="`line-${lineBox.line}`"
                    type="button"
                    class="line-box"
                    :class="{ 'is-active': activeLine === lineBox.line && !selectedToken }"
                    :style="boxStyle(lineBox.box)"
                    :data-line-box="lineBox.line"
                    :aria-pressed="activeLine === lineBox.line && !selectedToken"
                    :aria-label="`第 ${lineBox.line} 行识别框${lineBox.suspiciousCount > 0 ? `，含 ${lineBox.suspiciousCount} 处疑点` : ''}`"
                    :title="`第 ${lineBox.line} 行${lineBox.suspiciousCount > 0 ? ` · ${lineBox.suspiciousCount} 处疑点` : ''}`"
                    @click="toggleLineBox(lineBox.line)"
                  ></button>
                  <button
                    v-for="box in overlayTokenBoxes"
                    :key="box.key"
                    type="button"
                    class="token-box"
                    :class="{
                      'is-selected': isTokenSelected(box.line, box.tokenIndex),
                      'is-emphasized': isTokenEmphasized(box.line, box.tokenIndex),
                    }"
                    :style="boxStyle(box.box)"
                    :data-token-box="`${box.line}-${box.tokenIndex}`"
                    :aria-pressed="isTokenSelected(box.line, box.tokenIndex)"
                    :aria-label="`第 ${box.line} 行可疑字词“${box.text || '空'}”${box.label ? `，盲符 ${box.label}` : ''}`"
                    :title="`第 ${box.line} 行可疑字词：${box.text || '（空）'}${box.label ? `（${box.label}）` : ''}`"
                    @click="selectTokenFromBox(box.line, box.tokenIndex)"
                    @mouseenter="setHoveredToken(box.line, box.tokenIndex)"
                    @mouseleave="clearHoveredToken(box.line, box.tokenIndex)"
                    @focus="setHoveredToken(box.line, box.tokenIndex)"
                    @blur="clearHoveredToken(box.line, box.tokenIndex)"
                  ></button>
                </div>
              </div>

              <div class="viewer-foot">
                <div class="legend">
                  <span class="legend-item"><i class="legend-dot is-original"></i> 原图保留原始凸点纹理</span>
                  <span class="legend-item"><i class="legend-dot is-annotated"></i> 标注图来自 YOLO 检测结果</span>
                  <template v-if="hasBoxData">
                    <span class="legend-item"><i class="legend-dot is-detect"></i> 盲符检测框</span>
                    <span class="legend-item"><i class="legend-dot is-linebox"></i> 行框（点击定位该行）</span>
                    <span class="legend-item"><i class="legend-dot is-suspicious"></i> 可疑字词框</span>
                  </template>
                </div>
                <span v-if="availableMedia.length === 0" class="viewer-warn"><AppIcon name="alert" :size="14" /> 没有可用的图片文件</span>
                <span v-else-if="!hasBoxData" class="viewer-warn">
                  <AppIcon name="alert" :size="14" />
                  这段记录生成于坐标联动前，没有坐标数据；重新识别后可查看坐标框
                </span>
                <span v-else-if="!supportsOverlayMedia" class="viewer-tip">
                  当前为{{ MEDIA_LABELS[activeMedia] }}视图，坐标框仅在原图和检测标注图上显示
                </span>
                <span v-else-if="selectedTokenMissingBox" class="viewer-warn">
                  <AppIcon name="alert" :size="14" />
                  当前可疑字词缺少坐标信息，无法定位到原图
                </span>
                <span v-else class="viewer-tip">
                  {{ MEDIA_LABELS[activeMedia] }} · {{ zoom > 1 ? '拖动滚动条查看细节' : '点击可疑字词或坐标框可相互定位；点击“＋”放大查看凸点与盲符' }}
                </span>
              </div>
            </section>

            <section class="card card-pad quality-card">
              <div class="section-head">
                <div>
                  <h2 class="section-title">图像质量与预处理</h2>
                  <p class="section-sub">上传时的质量预检结果；未通过预检的图片不会进入检测与转写。</p>
                </div>
                <span class="badge" :class="qualityView.ok ? 'badge-green' : 'badge-red'">
                  {{ qualityView.ok ? '预检通过' : '存在质量问题' }}
                </span>
              </div>
              <div class="quality-grid">
                <div class="quality-item">
                  <span>分辨率</span>
                  <strong>{{ qualityView.width ?? '—' }} × {{ qualityView.height ?? '—' }}</strong>
                </div>
                <div class="quality-item">
                  <span>清晰度（拉普拉斯方差）</span>
                  <strong>{{ numText(qualityView.blurScore) }}</strong>
                </div>
                <div class="quality-item">
                  <span>平均亮度</span>
                  <strong>{{ numText(qualityView.brightness) }}</strong>
                </div>
                <div class="quality-item">
                  <span>对比度</span>
                  <strong>{{ numText(qualityView.contrast) }}</strong>
                </div>
                <div class="quality-item">
                  <span>倾斜角度</span>
                  <strong>{{ numText(qualityView.skew, 2, '°') }}</strong>
                </div>
                <div class="quality-item">
                  <span>凸点极性</span>
                  <strong>{{ polarityLabel }}</strong>
                </div>
              </div>
              <div v-if="qualityView.issues.length > 0" class="quality-issues">
                <strong><AppIcon name="alert" :size="14" /> 质量问题</strong>
                <ul>
              <li v-for="(issue, idx) in qualityView.issues" :key="`${idx}-${issue}`">{{ issue }}</li>
                </ul>
              </div>
              <p class="muted-note">
                <AppIcon name="info" :size="14" />
                检测与转写使用上传原图；增强图与二值图用于展示和辅助，不会改变模型输入。自动转写仅作教学辅助，必须对照原图人工校对。
              </p>
            </section>
          </div>

          <section class="card editor-card">
            <div class="editor-head">
              <div>
                <h2 class="section-title">逐行校对</h2>
                <p class="section-sub">对照左侧图片修改每一行文本；点击保存后才会写回记录，并生成新的校对运行。</p>
              </div>
              <div class="editor-actions">
                <template v-if="dirty || record.review_status !== 'reviewed'">
                  <button v-if="dirty" class="btn btn-soft btn-sm" type="button" :disabled="saving" @click="save(false)">
                    <span v-if="saving && savingMode === 'save'" class="spinner spinner-sm"></span>
                    <AppIcon v-else name="save" :size="15" />
                    保存修改
                  </button>
                  <button class="btn btn-primary btn-sm" type="button" :disabled="saving" @click="save(true)">
                    <span v-if="saving && savingMode === 'review'" class="spinner spinner-sm"></span>
                    <AppIcon v-else name="check" :size="15" />
                    {{
                      saving && savingMode === 'review'
                        ? '正在保存…'
                        : record.review_status === 'reviewed'
                          ? '保存并保持已校对'
                          : '保存并标记已校对'
                    }}
                  </button>
                </template>
                <span v-else class="badge badge-green"><AppIcon name="check" :size="12" /> 已人工校对</span>
              </div>
            </div>

            <div v-if="isReviewed" class="editor-note is-review">
              <AppIcon name="check" :size="16" />
              <div>
                <strong>这份记录已标记为人工校对</strong>
                <p>最近保存于 {{ formatDateTime(record.updated_at) }}。若继续修改文本，请选择“保存并保持已校对”以保留校对状态；选择“保存修改”会回到待人工校对。</p>
              </div>
            </div>
            <div v-else-if="record.summary.suspicious_lines > 0" class="editor-note is-warn">
              <AppIcon name="alert" :size="16" />
              <div>
                <strong>自动转写有 {{ record.summary.suspicious_lines }} 行含 {{ record.summary.suspicious_tokens }} 处可疑</strong>
                <p>可疑字词已用金色标出，请逐行对照原图确认；改完后点击“保存并标记已校对”。</p>
              </div>
            </div>
            <div v-else-if="record.lines.length > 0" class="editor-note is-info">
              <AppIcon name="info" :size="16" />
              <div>
                <strong>自动转写没有标出可疑字词</strong>
                <p>这不代表转写完全正确；请仍然对照原图检查同音字、简写与边界盲符，确认后标记为已校对。</p>
              </div>
            </div>

            <div class="editor-stats">
              <div class="stat-pill"><span>转写行数</span><strong>{{ record.summary.line_count }}</strong></div>
              <div class="stat-pill" :class="{ 'is-warn': record.summary.suspicious_lines > 0 }"><span>可疑行</span><strong>{{ record.summary.suspicious_lines }}</strong></div>
              <div class="stat-pill"><span>可疑字词</span><strong>{{ record.summary.suspicious_tokens }}</strong></div>
              <div class="stat-pill"><span>人工修改行</span><strong>{{ record.summary.changed_lines }}</strong></div>
              <div class="stat-pill"><span>文本字数</span><strong>{{ record.summary.char_count }}</strong></div>
            </div>

            <div class="editor-tools">
              <div class="search-box">
                <AppIcon name="search" :size="16" />
                <input v-model="lineQuery" type="search" placeholder="搜索转写文字或可疑词…" aria-label="搜索转写行" />
              </div>
              <button
                type="button"
                class="filter-chip"
                :class="{ active: onlySuspicious }"
                :aria-pressed="onlySuspicious"
                @click="onlySuspicious = !onlySuspicious"
              >
                <AppIcon name="alert" :size="14" />
                只看可疑行
                <span>{{ record.summary.suspicious_lines }}</span>
              </button>
              <span class="line-count">显示 {{ filteredLines.length }} / {{ record.lines.length }} 行</span>
            </div>

            <div v-if="record.lines.length === 0" class="lines-empty">
              <EmptyState
                icon="braille"
                title="没有可编辑的转写行"
                description="模型没有从这份图片中检测到可解码的盲符。可以调整置信度阈值或教材参考后重新识别。"
              >
                <button class="btn btn-soft btn-sm" type="button" @click="toggleRerun">
                  <AppIcon name="refresh" :size="15" />
                  重新识别
                </button>
              </EmptyState>
            </div>

            <div v-else-if="filteredLines.length === 0" class="lines-empty">
              <EmptyState
                icon="search"
                title="没有符合条件的行"
                description="当前搜索词或“只看可疑行”筛选下没有内容。"
              >
                <button class="btn btn-soft btn-sm" type="button" @click="resetLineFilters">清除筛选</button>
              </EmptyState>
            </div>

            <div v-else class="line-list">
              <article
                v-for="line in filteredLines"
                :key="line.line"
                :data-line-row="line.line"
                class="line-row"
                :class="{
                  'is-suspicious': line.suspicious,
                  'is-dirty': currentText(line) !== line.text,
                  'is-reverted-original': line.changed && currentText(line) === line.original,
                  'is-active': activeLine === line.line,
                }"
              >
                <div class="line-head">
                  <div class="line-head-left">
                    <span class="line-no">{{ line.line }}</span>
                    <span class="line-label">第 {{ line.line }} 行</span>
                    <span v-if="line.suspicious" class="line-flag is-warn">
                      <AppIcon name="alert" :size="12" />
                      可疑{{ line.suspicious_tokens.length > 0 ? ` ${line.suspicious_tokens.length} 处` : '' }}
                    </span>
                    <span v-if="currentText(line) !== line.original" class="line-flag is-blue">本次已改</span>
                    <span v-else-if="line.changed" class="line-flag is-green">已人工改过</span>
                    <span v-if="currentText(line) !== line.text" class="line-flag is-gold">未保存</span>
                  </div>
                  <div class="line-head-actions">
                    <button
                      v-if="hasBoxData"
                      type="button"
                      class="mini-link locate-link"
                      :class="{ 'is-active': activeLine === line.line && !selectedToken }"
                      :aria-pressed="activeLine === line.line && !selectedToken"
                      @click="locateLine(line)"
                    >
                      <AppIcon name="scan" :size="12" />
                      定位原图
                    </button>
                    <button
                      v-if="currentText(line) !== line.text"
                      type="button"
                      class="mini-link"
                      :disabled="saving"
                      @click="restoreSaved(line)"
                    >
                      还原到已保存
                    </button>
                    <button
                      v-if="currentText(line) !== line.original"
                      type="button"
                      class="mini-link"
                      :disabled="saving"
                      @click="restoreOriginal(line)"
                    >
                      恢复自动转写
                    </button>
                    <button
                      type="button"
                      class="mini-link"
                      :aria-expanded="Boolean(expanded[line.line])"
                      @click="expanded[line.line] = !expanded[line.line]"
                    >
                      {{ expanded[line.line] ? '收起详情' : '详情/疑点' }}
                    </button>
                  </div>
                </div>

                <div class="auto-text">
                  <span class="auto-label">自动转写</span>
                  <p>{{ line.original || '（空行）' }}</p>
                  <div v-if="line.suspicious_tokens.length > 0" class="susp-tokens">
                    <button
                      v-for="(token, index) in line.suspicious_tokens"
                      :key="`${line.line}-${index}`"
                      type="button"
                      class="susp-chip"
                      :class="{
                        'is-selected': isTokenSelected(line.line, index),
                        'is-emphasized': isTokenEmphasized(line.line, index),
                        'has-box': tokenHasBox(token),
                      }"
                      :data-chip-key="`${line.line}-${index}`"
                      :aria-pressed="isTokenSelected(line.line, index)"
                      :title="`${token.reasons.join('；')}${hasBoxData ? (tokenHasBox(token) ? '；点击定位原图' : '；该字词缺少坐标') : ''}`"
                      @click="selectToken(line, index, 'chip')"
                      @mouseenter="setHoveredToken(line.line, index)"
                      @mouseleave="clearHoveredToken(line.line, index)"
                      @focus="setHoveredToken(line.line, index)"
                      @blur="clearHoveredToken(line.line, index)"
                    >
                      {{ token.text || '（空）' }}
                      <small v-if="token.pinyin">· {{ token.pinyin }}</small>
                    </button>
                  </div>
                </div>

                <div class="edit-line">
                  <span class="edit-label">校对文本</span>
                  <input
                    v-model="edits[line.line]"
                    type="text"
                    maxlength="2000"
                    :placeholder="`输入第 ${line.line} 行的校对文本`"
                    :aria-label="`第 ${line.line} 行校对文本`"
                    :disabled="saving"
                  />
                  <button
                    v-if="line.suspicious"
                    type="button"
                    class="line-detail-toggle"
                    :aria-expanded="Boolean(expanded[line.line])"
                    @click="expanded[line.line] = !expanded[line.line]"
                  >
                    <AppIcon name="info" :size="15" />
                  </button>
                </div>

                <div v-if="expanded[line.line]" class="line-detail">
                  <div v-if="line.suspicious_tokens.length > 0" class="detail-block">
                    <strong>可疑字词与原因</strong>
                    <ul class="susp-reason-list">
                      <li v-for="(token, index) in line.suspicious_tokens" :key="`reason-${line.line}-${index}`">
                        <span class="reason-token">{{ token.text || '（空）' }}</span>
                        <span v-if="token.pinyin" class="reason-pinyin">{{ token.pinyin }}</span>
            <span v-for="(label, idx) in token.labels" :key="`${idx}-${label}`" class="reason-label">{{ label }}</span>
                        <span class="reason-text">{{ token.reasons.join('；') }}</span>
                      </li>
                    </ul>
                  </div>
                  <div v-if="line.changed" class="detail-block">
                    <p><strong>原始自动转写：</strong>{{ line.original || '（空行）' }}</p>
                    <p><strong>上次人工保存：</strong>{{ line.text || '（空行）' }}</p>
                  </div>
                  <p v-if="!line.suspicious && !line.changed" class="detail-muted">
                    本行自动转写没有标记疑点。如果与原图不符，可直接在上方修改；保存后系统会重新计算可疑项。
                  </p>
                </div>
              </article>
            </div>

            <div class="note-block">
              <label class="field">
                <span>识别 / 校对备注</span>
                <textarea
                  v-model="noteDraft"
                  rows="3"
                  maxlength="2000"
                  placeholder="记录拍照情况、异常或教学备注，例如：原图第 3 行有污点，已人工修正。"
                  :disabled="saving"
                ></textarea>
                <small>备注会随校对结果一并保存，并写入导出文档。</small>
              </label>
            </div>

            <div v-if="saveError" class="form-alert form-alert-error" role="alert">
              <AppIcon name="alert" :size="17" />
              <div><strong>保存失败</strong><p>{{ saveError }}</p></div>
            </div>

            <div class="editor-footer">
              <div class="save-state" :class="{ 'is-dirty': dirty }">
                <span class="save-dot"></span>
                <span v-if="dirty">{{ dirtyLabel }}，请保存后离开</span>
                <span v-else>{{ isReviewed ? '校对内容已保存' : '校对内容已同步' }}</span>
              </div>
              <div class="editor-actions">
                <template v-if="dirty || record.review_status !== 'reviewed'">
                  <button v-if="dirty" class="btn btn-soft btn-sm" type="button" :disabled="saving" @click="save(false)">
                    <span v-if="saving && savingMode === 'save'" class="spinner spinner-sm"></span>
                    <AppIcon v-else name="save" :size="15" />
                    保存修改
                  </button>
                  <button class="btn btn-primary btn-sm" type="button" :disabled="saving" @click="save(true)">
                    <span v-if="saving && savingMode === 'review'" class="spinner spinner-sm"></span>
                    <AppIcon v-else name="check" :size="15" />
                    {{
                      saving && savingMode === 'review'
                        ? '正在保存…'
                        : record.review_status === 'reviewed'
                          ? '保存并保持已校对'
                          : '保存并标记已校对'
                    }}
                  </button>
                </template>
                <span v-else class="badge badge-green"><AppIcon name="check" :size="12" /> 已人工校对</span>
              </div>
            </div>
          </section>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
.recognition-page {
  padding-bottom: 28px;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 2px;
  margin-bottom: 12px;
  border: none;
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
}

.back-link:hover {
  color: var(--green-deep);
}

.state-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 46px 24px;
  text-align: center;
  border-radius: var(--radius-xl);
}

.state-card h2 {
  font-family: var(--font-serif);
  font-size: 20px;
  color: var(--ink);
}

.state-card p {
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}

.state-card .state-hint {
  max-width: 560px;
  color: var(--gold-deep);
  font-size: 12px;
}

.state-card.is-error .state-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  border-radius: 16px;
  background: var(--gold-soft);
  color: var(--gold-deep);
}

.state-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 4px;
}

.detail-hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  padding: 22px 24px;
  border-radius: var(--radius-xl);
  margin-bottom: 16px;
  flex-wrap: wrap;
}

.hero-main {
  min-width: 0;
  flex: 1 1 420px;
}

.hero-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 9px;
}

.hero-id {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border-radius: 8px;
  background: var(--green-deep);
  color: #fffaf0;
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}

.hero-title-row .page-title {
  font-size: clamp(21px, 2.2vw, 28px);
  line-height: 1.35;
}

.hero-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.hero-badges .badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.hero-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px 8px;
  margin-top: 12px;
}

.meta-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 9px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  color: var(--ink-soft);
  font-size: 11.5px;
  line-height: 1.4;
}

.meta-chip.is-muted {
  color: var(--muted);
  border-style: dashed;
}

.meta-chip .app-icon {
  color: var(--gold-deep);
  flex-shrink: 0;
}

.hero-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  flex-shrink: 0;
  padding-top: 2px;
}

.rerun-card {
  padding: 20px 24px;
  border-radius: var(--radius-xl);
  margin-bottom: 16px;
  border-color: rgba(177, 122, 44, 0.28);
  background: linear-gradient(180deg, #fffdf7, var(--card));
}

.rerun-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  flex-shrink: 0;
}

.icon-btn:hover {
  background: var(--surface-warm);
  color: var(--ink);
}

.rerun-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  margin-top: 16px;
}

.switch-line {
  display: flex;
  align-items: center;
  gap: 9px;
  min-height: 40px;
  color: var(--ink);
  font-size: 12.5px;
}

.switch {
  position: relative;
  width: 38px;
  height: 22px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  background: #e9e2d3;
  transition: background 0.18s ease, border-color 0.18s ease;
  flex-shrink: 0;
}

.switch span {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(40, 30, 10, 0.2);
  transition: transform 0.18s ease;
}

.switch.on {
  background: var(--green);
  border-color: var(--green);
}

.switch.on span {
  transform: translateX(16px);
}

.mt-8 {
  margin-top: 6px;
}

.rerun-actions {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
  margin-top: 15px;
  padding-top: 13px;
  border-top: 1px solid var(--line);
}

.failed-card {
  display: flex;
  gap: 14px;
  align-items: flex-start;
  border-radius: var(--radius-xl);
  border-color: rgba(176, 68, 54, 0.25);
  background: linear-gradient(180deg, #fff9f6, var(--card));
}

.failed-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  background: var(--red-soft);
  color: #9c3b2e;
  flex-shrink: 0;
}

.failed-card h2 {
  font-family: var(--font-serif);
  font-size: 20px;
  color: var(--ink);
  margin-bottom: 6px;
}

.failed-card p {
  color: var(--ink-soft);
  font-size: 13px;
  line-height: 1.75;
  margin-bottom: 6px;
}

.failed-card .state-actions {
  justify-content: flex-start;
  margin-top: 10px;
}

.processing-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  padding: 42px 24px;
  text-align: center;
  border-radius: var(--radius-xl);
}

.processing-state h2 {
  font-family: var(--font-serif);
  font-size: 20px;
  color: var(--ink);
}

.processing-state p {
  color: var(--muted);
  font-size: 13px;
}

.detail-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.viewer-col {
  display: flex;
  flex-direction: column;
  gap: 16px;
  position: sticky;
  top: 16px;
  min-width: 0;
}

.viewer-card {
  padding: 20px;
  border-radius: var(--radius-xl);
  overflow: hidden;
}

.viewer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.viewer-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 13px;
}

.media-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  padding: 4px;
  border-radius: 12px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
}

.media-tab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease;
}

.media-tab:hover {
  color: var(--green-deep);
}

.media-tab:focus-visible {
  outline: 2px solid var(--green-deep);
  outline-offset: 2px;
}

.media-tab.active {
  background: #fffdf8;
  color: var(--green-deep);
  font-weight: 600;
  box-shadow: 0 2px 7px -3px rgba(27, 77, 61, 0.28);
}

.zoom-tools {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.zoom-btn,
.zoom-fit {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 30px;
  border-radius: 8px;
  border: 1px solid var(--line-strong);
  background: #fffdf8;
  color: var(--ink);
  cursor: pointer;
  font-size: 13px;
  line-height: 1;
}

.zoom-btn {
  width: 30px;
  font-size: 17px;
}

.zoom-fit {
  padding: 0 9px;
  font-size: 11px;
  color: var(--muted);
}

.zoom-btn:hover:not(:disabled),
.zoom-fit:hover:not(:disabled) {
  border-color: var(--green);
  color: var(--green-deep);
}

.zoom-btn:disabled,
.zoom-fit:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.zoom-value {
  min-width: 37px;
  text-align: center;
  color: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.viewer-stage {
  --zoom: 1;
  position: relative;
  height: min(58vh, 520px);
  min-height: 300px;
  margin-top: 12px;
  border-radius: 14px;
  overflow: auto;
  background: #eee8db;
  border: 1px solid var(--line);
  scrollbar-width: thin;
}

.viewer-stage :deep(.auth-image) {
  min-height: 100%;
  height: 100%;
}

.viewer-stage.is-zoomed :deep(.auth-image) {
  display: block;
  height: auto;
  min-height: 100%;
  overflow: visible;
}

.viewer-stage.is-zoomed :deep(.auth-image img) {
  width: calc(100% * var(--zoom));
  height: auto;
  max-width: none;
  object-fit: fill;
}

.box-overlay {
  position: absolute;
  z-index: 3;
  pointer-events: none;
}

.detect-box {
  position: absolute;
  box-sizing: border-box;
  border: 1px solid rgba(27, 77, 61, 0.28);
  border-radius: 2px;
  pointer-events: none;
}

.line-box {
  position: absolute;
  z-index: 1;
  box-sizing: border-box;
  margin: 0;
  padding: 0;
  border: 1.5px dashed rgba(27, 77, 61, 0.72);
  border-radius: 4px;
  background: transparent;
  pointer-events: auto;
  cursor: pointer;
  transition: background 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
}

.line-box:hover,
.line-box.is-active {
  border: 2px solid var(--green-deep);
  background: rgba(27, 77, 61, 0.08);
  box-shadow: 0 0 0 2px rgba(27, 77, 61, 0.14);
}

.token-box {
  position: absolute;
  z-index: 2;
  box-sizing: border-box;
  margin: 0;
  padding: 0;
  border: 2px solid rgba(207, 68, 55, 0.86);
  border-radius: 4px;
  background: transparent;
  pointer-events: auto;
  cursor: pointer;
  transition: background 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
}

.token-box:hover,
.token-box.is-emphasized {
  border-color: #c23b2f;
  background: rgba(207, 68, 55, 0.14);
  box-shadow: 0 0 0 2px rgba(207, 68, 55, 0.22);
}

.token-box.is-selected {
  border: 3px solid #9c2f23;
  background: rgba(207, 68, 55, 0.24);
  box-shadow: 0 0 0 3px rgba(207, 68, 55, 0.28);
}

.line-box:focus-visible,
.token-box:focus-visible,
.susp-chip:focus-visible,
.locate-link:focus-visible {
  outline: 2px solid var(--gold-deep);
  outline-offset: 2px;
}

.viewer-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 11px;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.6;
}

.legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 13px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.legend-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.legend-dot.is-original {
  background: var(--green);
}

.legend-dot.is-annotated {
  background: var(--gold);
}

.legend-dot.is-detect {
  width: 8px;
  height: 8px;
  border: 1px solid rgba(27, 77, 61, 0.48);
  border-radius: 2px;
  background: transparent;
}

.legend-dot.is-linebox {
  width: 8px;
  height: 8px;
  border: 1px dashed var(--green);
  border-radius: 2px;
  background: transparent;
}

.legend-dot.is-suspicious {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: #cf4437;
}

.viewer-tip {
  color: var(--gold-deep);
}

.viewer-warn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: #9c3b2e;
}

.quality-card {
  border-radius: var(--radius-xl);
}

.quality-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
  margin-top: 12px;
}

.quality-item {
  padding: 10px 11px;
  border-radius: 11px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  min-width: 0;
}

.quality-item span {
  display: block;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.45;
}

.quality-item strong {
  display: block;
  margin-top: 3px;
  color: var(--ink);
  font-size: 13px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.quality-issues {
  margin-top: 11px;
  padding: 10px 12px;
  border-radius: 11px;
  background: var(--red-soft);
  color: #9c3b2e;
  font-size: 12px;
}

.quality-issues strong {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.quality-issues ul {
  margin: 5px 0 0 18px;
  line-height: 1.7;
}

.muted-note {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  margin-top: 11px;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.7;
}

.muted-note .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--gold-deep);
}

.editor-card {
  padding: 20px;
  border-radius: var(--radius-xl);
  min-width: 0;
}

.editor-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.editor-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  flex-shrink: 0;
}

.editor-note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 13px;
  padding: 11px 12px;
  border-radius: 12px;
  font-size: 12px;
  line-height: 1.65;
}

.editor-note .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.editor-note strong {
  display: block;
  font-size: 12.5px;
}

.editor-note p {
  margin-top: 2px;
  opacity: 0.88;
  font-size: 11.5px;
}

.editor-note.is-warn {
  background: var(--gold-soft);
  color: #6f4a10;
  border: 1px solid rgba(177, 122, 44, 0.22);
}

.editor-note.is-review {
  background: var(--green-soft);
  color: var(--green-deep);
  border: 1px solid rgba(27, 77, 61, 0.16);
}

.editor-note.is-info {
  background: #eef4f1;
  color: var(--ink-soft);
  border: 1px solid var(--line);
}

.editor-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 12px;
}

.stat-pill {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  padding: 5px 9px;
  border-radius: 8px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--muted);
  font-size: 10.5px;
}

.stat-pill strong {
  color: var(--ink);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
}

.stat-pill.is-warn {
  background: var(--gold-soft);
  border-color: rgba(177, 122, 44, 0.22);
  color: var(--gold-deep);
}

.stat-pill.is-warn strong {
  color: var(--gold-deep);
}

.editor-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 12px;
}

.editor-tools .search-box {
  flex: 1 1 180px;
  min-width: 150px;
}

.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 36px;
  padding: 0 10px;
  border-radius: 10px;
  border: 1px solid var(--line-strong);
  background: #fffdf8;
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
  white-space: nowrap;
}

.filter-chip span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 17px;
  height: 17px;
  padding: 0 4px;
  border-radius: 6px;
  background: var(--surface-warm);
  font-size: 10px;
  font-weight: 600;
}

.filter-chip.active {
  border-color: var(--gold);
  background: var(--gold-soft);
  color: var(--gold-deep);
}

.filter-chip.active span {
  background: rgba(177, 122, 44, 0.16);
}

.line-count {
  color: var(--muted);
  font-size: 11px;
  white-space: nowrap;
}

.line-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
  max-height: min(62vh, 720px);
  overflow-y: auto;
  padding-right: 4px;
  scrollbar-width: thin;
}

.line-row {
  padding: 11px 12px;
  border-radius: 13px;
  border: 1px solid var(--line);
  background: #fffdf9;
  transition: border-color 0.18s ease, box-shadow 0.18s ease, background 0.18s ease;
}

.line-row.is-suspicious {
  border-left: 3px solid var(--gold);
  background: linear-gradient(90deg, rgba(247, 236, 215, 0.42), #fffdf9 34%);
}

.line-row.is-dirty {
  border-color: rgba(47, 109, 86, 0.42);
  box-shadow: 0 0 0 2px rgba(47, 109, 86, 0.08);
}

.line-row.is-reverted-original {
  border-left-color: var(--green-mint);
}

.line-row.is-active {
  border-color: rgba(27, 77, 61, 0.55);
  box-shadow: 0 0 0 2px rgba(27, 77, 61, 0.1);
}

.line-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 5px 8px;
}

.line-head-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}

.line-no {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 22px;
  padding: 0 5px;
  border-radius: 7px;
  background: var(--green-deep);
  color: #fffaf0;
  font-size: 10.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.line-label {
  color: var(--ink);
  font-size: 11.5px;
  font-weight: 600;
}

.line-flag {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px;
  border-radius: 6px;
  font-size: 10px;
  line-height: 1.5;
  white-space: nowrap;
}

.line-flag.is-warn {
  background: var(--gold-soft);
  color: var(--gold-deep);
}

.line-flag.is-blue {
  background: #e8f0f7;
  color: #2e5d85;
}

.line-flag.is-green {
  background: var(--green-soft);
  color: var(--green-deep);
}

.line-flag.is-gold {
  background: #fdf1d9;
  color: var(--gold-deep);
  border: 1px dashed rgba(177, 122, 44, 0.4);
}

.line-head-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 8px;
}

.mini-link {
  padding: 2px 1px;
  border: none;
  background: transparent;
  color: var(--green);
  font-size: 10.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
}

.mini-link:hover:not(:disabled) {
  text-decoration: underline;
}

.mini-link:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.locate-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

.locate-link.is-active {
  color: var(--gold-deep);
}

.auto-text {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-top: 8px;
  padding: 7px 9px;
  border-radius: 9px;
  background: var(--surface-soft);
}

.auto-label {
  flex-shrink: 0;
  padding-top: 1px;
  color: var(--faint);
  font-size: 10px;
  line-height: 1.6;
  white-space: nowrap;
}

.auto-text p {
  min-width: 0;
  margin: 0;
  color: var(--ink-soft);
  font-family: var(--font-serif);
  font-size: 13.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.susp-tokens {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}

.susp-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 2px;
  appearance: none;
  font-family: inherit;
  padding: 1px 6px;
  border-radius: 6px;
  border: none;
  background: var(--gold-soft);
  color: var(--gold-deep);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.6;
  border-bottom: 1px dashed rgba(177, 122, 44, 0.55);
  cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease, border-color 0.16s ease;
}

.susp-chip:hover,
.susp-chip.is-emphasized {
  background: #f2dfba;
  border-bottom-color: var(--gold-deep);
}

.susp-chip.is-selected {
  background: var(--gold-deep);
  color: #fffaf0;
  border-bottom-color: transparent;
  box-shadow: 0 0 0 2px rgba(133, 89, 24, 0.18);
}

.susp-chip small {
  font-size: 9.5px;
  font-weight: 400;
  opacity: 0.85;
}

.edit-line {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 7px;
}

.edit-label {
  flex-shrink: 0;
  width: 48px;
  color: var(--muted);
  font-size: 10.5px;
}

.edit-line input {
  flex: 1;
  min-width: 0;
  height: 36px;
  padding: 0 10px;
  border-radius: 9px;
  border: 1px solid var(--line-strong);
  background: #fffdf8;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 13.5px;
  outline: none;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}

.edit-line input:focus {
  border-color: var(--green);
  box-shadow: 0 0 0 3px rgba(27, 77, 61, 0.1);
  background: #fff;
}

.edit-line input:disabled {
  opacity: 0.65;
}

.line-detail-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--gold-deep);
  cursor: pointer;
  flex-shrink: 0;
}

.line-detail-toggle:hover {
  background: var(--gold-soft);
}

.line-detail {
  margin-top: 8px;
  padding: 9px 10px;
  border-radius: 10px;
  background: #faf6ec;
  border: 1px dashed rgba(177, 122, 44, 0.28);
  color: var(--ink-soft);
  font-size: 11.5px;
  line-height: 1.7;
}

.detail-block + .detail-block {
  margin-top: 7px;
  padding-top: 7px;
  border-top: 1px solid rgba(177, 122, 44, 0.16);
}

.detail-block strong {
  color: var(--ink);
  font-size: 11.5px;
}

.detail-block p {
  margin: 2px 0 0;
}

.detail-muted {
  color: var(--muted);
  margin: 0;
}

.susp-reason-list {
  list-style: none;
  margin: 5px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.susp-reason-list li {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 6px;
}

.reason-token {
  padding: 0 5px;
  border-radius: 5px;
  background: var(--gold-soft);
  color: var(--gold-deep);
  font-weight: 600;
}

.reason-pinyin {
  color: var(--muted);
  font-size: 10.5px;
}

.reason-label {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--green-soft);
  color: var(--green-deep);
  font-size: 10px;
}

.reason-text {
  flex: 1 1 140px;
  min-width: 120px;
  color: var(--ink-soft);
}

.lines-empty {
  margin-top: 12px;
  padding: 6px 0 2px;
}

.note-block {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.note-block textarea {
  min-height: 78px;
  resize: vertical;
}

.editor-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 14px;
  padding-top: 13px;
  border-top: 1px solid var(--line);
}

.save-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.5;
}

.save-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--green-mint);
  flex-shrink: 0;
}

.save-state.is-dirty {
  color: var(--gold-deep);
  font-weight: 500;
}

.save-state.is-dirty .save-dot {
  background: var(--gold);
  box-shadow: 0 0 0 3px rgba(177, 122, 44, 0.15);
}

@media (max-width: 1180px) {
  .detail-workspace {
    grid-template-columns: minmax(0, 1fr);
  }

  .viewer-col {
    position: static;
  }

  .line-list {
    max-height: none;
  }

  .viewer-stage {
    height: min(56vh, 480px);
  }
}

@media (max-width: 860px) {
  .detail-hero {
    padding: 18px;
  }

  .hero-actions {
    width: 100%;
  }

  .hero-actions .btn {
    flex: 1 1 140px;
  }

  .quality-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .rerun-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 640px) {
  .detail-hero {
    padding: 15px;
    border-radius: 18px;
  }

  .hero-title-row .page-title {
    font-size: 20px;
  }

  .hero-meta {
    gap: 5px 6px;
  }

  .meta-chip {
    font-size: 10.5px;
    padding: 4px 7px;
  }

  .viewer-card,
  .editor-card {
    padding: 14px;
    border-radius: 18px;
  }

  .viewer-stage {
    height: 320px;
    min-height: 220px;
  }

  .viewer-toolbar {
    align-items: flex-start;
  }

  .zoom-tools {
    margin-left: auto;
  }

  .media-tab {
    padding: 6px 8px;
    font-size: 10.5px;
  }

  .editor-actions {
    width: 100%;
  }

  .editor-head .editor-actions .btn {
    flex: 1 1 130px;
  }

  .editor-stats {
    gap: 4px;
  }

  .stat-pill {
    padding: 4px 7px;
    font-size: 10px;
  }

  .stat-pill strong {
    font-size: 11.5px;
  }

  .line-row {
    padding: 10px;
  }

  .line-head {
    align-items: flex-start;
  }

  .edit-label {
    width: 42px;
    font-size: 10px;
  }

  .edit-line input {
    font-size: 13px;
    height: 38px;
  }

  .editor-footer {
    align-items: stretch;
  }

  .editor-footer .editor-actions {
    width: 100%;
  }

  .editor-footer .editor-actions .btn {
    flex: 1 1 130px;
  }

  .quality-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
