<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { api, errorHint, errorMessage } from '../api'
import AppIcon from '../components/AppIcon.vue'
import RecognitionResult from '../components/RecognitionResult.vue'
import { navigate, recognitionPath } from '../router'
import { toast } from '../ui'
import type { RecognitionRecord } from '../types'

const props = defineProps<{ id: string | number }>()

const record = ref<RecognitionRecord | null>(null)
const loading = ref(false)
const loadError = ref('')
const loadHint = ref('')

async function load(): Promise<void> {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  loadHint.value = ''
  try {
    record.value = await api.get<RecognitionRecord>(`/recognitions/${props.id}`)
  } catch (error) {
    record.value = null
    loadError.value = errorMessage(error)
    loadHint.value = errorHint(error)
  } finally {
    loading.value = false
  }
}

function onUpdated(updated: RecognitionRecord): void {
  record.value = updated
  if (String(updated.id) !== String(props.id)) {
    toast('已切换到重新识别生成的新记录')
    navigate(recognitionPath(updated.id), {}, { replace: true })
  }
}

function onDeleted(): void {
  record.value = null
  toast('识别记录已删除')
  navigate('/history')
}

watch(
  () => props.id,
  () => {
    record.value = null
    void load()
  },
)

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="detail-page">
    <header class="page-head detail-head">
      <div>
        <p class="eyebrow">RECOGNITION DETAIL</p>
        <h1 class="page-title">识别记录详情</h1>
        <p class="page-sub">
          查看并校对识别结果、核对疑似漏检提醒，或重新识别与导出文档。
        </p>
      </div>
      <div class="head-actions">
        <button type="button" class="btn btn-ghost" @click="navigate('/history')">
          <AppIcon name="back" :size="16" />
          返回历史记录
        </button>
        <button type="button" class="btn btn-ghost" @click="navigate('/')">
          <AppIcon name="upload" :size="16" />
          上传新图片
        </button>
      </div>
    </header>

    <section v-if="loading && !record" class="card card-pad detail-state" role="status">
      <span class="spinner"></span>
      <p>正在加载识别记录 #{{ props.id }}…</p>
    </section>

    <div v-else-if="loadError" class="detail-error">
      <div class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <div>
          <strong>{{ loadError }}</strong>
          <p v-if="loadHint">{{ loadHint }}</p>
        </div>
      </div>
      <div class="error-actions">
        <button type="button" class="btn btn-primary" :disabled="loading" @click="load">
          <AppIcon name="refresh" :size="16" />
          重试
        </button>
        <button type="button" class="btn btn-ghost" @click="navigate('/history')">
          <AppIcon name="back" :size="16" />
          返回历史记录
        </button>
      </div>
    </div>

    <RecognitionResult
      v-else-if="record"
      :record="record"
      @updated="onUpdated"
      @deleted="onDeleted"
    />
  </div>
</template>

<style scoped>
.detail-page {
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

.detail-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 56px 22px;
  color: var(--muted);
  font-size: 13px;
}

.detail-state p {
  margin: 0;
}

.detail-error {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.detail-error .form-alert {
  margin: 0;
}

.error-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
</style>
