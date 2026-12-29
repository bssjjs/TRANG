import { reactive } from 'vue'

export type ToastTone = 'success' | 'error' | 'info' | 'warning'

export interface ToastItem {
  id: number
  message: string
  tone: ToastTone
}

export const toasts = reactive<ToastItem[]>([])

let nextToastId = 1

export function toast(message: string, tone: ToastTone = 'success', duration = 3200): number {
  const id = nextToastId++
  toasts.push({ id, message, tone })
  if (toasts.length > 4) toasts.shift()
  window.setTimeout(() => dismissToast(id), duration)
  return id
}

export function dismissToast(id: number): void {
  const index = toasts.findIndex((item) => item.id === id)
  if (index >= 0) toasts.splice(index, 1)
}
