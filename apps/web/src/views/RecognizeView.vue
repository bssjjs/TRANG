<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import AppIcon from '../components/AppIcon.vue'
import RecognitionResult from '../components/RecognitionResult.vue'
import { navigate } from '../router'
import { toast } from '../ui'
import { formatBytes } from '../util'
import type { RecognitionRecord } from '../types'

const MAX_FILE_SIZE = 20 * 1024 * 1024

const fileInput = ref<HTMLInputElement | null>(null)
const selectedFile = ref<File | null>(null)
const previewUrl = ref('')
const dragging = ref(false)
const uploading = ref(false)
const uploadError = ref('')
const uploadHint = ref('')
const title = ref('')
const record = ref<RecognitionRecord | null>(null)
const showUploader = ref(true)
const refreshing = ref(false)

const selectedSize = computed(() =>
  selectedFile.value ? formatBytes(selectedFile.value.size) : '',
)

function revokePreview(): void {
  if (previewUrl.value && typeof URL.revokeObjectURL === 'function') {
    URL.revokeObjectURL(previewUrl.value)
  }
  previewUrl.value = ''
}

function setFile(file: File): void {
  uploadError.value = ''
  uploadHint.value = ''
  if (!file.type || !file.type.startsWith('image/')) {
    uploadError.value = '仅支持上传图片文件（JPG、PNG、BMP、WebP 等）。'
    return
  }
  if (file.size > MAX_FILE_SIZE) {
    uploadError.value = `图片大小 ${formatBytes(file.size)} 超过 20MB 上限，请压缩或裁剪后重新上传。`
    return
  }
  if (file.size === 0) {
    uploadError.value = '所选图片为空文件，请重新选择。'
    return
  }
  revokePreview()
  selectedFile.value = file
  if (typeof URL.createObjectURL === 'function') {
    previewUrl.value = URL.createObjectURL(file)
  }
}

function openPicker(): void {
  fileInput.value?.click()
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (file) setFile(file)
  input.value = ''
}

function onDragOver(): void {
  dragging.value = true
}

function onDragLeave(): void {
  dragging.value = false
}

function onDrop(event: DragEvent): void {
  dragging.value = false
  const file = event.dataTransfer?.files?.[0]
  if (file) setFile(file)
}

function clearSelection(): void {
  revokePreview()
  selectedFile.value = null
  uploadError.value = ''
  uploadHint.value = ''
}

async function submit(): Promise<void> {
  if (uploading.value) return
  if (!selectedFile.value) {
    uploadError.value = '请先选择或拍摄一张盲文图片。'
    return
  }
  uploading.value = true
  uploadError.value = ''
  uploadHint.value = ''
  try {
    const form = new FormData()
    form.append('file', selectedFile.value)
    const trimmedTitle = title.value.trim()
    if (trimmedTitle) form.append('title', trimmedTitle)
    const created = await api.post<RecognitionRecord>('/recognitions', form)
    record.value = created
    showUploader.value = false
    clearSelection()
    title.value = ''
    if (created.status === 'failed') {
      toast('识别已完成但处理失败，请查看错误信息', 'error')
    } else {
      toast('识别完成，已载入识别记录')
    }
  } catch (error) {
    uploadError.value = errorMessage(error)
    uploadHint.value = errorHint(error)
  } finally {
    uploading.value = false
  }
}

async function refreshRecord(): Promise<void> {
  if (!record.value || refreshing.value) return
  refreshing.value = true
  try {
    record.value = await api.get<RecognitionRecord>(`/recognitions/${record.value.id}`)
    toast('已刷新识别记录')
  } catch (error) {
    toast(errorMessage(error), 'error')
  } finally {
    refreshing.value = false
  }
}

function onUpdated(updated: RecognitionRecord): void {
  record.value = updated
}

function onDeleted(): void {
  record.value = null
  showUploader.value = true
  uploadHint.value = '记录已删除，可继续上传新的盲文图片。'
}

function openUploader(): void {
  showUploader.value = true
}

onBeforeUnmount(revokePreview)
</script>

<template>
  <div class="recognize-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">BRAILLE RECOGNITION</p>
        <h1 class="page-title">盲文凸点定位与常用字符识别</h1>
        <p class="page-sub">
          上传或拍摄盲文图片，系统定位凸点与盲符格并给出拼音、数字与标点结果；常用字由人工点选确认，不自动确定整句汉字。
        </p>
      </div>
      <div class="head-actions">
        <button
          v-if="record && !showUploader"
          type="button"
          class="btn btn-ghost"
          @click="openUploader"
        >
          <AppIcon name="upload" :size="16" />
          上传新图片
        </button>
        <button type="button" class="btn btn-ghost" @click="navigate('/history')">
          <AppIcon name="clock" :size="16" />
          历史记录
        </button>
      </div>
    </header>

    <section v-if="showUploader || !record" class="card card-pad upload-card">
      <div class="upload-head">
        <div>
          <h2 class="section-title">上传盲文图片</h2>
          <p class="section-sub">
            支持拖拽、点击选择，也支持手机直接拍照或从相册选择；单张图片大小不超过 20MB。
          </p>
        </div>
        <button
          v-if="record"
          type="button"
          class="btn btn-sm btn-ghost"
          @click="showUploader = false"
        >
          收起
        </button>
      </div>

      <div
        v-if="!selectedFile"
        class="dropzone"
        :class="{ 'is-dragging': dragging }"
        data-testid="dropzone"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="onDragLeave"
        @drop.prevent="onDrop"
      >
        <input
          ref="fileInput"
          class="sr-only"
          type="file"
          accept="image/*"
          capture="environment"
          aria-label="选择或拍摄盲文图片"
          data-testid="file-input"
          @change="onFileChange"
        />
        <div class="dropzone-inner">
          <span class="dropzone-icon">
            <AppIcon name="camera" :size="30" />
          </span>
          <h3>把盲文图片拖到这里，或点击选择 / 拍照</h3>
          <p>支持 JPG、PNG、BMP、WebP 等常见格式，单张不超过 20MB；请尽量正对纸面、光线均匀、四周留出边缘。</p>
          <div class="dropzone-actions">
            <button type="button" class="btn btn-primary" @click="openPicker">
              <AppIcon name="image" :size="17" />
              选择图片 / 拍照
            </button>
          </div>
        </div>
        <div v-if="dragging" class="drop-overlay" aria-hidden="true">
          松开鼠标，立即载入图片
        </div>
      </div>

      <div v-else class="selected-panel">
        <div class="selected-preview">
          <img v-if="previewUrl" :src="previewUrl" alt="待识别图片预览" />
          <div v-else class="preview-placeholder">
            <AppIcon name="image" :size="26" />
            <span>已选择图片</span>
          </div>
        </div>
        <div class="selected-info">
          <p class="eyebrow">READY TO RECOGNIZE</p>
          <h3 class="selected-name">{{ selectedFile.name }}</h3>
          <p class="selected-meta">
            大小：{{ selectedSize }} · 类型：{{ selectedFile.type || '未知' }}
          </p>
          <div class="field">
            <label class="field-label" for="recognize-title">标题（可选）</label>
            <input
              id="recognize-title"
              v-model="title"
              class="input"
              type="text"
              maxlength="120"
              placeholder="例如：三年级第一课 盲文练习"
            />
            <p class="field-hint">用于在历史记录中辨认这张图片，留空时由系统自动命名。</p>
          </div>
          <div class="selected-actions">
            <button
              type="button"
              class="btn btn-primary"
              data-action="submit-recognition"
              :disabled="uploading"
              @click="submit"
            >
              <span v-if="uploading" class="spinner spinner-sm"></span>
              <AppIcon v-else name="scan" :size="17" />
              {{ uploading ? '正在识别…' : '开始识别' }}
            </button>
            <button type="button" class="btn btn-ghost" :disabled="uploading" @click="openPicker">
              更换图片
            </button>
            <button type="button" class="btn btn-ghost" :disabled="uploading" @click="clearSelection">
              取消选择
            </button>
          </div>
        </div>
      </div>

      <div v-if="uploadError" class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ uploadError }}</strong>
          <p v-if="uploadHint">{{ uploadHint }}</p>
        </div>
      </div>
    </section>

    <section v-if="record && record.status === 'processing'" class="form-alert form-alert-info processing-alert">
      <AppIcon name="clock" :size="18" />
      <div>
        <strong>该识别记录仍在处理中，当前展示的可能不是最终结果。</strong>
        <p>稍后可刷新查看最新状态。</p>
      </div>
      <button type="button" class="btn btn-sm btn-ghost" :disabled="refreshing" @click="refreshRecord">
        <span v-if="refreshing" class="spinner spinner-sm"></span>
        刷新状态
      </button>
    </section>

    <RecognitionResult
      v-if="record"
      :record="record"
      @updated="onUpdated"
      @deleted="onDeleted"
    />
  </div>
</template>

<style scoped>
.recognize-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.upload-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.dropzone {
  position: relative;
  margin-top: 14px;
  border: 1.5px dashed var(--line-strong);
  border-radius: 18px;
  background:
    radial-gradient(circle at 12% 18%, rgba(27, 77, 61, 0.07), transparent 46%),
    var(--surface-soft);
  transition:
    border-color 0.16s ease,
    background 0.16s ease;
}

.dropzone.is-dragging {
  border-color: var(--green);
  background: var(--green-soft);
}

.dropzone-inner {
  padding: 34px 22px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 10px;
}

.dropzone-icon {
  width: 64px;
  height: 64px;
  border-radius: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--surface);
  border: 1px solid var(--line);
  color: var(--green);
  box-shadow: var(--shadow-sm);
}

.dropzone-inner h3 {
  margin: 4px 0 0;
  font-family: var(--font-serif);
  font-size: 19px;
  color: var(--ink);
}

.dropzone-inner p {
  margin: 0;
  max-width: 560px;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.8;
}

.dropzone-actions {
  margin-top: 8px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: center;
}

.drop-overlay {
  position: absolute;
  inset: 0;
  border-radius: 18px;
  background: rgba(27, 77, 61, 0.9);
  color: #fffdf8;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-serif);
  font-size: 18px;
  font-weight: 600;
  pointer-events: none;
}

.selected-panel {
  margin-top: 14px;
  display: grid;
  grid-template-columns: minmax(0, 300px) minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}

.selected-preview {
  border-radius: 16px;
  overflow: hidden;
  border: 1px solid var(--line);
  background: #14231d;
  aspect-ratio: 4 / 3;
  display: flex;
  align-items: center;
  justify-content: center;
}

.selected-preview img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.preview-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  color: rgba(255, 253, 248, 0.75);
  font-size: 12.5px;
}

.selected-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.selected-name {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 19px;
  color: var(--ink);
  word-break: break-all;
}

.selected-meta {
  margin: 0;
  color: var(--muted);
  font-size: 12.5px;
}

.selected-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 4px;
}

.upload-card .form-alert {
  margin-top: 14px;
  margin-bottom: 0;
}

.processing-alert {
  margin: 0;
  align-items: center;
}

@media (max-width: 760px) {
  .selected-panel {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
