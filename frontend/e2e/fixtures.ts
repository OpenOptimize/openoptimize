import { test as base, expect, type Locator, type Page } from '@playwright/test'
import { MockApi } from './mock-api.ts'

export { expect }

export const PHONES = [360, 375, 390] as const
export const TABLET = 640
export const DESKTOPS = [
  { width: 1366, height: 768 },
  { width: 1440, height: 900 },
] as const

/** Each test gets its own stand-in API, and fails if the app asked it for anything it does not answer. */
// Automatic, so no test can reach past it to a real server by forgetting to ask for it.
export const test = base.extend<{ api: MockApi }>({
  api: [async ({ page, baseURL }, use) => {
    const api = new MockApi()
    await api.install(page.context(), new URL(baseURL!).origin)
    await use(api)
    expect(api.unhandled, 'requests the test API does not answer').toEqual([])
  }, { auto: true }],
})

export type Box = { x: number; y: number; width: number; height: number }

export async function box(locator: Locator): Promise<Box> {
  const b = await locator.boundingBox()
  if (!b) throw new Error('The element is not shown')
  return b
}

/** True when `inner` sits wholly inside `outer`, give or take a pixel of rounding. */
export function within(inner: Box, outer: Box) {
  return inner.x >= outer.x - 1 && inner.y >= outer.y - 1 && inner.x + inner.width <= outer.x + outer.width + 1 && inner.y + inner.height <= outer.y + outer.height + 1
}

/**
 * Every link, button and table cell in `region` that is on screen top to bottom is wholly visible
 * side to side: not cut off by the window, by the card around the list, or by any other box that
 * clips its content.
 */
export async function expectControlsUnclipped(page: Page, region: Locator) {
  const size = page.viewportSize()!
  const clipped = await region.evaluate((root, view) => {
    const shown = (el: Element) => {
      let r = { left: 0, top: 0, right: view.width, bottom: view.height }
      for (let up = el.parentElement; up; up = up.parentElement) {
        const style = getComputedStyle(up)
        if (style.overflowX === 'visible' && style.overflowY === 'visible') continue
        const c = up.getBoundingClientRect()
        r = { left: Math.max(r.left, c.left), top: Math.max(r.top, c.top), right: Math.min(r.right, c.right), bottom: Math.min(r.bottom, c.bottom) }
      }
      return r
    }
    return [...root.querySelectorAll('a, button, th, td')].flatMap((el) => {
      const r = el.getBoundingClientRect()
      const s = shown(el)
      if (r.width === 0 || r.top < s.top || r.bottom > s.bottom) return []
      return r.left >= s.left - 1 && r.right <= s.right + 1 ? [] : [el.textContent?.trim().slice(0, 40) || el.getAttribute('aria-label') || el.tagName]
    })
  }, size)
  expect(clipped, 'cut off at the side').toEqual([])
}

/** The page itself never scrolls sideways: wide content scrolls in its own region. */
export async function expectNoPageOverflow(page: Page) {
  const sizes = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
  expect(sizes.scroll, 'the page is wider than the window').toBeLessThanOrEqual(sizes.client)
}

/** True when `locator` is wholly inside the window. */
export async function inViewport(page: Page, locator: Locator) {
  const size = page.viewportSize()
  if (!size) throw new Error('No viewport')
  return within(await box(locator), { x: 0, y: 0, width: size.width, height: size.height })
}

/** True when a click at the middle of `locator` lands on it: not clipped away or covered. */
export async function hittable(locator: Locator) {
  return locator.evaluate((el) => {
    const r = el.getBoundingClientRect()
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    return !!hit && (hit === el || el.contains(hit))
  })
}

/** On screen and not clipped or covered: somewhere a person can see and press. */
export async function reachable(page: Page, locator: Locator) {
  return (await inViewport(page, locator)) && (await hittable(locator))
}

/**
 * Scrolls the way a person does, with the wheel over `over`, until `target` is wholly on screen.
 * Playwright's own clicks scroll elements into view by script, which works even inside a clipped
 * box nobody can scroll by hand, so the tests scroll this way before they look or click.
 */
export async function wheelUntilVisible(page: Page, over: Locator, target: Locator, step = 200, tries = 40) {
  const area = await box(over)
  await page.mouse.move(area.x + area.width / 2, area.y + Math.min(area.height / 2, 40))
  for (let i = 0; i < tries; i++) {
    if (await reachable(page, target)) return
    await page.mouse.wheel(0, step)
    await page.waitForTimeout(50)
  }
  expect(await reachable(page, target), 'scrolling with the wheel brings it on screen, unclipped').toBe(true)
}

/**
 * Scrolls with the wheel over `over` from the top to the bottom, noting every element of `items`
 * that was on screen and pressable at some point. Returns how many of them that was.
 */
export async function reachableWhileScrolling(page: Page, over: Locator, items: Locator, step = 150, tries = 80) {
  const size = page.viewportSize()!
  const whole = await box(over)
  // The part of it on screen; a scrolling list can start below the window.
  const top = Math.max(whole.y, 0)
  const bottom = Math.min(whole.y + whole.height, size.height)
  const area = { x: whole.x, y: top, width: whole.width, height: Math.max(bottom - top, 1) }
  // Near the right edge, in the padding, so the pointer does not rest on an item and raise its tooltip.
  await page.mouse.move(area.x + area.width - 6, area.y + area.height / 2)
  // A step shorter than the visible area, so no row is scrolled past unseen.
  step = Math.max(Math.min(step, Math.floor(area.height / 3)), 20)
  const seen = new Set<number>()
  for (let i = 0; i < tries; i++) {
    const now = await items.evaluateAll((els, view) => els.flatMap((el, at) => {
      const r = el.getBoundingClientRect()
      if (r.top < 0 || r.left < 0 || r.bottom > view.height || r.right > view.width) return []
      if ((el as HTMLButtonElement).disabled) return []
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      return hit && (hit === el || el.contains(hit)) ? [at] : []
    }), size)
    now.forEach((at) => seen.add(at))
    if (seen.size === (await items.count())) break
    await page.mouse.wheel(0, step)
    await page.waitForTimeout(50)
  }
  return seen.size
}
