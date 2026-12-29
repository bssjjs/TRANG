<script setup lang="ts">
import Modal from './Modal.vue'

withDefaults(
  defineProps<{
    open: boolean
    title: string
    message: string
    confirmText?: string
    tone?: 'primary' | 'danger'
    busy?: boolean
  }>(),
  { confirmText: '确认', tone: 'danger', busy: false },
)

const emit = defineEmits<{ close: []; confirm: [] }>()
</script>

<template>
  <Modal :open="open" :title="title" width="440px" @close="emit('close')">
    <p class="confirm-message">{{ message }}</p>
    <template #footer>
      <button class="btn btn-ghost" type="button" :disabled="busy" @click="emit('close')">取消</button>
      <button
        class="btn"
        :class="tone === 'danger' ? 'btn-danger' : 'btn-primary'"
        type="button"
        :disabled="busy"
        @click="emit('confirm')"
      >
        <span v-if="busy" class="spinner spinner-sm"></span>
        {{ confirmText }}
      </button>
    </template>
  </Modal>
</template>
