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

export interface Page<T> {
  items: T[]
  total: number
  limit?: number
  offset?: number
}

export type RecognitionStatus = 'processing' | 'completed' | 'failed'
export type TokenKind = 'syllable' | 'letter' | 'number' | 'punctuation' | 'tone' | 'unknown'

export interface TokenCandidate {
  char: string
  score?: number | null
  [key: string]: unknown
}

export interface RecognitionToken {
  index?: number
  kind: TokenKind | string
  label?: string
  line?: number
  cells?: number[]
  pinyin?: string | null
  tone?: number | null
  text?: string | null
  selected_char?: string | null
  suspicious?: boolean
  confidence?: number | null
  reasons?: string[]
  /** 实际接口通常返回 `[{char: "的"}]`，同时兼容纯字符串数组。 */
  candidates?: Array<TokenCandidate | string> | null
  [key: string]: unknown
}

export interface RecognitionQuality {
  ok?: boolean
  issues?: string[]
  framing_issues?: string[]
  skew_angle_deg?: number | null
  deskew_applied_deg?: number | null
  width?: number | null
  height?: number | null
  [key: string]: unknown
}

export interface RecognitionSlot {
  slot: number
  present?: boolean
  status?: string
  confidence?: number | null
  sources?: string[]
  [key: string]: unknown
}

export interface RecognitionCell {
  line?: number
  column?: number
  cell_index?: number
  label?: string
  mask?: number
  confidence?: number | null
  status?: string
  suspicious?: boolean
  /** 后端当前字段为 `suspected_slots`，接口约定里也可能叫 `suspected_missing_slots`。 */
  suspected_slots?: number[]
  suspected_missing_slots?: number[]
  suspicion_sources?: Record<string, string> | string[]
  reasons?: string[]
  slots?: RecognitionSlot[]
  [key: string]: unknown
}

export interface RecognitionLine {
  line?: number
  suspicious_missing?: Array<number | string>
  [key: string]: unknown
}

export interface RecognitionStats {
  dot_count?: number
  cell_count?: number
  line_count?: number
  suspected_missing_slots?: number
  suspected_missing_cells?: number
  outliers?: number
  low_confidence_dots?: number
  duplicate_dots?: number
  [key: string]: unknown
}

export interface RecognitionDot {
  index?: number
  x?: number
  y?: number
  box?: number[]
  confidence?: number | null
  source?: string
  status?: string
  line?: number
  column?: number
  cell_index?: number
  slot?: number
  [key: string]: unknown
}

export interface RecognitionPreprocess {
  width?: number
  height?: number
  skew_angle_deg?: number | null
  deskew_applied?: boolean
  [key: string]: unknown
}

export interface RecognitionDetection {
  candidate_count?: number
  detected_count?: number
  confidence_threshold?: number
  engine?: string
  [key: string]: unknown
}

export interface RecognitionResult {
  tokens?: RecognitionToken[]
  lines?: RecognitionLine[]
  cells?: RecognitionCell[]
  dots?: RecognitionDot[]
  preprocess?: RecognitionPreprocess
  detection?: RecognitionDetection
  stats?: RecognitionStats
  pinyin?: string
  text?: string
  decode_error?: string
  [key: string]: unknown
}

export interface RecognitionRecord {
  id: number
  user_id?: number
  title: string
  original_filename?: string
  status: RecognitionStatus | string
  proofread?: boolean
  review_status?: string
  dot_count?: number
  cell_count?: number
  line_count?: number
  suspected_count?: number
  warning_count?: number
  pinyin?: string
  text?: string
  image_url?: string | null
  annotated_url?: string | null
  preprocessed_url?: string | null
  preprocessed_path?: string | null
  image_path?: string | null
  annotated_path?: string | null
  quality?: RecognitionQuality | null
  result?: RecognitionResult | null
  error_message?: string | null
  created_at?: string
  updated_at?: string | null
  proofread_at?: string | null
  conf_threshold?: number | null
  iou_threshold?: number | null
  max_detections?: number | null
  row_pitch?: number | null
  col_pitch?: number | null
  [key: string]: unknown
}

export interface RecognitionListPayload {
  items: RecognitionRecord[]
  total: number
  limit: number
  offset: number
}

export interface TokenEdit {
  index: number
  pinyin?: string
  text?: string
  selected_char?: string
}

export interface RecognitionUpdatePayload {
  token_edits: TokenEdit[]
  title?: string
  mark_proofread?: boolean
}

export interface ModelInfo {
  model_name?: string
  model_ready?: boolean
  engine?: string
  classes?: string[] | string
  metrics?: {
    val?: unknown
    test?: unknown
    traditional?: unknown
    [key: string]: unknown
  }
  training?: unknown
  notes?: string
  card_error?: string | null
  dataset?: string
  model?: string
  model_dir?: string
  onnx_ready?: boolean
  weights_ready?: boolean
  input_size?: number
  task?: string
  [key: string]: unknown
}

export interface SettingSchemaItem {
  key: string
  label: string
  description: string
  value: number
  default: number
  min: number
  max: number
  type: 'float' | 'int' | string
}

export interface SettingsPayload {
  settings: Record<string, number>
  schema: SettingSchemaItem[]
}

export interface OperationLog {
  id: number
  actor_id?: number | null
  actor_username?: string
  actor_role?: string
  action: string
  target_type?: string
  target_id?: string | number
  detail?: string
  ip?: string
  created_at?: string
}

export interface OperationLogList {
  items: OperationLog[]
  total: number
  limit: number
  offset: number
}

export interface ResetResult {
  reset?: boolean
  cleared_recognitions?: number
  removed_record_dirs?: number
  settings?: Record<string, number>
  examples_created?: number
  [key: string]: unknown
}
