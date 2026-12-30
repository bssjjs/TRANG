import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import { initRouter, navigate, onBeforeRouteLeave, route, type RouteLeaveGuard } from './router'

let disposeRouter: (() => void) | null = null
const stops: Array<() => void> = []

function registerGuard(guard: RouteLeaveGuard): () => void {
  const stop = onBeforeRouteLeave(guard)
  stops.push(stop)
  return stop
}

async function flushPromises(): Promise<void> {
  await Promise.resolve()
  await Promise.resolve()
  await Promise.resolve()
}

function simulateTraversal(hash: string, index: number): void {
  window.history.replaceState({ __odpRouteIndex: index }, '', `/${hash}`)
  window.dispatchEvent(new HashChangeEvent('hashchange'))
}

function completeGo(targetHash: string, targetIndex: number): void {
  window.history.replaceState({ __odpRouteIndex: targetIndex }, '', `/${targetHash}`)
  window.dispatchEvent(new HashChangeEvent('hashchange'))
}

beforeEach(() => {
  window.history.replaceState(null, '', '/#/')
  disposeRouter = initRouter()
})

afterEach(() => {
  for (const stop of stops.splice(0)) stop()
  disposeRouter?.()
  disposeRouter = null
  vi.restoreAllMocks()
})

describe('router 离开守卫', () => {
  it('守卫拒绝时 navigate 不改变地址与路由', async () => {
    navigate('/assignments/1')
    await flushPromises()
    expect(route.path).toBe('/assignments/1')

    const guard = vi.fn<RouteLeaveGuard>(() => false)
    registerGuard(guard)
    navigate('/dashboard')
    await flushPromises()

    expect(guard).toHaveBeenCalledTimes(1)
    expect(guard.mock.calls[0]?.[0].path).toBe('/dashboard')
    expect(guard.mock.calls[0]?.[1].path).toBe('/assignments/1')
    expect(window.location.hash).toBe('#/assignments/1')
    expect(route.path).toBe('/assignments/1')
  })

  it('异步守卫确认前保持原地址，确认后才离开', async () => {
    navigate('/assignments/1')
    await flushPromises()
    const pending: { resolve: ((value: boolean) => void) | null } = { resolve: null }
    registerGuard(
      () =>
        new Promise<boolean>((resolve) => {
          pending.resolve = resolve
        }),
    )

    navigate('/statistics')
    await flushPromises()
    expect(window.location.hash).toBe('#/assignments/1')
    expect(route.path).toBe('/assignments/1')
    expect(pending.resolve).not.toBeNull()

    pending.resolve?.(true)
    await flushPromises()
    expect(window.location.hash).toBe('#/statistics')
    expect(route.path).toBe('/statistics')
  })

  it('异步守卫取消后留在原地址，且守卫只调用一次', async () => {
    navigate('/assignments/1')
    await flushPromises()
    const guard = vi.fn<RouteLeaveGuard>(() => new Promise<boolean>((resolve) => setTimeout(() => resolve(false), 0)))
    registerGuard(guard)

    navigate('/dashboard')
    await new Promise((resolve) => setTimeout(resolve, 10))
    await flushPromises()

    expect(guard).toHaveBeenCalledTimes(1)
    expect(window.location.hash).toBe('#/assignments/1')
    expect(route.path).toBe('/assignments/1')
  })

  it('守卫全部通过后才导航，且不会重复触发', async () => {
    navigate('/assignments/1')
    await flushPromises()
    const first = vi.fn<RouteLeaveGuard>(() => true)
    const second = vi.fn<RouteLeaveGuard>(() => true)
    registerGuard(first)
    registerGuard(second)

    navigate('/dashboard')
    await flushPromises()

    expect(first).toHaveBeenCalledTimes(1)
    expect(second).toHaveBeenCalledTimes(1)
    expect(window.location.hash).toBe('#/dashboard')
    expect(route.path).toBe('/dashboard')
    expect(window.history.state.__odpRouteIndex).toBe(2)
  })

  it('replace 导航同样经过守卫，取消时不改变历史', async () => {
    navigate('/assignments/1')
    await flushPromises()
    const stop = registerGuard(() => false)
    const stateBefore = window.history.state

    navigate('/dashboard', {}, { replace: true })
    await flushPromises()
    expect(window.location.hash).toBe('#/assignments/1')
    expect(route.path).toBe('/assignments/1')
    expect(window.history.state).toBe(stateBefore)

    stop()
    navigate('/dashboard', {}, { replace: true })
    await flushPromises()
    expect(window.location.hash).toBe('#/dashboard')
    expect(route.path).toBe('/dashboard')
    expect(window.history.state.__odpRouteIndex).toBe(1)
  })

  it('浏览器后退（hashchange）被拒绝时恢复到原位置与路由', async () => {
    navigate('/assignments/1')
    await flushPromises()
    navigate('/dashboard')
    await flushPromises()
    expect(window.history.state.__odpRouteIndex).toBe(2)

    let goDelta: number | null = null
    vi.spyOn(window.history, 'go').mockImplementation((delta?: number) => {
      goDelta = delta ?? null
      if (delta) completeGo('#/dashboard', 2)
    })
    const guard = vi.fn<RouteLeaveGuard>(() => false)
    registerGuard(guard)

    // 模拟浏览器后退：历史位置和地址已经切到上一个条目（index 0），随后触发 hashchange。
    simulateTraversal('#/assignments/1', 1)
    await flushPromises()

    expect(guard).toHaveBeenCalledTimes(1)
    expect(guard.mock.calls[0]?.[0].path).toBe('/assignments/1')
    expect(guard.mock.calls[0]?.[1].path).toBe('/dashboard')
    expect(goDelta).toBe(1)
    expect(window.location.hash).toBe('#/dashboard')
    expect(route.path).toBe('/dashboard')
  })

  it('浏览器后退的异步守卫取消时恢复原路由，确认时接受目标路由', async () => {
    navigate('/assignments/1')
    await flushPromises()
    navigate('/dashboard')
    await flushPromises()

    let delta: number | null = null
    vi.spyOn(window.history, 'go').mockImplementation((value?: number) => {
      delta = value ?? null
      if (value) completeGo('#/dashboard', 2)
    })
    const pending: Array<(value: boolean) => void> = []
    registerGuard(
      () =>
        new Promise<boolean>((resolve) => {
          pending.push(resolve)
        }),
    )

    // 第一次：后退后取消，应回到 dashboard。
    simulateTraversal('#/assignments/1', 1)
    await flushPromises()
    expect(pending).toHaveLength(1)
    pending[0]?.(false)
    await flushPromises()
    expect(delta).toBe(1)
    expect(window.location.hash).toBe('#/dashboard')
    expect(route.path).toBe('/dashboard')

    // 第二次：后退后确认，接受 assignments。
    delta = null
    pending.length = 0
    simulateTraversal('#/assignments/1', 1)
    await flushPromises()
    expect(pending).toHaveLength(1)
    pending[0]?.(true)
    await flushPromises()
    expect(delta).toBeNull()
    expect(window.location.hash).toBe('#/assignments/1')
    expect(route.path).toBe('/assignments/1')
    expect(window.history.state.__odpRouteIndex).toBe(1)

    // 确认后继续前进导航，索引从目标条目递增。
    stops.splice(0).forEach((stop) => stop())
    navigate('/statistics')
    await flushPromises()
    expect(window.location.hash).toBe('#/statistics')
    expect(window.history.state.__odpRouteIndex).toBe(2)
  })

  it('守卫在组件作用域销毁后自动移除，手动 stop 也可移除', async () => {
    const scope = effectScope()
    const scopedGuard = vi.fn<RouteLeaveGuard>(() => false)
    scope.run(() => {
      onBeforeRouteLeave(scopedGuard)
    })

    navigate('/dashboard')
    await flushPromises()
    expect(scopedGuard).toHaveBeenCalledTimes(1)
    expect(route.path).toBe('/')

    scope.stop()
    navigate('/dashboard')
    await flushPromises()
    expect(scopedGuard).toHaveBeenCalledTimes(1)
    expect(route.path).toBe('/dashboard')

    const manualGuard = vi.fn<RouteLeaveGuard>(() => false)
    const stop = registerGuard(manualGuard)
    navigate('/statistics')
    await flushPromises()
    expect(manualGuard).toHaveBeenCalledTimes(1)
    expect(route.path).toBe('/dashboard')

    stop()
    navigate('/statistics')
    await flushPromises()
    expect(manualGuard).toHaveBeenCalledTimes(1)
    expect(route.path).toBe('/statistics')
  })

  it('守卫抛错时视为拒绝离开，不把用户困在异常状态', async () => {
    registerGuard(() => {
      throw new Error('boom')
    })
    navigate('/dashboard')
    await flushPromises()
    expect(window.location.hash).toBe('#/')
    expect(route.path).toBe('/')
  })
})
