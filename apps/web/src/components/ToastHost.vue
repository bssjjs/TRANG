<script setup lang="ts">
import { dismissToast, toasts } from '../ui'
import AppIcon from './AppIcon.vue'
</script>

<template>
  <div class="toast-host" aria-live="polite">
    <TransitionGroup name="toast">
      <button
        v-for="item in toasts"
        :key="item.id"
        type="button"
        class="toast-item"
        :class="`toast-${item.tone}`"
        @click="dismissToast(item.id)"
      >
        <AppIcon :name="item.tone === 'success' ? 'check' : item.tone === 'error' ? 'alert' : 'info'" :size="17" />
        <span>{{ item.message }}</span>
      </button>
    </TransitionGroup>
  </div>
</template>
