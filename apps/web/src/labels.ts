import type { RecognitionStatus } from './types'
import { roleLabel } from './util'

export type BadgeTone = 'green' | 'gold' | 'blue' | 'red' | 'gray' | 'purple'

export function recognitionStatusLabel(status: RecognitionStatus | string): string {
  if (status === 'processing') return '处理中'
  if (status === 'completed') return '已完成'
  if (status === 'failed') return '失败'
  return String(status)
}

export function recognitionStatusTone(status: RecognitionStatus | string): BadgeTone {
  if (status === 'processing') return 'gold'
  if (status === 'completed') return 'green'
  if (status === 'failed') return 'red'
  return 'gray'
}

export function tokenKindLabel(kind: string): string {
  switch (kind) {
    case 'syllable':
      return '音节'
    case 'letter':
      return '字母'
    case 'number':
      return '数字'
    case 'punctuation':
      return '标点'
    case 'tone':
      return '声调'
    default:
      return '未知'
  }
}

export function tokenKindTone(kind: string): BadgeTone {
  switch (kind) {
    case 'syllable':
      return 'green'
    case 'letter':
      return 'blue'
    case 'number':
      return 'gold'
    case 'punctuation':
      return 'purple'
    case 'tone':
      return 'gray'
    default:
      return 'gray'
  }
}

export function roleLabelOf(role: string): string {
  return roleLabel(role)
}

export { roleLabel }
