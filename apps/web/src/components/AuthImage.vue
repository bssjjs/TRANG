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

async function load() {
  const seq = ++requestSeq
  revoke()
  url.value = ''
  failed.value = false
  message.value = ''
  if (!props.src) {
    loading.value = false
    return
  }
  loading.value = true
  try {
    const blob = await api.blob(props.src)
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

watch(() => props.src, load, { immediate: true })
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
    <div v-else-if="failed" class="auth-image-state is-error">
      <AppIcon name="image" :size="26" />
      <span>{{ message || '图片不可用' }}</span>
    </div>
    <div v-else-if="!url" class="auth-image-state">
      <AppIcon name="image" :size="26" />
      <span>暂无图片</span>
    </div>
    <img v-else :src="url" :alt="alt" @load="handleLoad" />
  </div>
</template>
