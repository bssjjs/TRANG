export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = value.length <= 10 ? new Date(`${value}T00:00:00`) : new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function todayString(): string {
  const date = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function formatThreshold(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed)) return '—'
  return String(Number(parsed.toFixed(4)))
}

interface ParsedScoreDecimal {
  negative: boolean
  digits: string
  fractionLength: number
  exponent: number
}

function parseScoreDecimal(value: unknown): ParsedScoreDecimal | null {
  let text: string
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null
    text = String(value)
  } else if (typeof value === 'string') {
    text = value.trim()
    if (text === '' || !Number.isFinite(Number(text))) return null
  } else {
    return null
  }
  const match = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(text)
  if (!match) return null
  const integerPart = match[2] ?? ''
  const fractionPart = match[3] ?? ''
  if (integerPart === '' && fractionPart === '') return null
  const exponent = Number.parseInt(match[4] ?? '0', 10)
  if (!Number.isSafeInteger(exponent)) {
    // 正指数已在 Number.isFinite 处被拦下；只剩极小负数，舍入后必为 0。
    return { negative: match[1] === '-', digits: '0', fractionLength: 0, exponent: 0 }
  }
  return {
    negative: match[1] === '-',
    digits: integerPart + fractionPart,
    fractionLength: fractionPart.length,
    exponent,
  }
}

function incrementDigits(digits: string): string {
  const chars = digits.split('')
  let carry = 1
  for (let index = chars.length - 1; index >= 0 && carry > 0; index -= 1) {
    const next = chars[index].charCodeAt(0) - 48 + carry
    if (next === 10) {
      chars[index] = '0'
    } else {
      chars[index] = String(next)
      carry = 0
    }
  }
  return carry > 0 ? `1${chars.join('')}` : chars.join('')
}

function formatHundredths(hundredths: string, negative: boolean): string {
  const normalized = hundredths.replace(/^0+/, '') || '0'
  if (normalized === '0') return '0'
  const padded = normalized.padStart(3, '0')
  const integerPart = padded.slice(0, -2)
  const fractionPart = padded.slice(-2).replace(/0+$/, '')
  const text = fractionPart ? `${integerPart}.${fractionPart}` : integerPart
  return negative ? `-${text}` : text
}

export function formatScore(value: unknown): string {
  const parsed = parseScoreDecimal(value)
  if (!parsed) return '—'
  const digits = parsed.digits.replace(/^0+/, '')
  if (digits === '') return '0'
  const shift = parsed.exponent - parsed.fractionLength + 2
  if (shift >= 0) {
    return formatHundredths(`${digits}${'0'.repeat(shift)}`, parsed.negative)
  }
  const cut = -shift
  if (cut > digits.length) return '0'
  const kept = digits.slice(0, digits.length - cut) || '0'
  const droppedFirst = digits[digits.length - cut]
  const rounded = droppedFirst >= '5' ? incrementDigits(kept) : kept
  return formatHundredths(rounded, parsed.negative)
}

export function initialOf(name: string | null | undefined): string {
  const clean = (name || '').trim()
  return clean ? clean.slice(0, 1).toUpperCase() : '·'
}

export function roleLabel(role: string): string {
  if (role === 'admin') return '管理员'
  if (role === 'teacher') return '教师'
  return role || '用户'
}

export function debounce<Args extends unknown[]>(fn: (...args: Args) => void, wait = 260): (...args: Args) => void {
  let timer: number | undefined
  return (...args: Args) => {
    if (timer) window.clearTimeout(timer)
    timer = window.setTimeout(() => fn(...args), wait)
  }
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

export function emptyToNull(value: string): string | null {
  const trimmed = value.trim()
  return trimmed ? trimmed : null
}
