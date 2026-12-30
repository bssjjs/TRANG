import { describe, expect, it } from 'vitest'

import { formatScore, formatThreshold } from './util'

describe('formatThreshold', () => {
  it('最多保留四位小数并去掉尾零', () => {
    expect(formatThreshold(0.1555)).toBe('0.1555')
    expect(formatThreshold(0.5)).toBe('0.5')
    expect(formatThreshold(1)).toBe('1')
    expect(formatThreshold(0)).toBe('0')
    expect(formatThreshold('0.1555')).toBe('0.1555')
  })

  it('空值和非数字显示占位符', () => {
    expect(formatThreshold(null)).toBe('—')
    expect(formatThreshold(undefined)).toBe('—')
    expect(formatThreshold('')).toBe('—')
    expect(formatThreshold('abc')).toBe('—')
    expect(formatThreshold(Number.NaN)).toBe('—')
  })
})

describe('formatScore', () => {
  it('最多保留两位小数并去掉尾零', () => {
    expect(formatScore(95)).toBe('95')
    expect(formatScore(92.5)).toBe('92.5')
    expect(formatScore(92.55)).toBe('92.55')
    expect(formatScore(92.0)).toBe('92')
    expect(formatScore(0)).toBe('0')
  })

  it('四舍五入到两位小数', () => {
    expect(formatScore(1.005)).toBe('1')
    expect(formatScore(12.345)).toBe('12.35')
    expect(formatScore(92.555)).toBe('92.56')
    expect(formatScore(99.999)).toBe('100')
  })

  it('空值显示占位符', () => {
    expect(formatScore(null)).toBe('—')
    expect(formatScore(undefined)).toBe('—')
    expect(formatScore(Number.NaN)).toBe('—')
  })
})
