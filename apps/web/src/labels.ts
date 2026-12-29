import type { GradingStatus, RecognitionStatus, ReviewStatus } from './types'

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

export function reviewStatusLabel(status: ReviewStatus | string): string {
  return status === 'reviewed' ? '已人工校对' : '待人工校对'
}

export function reviewStatusTone(status: ReviewStatus | string): BadgeTone {
  return status === 'reviewed' ? 'green' : 'gold'
}

export function gradingStatusLabel(status: GradingStatus | string): string {
  if (status === 'graded') return '已批改'
  if (status === 'in_progress') return '批改中'
  if (status === 'ungraded') return '未批改'
  return String(status)
}

export function gradingStatusTone(status: GradingStatus | string): BadgeTone {
  if (status === 'graded') return 'green'
  if (status === 'in_progress') return 'blue'
  return 'gray'
}

export function gradeTone(grade: string | null | undefined): BadgeTone {
  if (grade === '优秀') return 'green'
  if (grade === '良好') return 'blue'
  if (grade === '合格') return 'gold'
  if (grade === '待改进') return 'red'
  return 'gray'
}

export function roleLabel(role: string): string {
  if (role === 'admin') return '管理员'
  if (role === 'teacher') return '教师'
  return role
}

export const MEDIA_KINDS = ['original', 'annotated', 'enhanced', 'binary'] as const
export type MediaKind = (typeof MEDIA_KINDS)[number]

export const MEDIA_LABELS: Record<MediaKind, string> = {
  original: '原图',
  annotated: '检测标注图',
  enhanced: '增强图',
  binary: '二值图',
}

export const ERROR_SOURCE_LABELS: Record<string, string> = {
  system: '系统识别问题',
  student: '学生书写问题',
  other: '其他',
}
