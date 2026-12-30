export type Role = 'admin' | 'teacher'

export interface User {
  id: number
  username: string
  display_name: string
  role: Role
  is_active: boolean
  must_change_password: boolean
  created_at: string
  last_login_at?: string | null
}

export interface Student {
  id: number
  name: string
  class_name: string
  student_no: string
  note?: string
  created_at?: string
  updated_at?: string
}

export interface Page<T> {
  items: T[]
  total: number
  limit?: number
  offset?: number
}

export interface TextbookEntry {
  cell?: string
  label?: string
  braille?: string
  pinyin?: string
  text?: string
  note?: string
}

export interface Textbook {
  id: number
  title: string
  description: string
  source?: string
  content: string
  is_builtin: boolean
  is_active: boolean
  created_by?: number | null
  created_at?: string
  updated_at?: string
  favorite?: boolean
}

export interface ReferenceEntry {
  code: string
  mask: number
  dots: string
  category: string
  meaning: string
  status: string
  note: string
  auto_transcribe: boolean
}

export interface ReferencePayload {
  items: ReferenceEntry[]
  total: number
}

export type RecognitionStatus = 'processing' | 'completed' | 'failed'
export type ReviewStatus = 'auto' | 'reviewed'

export interface RecognitionStudent {
  id: number
  name: string
  class_name: string
}

export type RecognitionBox = [number, number, number, number]

export interface RecognitionCellBox {
  cell: number
  label: string
  confidence: number | null
  box: RecognitionBox
}

export interface SuspiciousToken {
  text: string
  pinyin?: string | null
  labels: string[]
  reasons: string[]
  cells?: number[]
  char_start?: number
  char_end?: number
  box?: RecognitionBox | null
  cell_boxes?: RecognitionCellBox[]
}

export interface RecognitionLine {
  line: number
  text: string
  original: string
  suspicious: boolean
  suspicious_tokens: SuspiciousToken[]
  changed: boolean
  boxes: RecognitionCellBox[]
  line_box: RecognitionBox | null
}

export interface RecognitionStats {
  line_count: number
  suspicious_lines: number
  suspicious_tokens: number
  changed_lines: number
  char_count: number
}

export interface RecognitionSummary {
  id: number
  title: string
  original_filename: string
  status: RecognitionStatus
  review_status: ReviewStatus
  student: RecognitionStudent | null
  threshold: number
  use_textbook: boolean
  textbook_id: number | null
  summary: RecognitionStats
  images: {
    original: string | null
    annotated: string | null
  }
  error_message?: string | null
  created_at: string
  updated_at?: string
}

export interface RecognitionDetail extends Omit<RecognitionSummary, 'images'> {
  original_filename: string
  note: string
  error_message: string | null
  width?: number | null
  height?: number | null
  quality: Record<string, unknown>
  runs: {
    preprocess?: string | null
    infer?: string | null
    transcribe?: string | null
    proofread?: string | null
    reviewed?: string | null
  }
  images: {
    original: string | null
    annotated: string | null
    enhanced: string | null
    binary: string | null
  }
  lines: RecognitionLine[]
  summary: RecognitionStats
  created_by: { id: number; display_name: string }
  created_at: string
  updated_at: string
}

export interface RecognitionListPayload {
  items: RecognitionSummary[]
  total: number
  limit: number
  offset: number
}

export interface ModelInfo {
  model: string
  dataset?: string
  model_dir?: string
  num_classes?: number
  created_at?: string
  source_run?: string
  aliases?: string[]
  note?: string
  threshold: {
    selected?: number | string | null
    effective: number | string | null
    override?: number | null
    is_overridden?: boolean
    criterion?: string
    iou?: number
    selected_metrics?: Record<string, number | null>
    fallback?: unknown
  }
  val?: {
    metrics?: Record<string, number | null>
    source?: string
    [key: string]: unknown
  }
  test?: {
    run_id?: string | null
    evaluated_at?: string | null
    threshold?: number | null
    iou_threshold?: number | null
    nms_iou?: number | null
    metrics?: Record<string, number | null>
    overall?: Record<string, number | null>
    predictions?: number | null
    note?: string
    [key: string]: unknown
  } | null
  onnx?: { path?: string | null; input?: unknown; opset?: number | null }
  classes?: string[]
  [key: string]: unknown
}

export type GradingStatus = 'ungraded' | 'in_progress' | 'graded'

export interface Grading {
  grading_status: GradingStatus
  grade: string | null
  score: number | null
  comment: string
  graded_by?: { id: number; display_name: string } | null
  graded_at?: string | null
}

export interface ErrorTypeGroup {
  code: string
  label: string
}

export interface ErrorMeta {
  error_type_groups: Record<string, ErrorTypeGroup[]>
  grades: string[]
  grading_statuses: GradingStatus[]
  [key: string]: unknown
}

export interface GradingError {
  id: number
  assignment_id: number
  recognition_id?: number | null
  recognition_title?: string | null
  page_id?: number | null
  line_no?: number | null
  error_type: string
  error_label: string
  category: string
  expected: string
  actual: string
  note?: string
  created_by?: number | null
  updated_by?: number | null
  created_at?: string
  updated_at?: string
}

export interface AssignmentStudent {
  id: number
  name: string
  class_name: string
  student_no?: string
}

export interface AssignmentPage {
  id: number
  page_id?: number | null
  position?: number
  title?: string
  original_filename?: string
  recognition_id?: number
  status?: string
  review_status?: string
  student_mismatch?: boolean
  student?: { id: number; name: string; class_name: string } | null
  images?: { original: string | null; annotated: string | null }
  summary?: { line_count?: number; suspicious_lines?: number; changed_lines?: number; [key: string]: unknown }
  lines?: RecognitionLine[]
  [key: string]: unknown
}

export interface AssignmentSummary {
  id: number
  title: string
  student: AssignmentStudent
  assigned_date: string
  due_date: string | null
  note?: string
  page_count: number
  error_count?: number
  grading: Grading
  summary?: {
    page_count?: number
    reviewed_pages?: number
    error_count?: number
    system_errors?: number
    student_errors?: number
    error_counts_by_type?: Record<string, number>
  }
  created_by?: number | { id: number; display_name: string } | null
  created_at: string
  updated_at?: string
  [key: string]: unknown
}

export interface AssignmentDetail extends AssignmentSummary {
  pages: AssignmentPage[]
  errors: GradingError[]
  summary: {
    page_count: number
    reviewed_pages?: number
    error_count: number
    system_errors?: number
    student_errors?: number
    error_counts_by_type?: Record<string, number>
  }
}

export interface ExportFile {
  format: string
  filename: string
  size: number
  mime?: string
  path?: string
  download_url?: string
}

export interface ExportRecord {
  id: number
  assignment_id?: number
  kind?: string
  formats?: string[]
  files: ExportFile[]
  created_by?: { id: number; display_name: string } | number | null
  created_at?: string
  [key: string]: unknown
}

export interface StatisticsSummary {
  assignment_count: number
  graded_count: number
  average_score: number | null
  page_count: number
  reviewed_page_count: number
  student_count?: number
  error_count?: number
  [key: string]: number | string | null | undefined
}

export interface Statistics {
  filters?: Record<string, unknown>
  summary: StatisticsSummary
  error_types: { code: string; label: string; category?: string; count: number }[]
  by_class: {
    class_name: string
    assignment_count: number
    graded_count: number
    average_score: number | null
    error_count: number
    system_errors: number
    student_errors: number
  }[]
  by_student: {
    student_id: number
    name: string
    class_name: string
    assignment_count: number
    graded_count: number
    average_score: number | null
    error_count: number
    system_errors: number
    student_errors: number
  }[]
  assignments: {
    id: number
    title: string
    student: AssignmentStudent
    assigned_date: string
    due_date: string | null
    page_count: number
    reviewed_pages: number
    error_count: number
    grade: string | null
    score: number | null
    grading_status: GradingStatus
    graded_at: string | null
  }[]
}

export interface UploadErrorDetail {
  quality?: Record<string, unknown>
}

export interface QualityReport {
  ok?: boolean
  issues?: string[]
  metrics?: Record<string, number | string | null>
  [key: string]: unknown
}
