<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { api, errorMessage } from '../api'
import AppIcon from './AppIcon.vue'

const props = withDefaults(
  defineProps<{
    src: string | null | undefined
    alt?: string
    contain?: boolean
  }>(),
  { alt: '识别图片', contain: true },
)

const emit = defineEmits<{
  load: [size: { naturalWidth: number; naturalHeight: number }]
}>()

const url = ref('')
const loading = ref(false)
const failed = ref(false)
const message = ref('')
let objectUrl = ''
let requestSeq = 0
let attempt = 0

function revoke() {
  if (objectUrl) {
    URL.revokeObjectURL(objectUrl)
    objectUrl = ''
  }
}

function handleLoad(event: Event) {
  const image = event.target as HTMLImageElement
  emit('load', { naturalWidth: image.naturalWidth, naturalHeight: image.naturalHeight })
}

function handleImageError() {
  failed.value = true
  message.value = '图片数据无法显示，请重试'
  revoke()
  url.value = ''
}

async function load() {
  const seq = ++requestSeq
  revoke()
  url.value = ''
  failed.value = false
  message.value = ''
  const src = props.src
  if (!src) {
    loading.value = false
    return
  }
  // 重试时追加时间无关的递增参数，确保浏览器真正重新发起请求而不是复用失败缓存。
  const requestPath =
    attempt > 0 ? `${src}${src.includes('?') ? '&' : '?'}_retry=${attempt}` : src
  loading.value = true
  try {
    const blob = await api.blob(requestPath)
    if (seq !== requestSeq) return
    objectUrl = URL.createObjectURL(blob)
    url.value = objectUrl
  } catch (error) {
    if (seq !== requestSeq) return
    failed.value = true
    message.value = errorMessage(error)
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function retry() {
  if (loading.value) return
  attempt += 1
  void load()
}

watch(
  () => props.src,
  () => {
    attempt = 0
    void load()
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  requestSeq += 1
  revoke()
})
</script>

<template>
  <div class="auth-image" :class="{ 'is-contain': contain }">
    <div v-if="loading" class="auth-image-state">
      <span class="spinner spinner-light" aria-hidden="true"></span>
      <span>正在加载图片…</span>
    </div>
    <div v-else-if="failed" class="auth-image-state is-error" role="alert">
      <AppIcon name="image" :size="26" />
      <span>图片加载失败</span>
      <span v-if="message" class="auth-image-detail">{{ message }}</span>
      <button type="button" class="btn btn-sm btn-soft auth-image-retry" @click.stop="retry">
        <AppIcon name="refresh" :size="14" />
        重试
      </button>
    </div>
    <div v-else-if="!url" class="auth-image-state">
      <AppIcon name="image" :size="26" />
      <span>暂无图片</span>
    </div>
    <img v-else :src="url" :alt="alt" @load="handleLoad" @error="handleImageError" />
  </div>
</template>

<style scoped>
.auth-image-detail {
  max-width: 100%;
  font-size: 11.5px;
  line-height: 1.5;
  word-break: break-word;
}

.auth-image-retry {
  margin-top: 2px;
}
</style>
