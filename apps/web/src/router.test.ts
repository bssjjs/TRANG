import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { flushPromises } from '@vue/test-utils'

import {
  buildHash,
  initRouter,
  navigate,
  onBeforeRouteLeave,
  parseHash,
  recognitionPath,
  route,
} from './router'

describe('路由哈希解析与生成', () => {
  it('解析路径、查询参数并去除多余斜杠与末尾斜杠', () => {
    expect(parseHash('')).toEqual({ path: '/', query: {} })
    expect(parseHash('#/')).toEqual({ path: '/', query: {} })
    expect(parseHash('#/recognitions/12?tab=annotated&q=%E7%9B%B2%E6%96%87')).toEqual({
      path: '/recognitions/12',
      query: { tab: 'annotated', q: '盲文' },
    })
    expect(parseHash('#/history/?status=completed')).toEqual({
      path: '/history',
      query: { status: 'completed' },
    })
    expect(parseHash('#!/settings//')).toEqual({ path: '/settings', query: {} })
  })

  it('生成查询哈希时忽略空值并编码中文', () => {
    expect(buildHash('/history', { q: '盲文', status: 'completed', offset: 0, empty: '' })).toBe(
      '#/history?q=%E7%9B%B2%E6%96%87&status=completed&offset=0',
    )
    expect(buildHash('/settings', {})).toBe('#/settings')
    expect(buildHash('/history', { a: null, b: undefined, c: false })).toBe('#/history?c=false')
  })

  it('识别详情路径辅助函数', () => {
    expect(recognitionPath(7)).toBe('/recognitions/7')
    expect(recognitionPath('12')).toBe('/recognitions/12')
  })
})

describe('路由导航与离开守卫', () => {
  let dispose: (() => void) | null = null

  beforeEach(() => {
    window.history.replaceState(null, '', '/')
    dispose = initRouter()
  })

  afterEach(() => {
    dispose?.()
    dispose = null
    window.history.replaceState(null, '', '/')
  })

  it('initRouter 同步当前哈希，navigate 支持查询与 replace', () => {
    window.history.replaceState(null, '', '/#/recognitions/5')
    dispose?.()
    dispose = initRouter()
    expect(route.path).toBe('/recognitions/5')

    navigate('/history', { q: '盲文', status: 'completed' })
    expect(route.path).toBe('/history')
    expect(route.query).toEqual({ q: '盲文', status: 'completed' })
    expect(window.location.hash).toBe('#/history?q=%E7%9B%B2%E6%96%87&status=completed')

    navigate('/settings', {}, { replace: true })
    expect(route.path).toBe('/settings')
    expect(window.location.hash).toBe('#/settings')
  })

  it('onBeforeRouteLeave 返回 false 时阻止导航，取消守卫后放行', async () => {
    const stop = onBeforeRouteLeave(() => false)
    navigate('/history')
    await flushPromises()
    expect(route.path).toBe('/')
    expect(window.location.hash).toBe('')

    stop()
    navigate('/history', { status: 'failed' })
    await flushPromises()
    expect(route.path).toBe('/history')
    expect(route.query).toEqual({ status: 'failed' })
  })

  it('异步离开守卫按结果放行或阻止', async () => {
    let allow = false
    const stop = onBeforeRouteLeave(() => Promise.resolve(allow))

    navigate('/users')
    await flushPromises()
    expect(route.path).toBe('/')

    allow = true
    navigate('/users')
    await flushPromises()
    expect(route.path).toBe('/users')
    stop()
  })

  it('哈希变化（浏览器前进后退）同步到响应式路由', () => {
    window.location.hash = '#/recognitions/12?from=history'
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    expect(route.path).toBe('/recognitions/12')
    expect(route.query).toEqual({ from: 'history' })
  })
})
