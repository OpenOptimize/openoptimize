import { test as base, expect, type Locator, type Page } from '@playwright/test'
import { BRIEF_ID, MockApi, VIEW_TOKEN } from './mock-api.ts'

export { expect }

export const PHONES = [360, 375, 390] as const
export const TABLET = 640
export const DESKTOPS = [
  { width: 1366, height: 768 },
  { width: 1440, height: 900 },
] as const

// Measured in the page: the part of an element that can actually be seen, after the window and
// every box around it that clips its content. Installed before the app loads.
const MEASURE = `window.__e2e = {
  shownRect(el) {
    let r = { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight }
    for (let up = el.parentElement; up; up = up.parentElement) {
      const style = getComputedStyle(up)
      if (style.overflowX === 'visible' && style.overflowY === 'visible') continue
      const c = up.getBoundingClientRect()
      r = { left: Math.max(r.left, c.left), top: Math.max(r.top, c.top), right: Math.min(r.right, c.right), bottom: Math.min(r.bottom, c.bottom) }
    }
    return r
  },
  sidewaysShown(el) {
    const r = el.getBoundingClientRect(), s = this.shownRect(el)
    return r.left >= s.left - 1 && r.right <= s.right + 1
  },
  fullyShown(el) {
    const r = el.getBoundingClientRect(), s = this.shownRect(el)
    return r.width > 0 && r.left >= s.left - 1 && r.right <= s.right + 1 && r.top >= s.top - 1 && r.bottom <= s.bottom + 1
  },
  hit(el) {
    const r = el.getBoundingClientRect()
    const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    return !!at && (at === el || el.contains(at))
  },
  reachable(el) {
    return this.fullyShown(el) && this.hit(el)
  },
}`

type Measure = {
  shownRect(el: Element): { left: number; top: number; right: number; bottom: number }
  sidewaysShown(el: Element): boolean
  fullyShown(el: Element): boolean
  hit(el: Element): boolean
  reachable(el: Element): boolean
}
declare global {
  interface Window { __e2e: Measure }
}

/** Each test gets its own stand-in API, and fails if the app asked it for anything it does not answer. */
// Automatic, so no test can reach past it to a real server by forgetting to ask for it.
export const test = base.extend<{ api: MockApi; briefRead: number | null }>({
  // The writer's brief opens by itself until it has been read, over the scores most tests look at.
  // The revision read on an earlier visit, or null for a first visit.
  briefRead: [1, { option: true }],
  api: [async ({ page, baseURL, briefRead }, use) => {
    await page.addInitScript(MEASURE)
    if (briefRead !== null) {
      await page.addInitScript(({ keys, revision }) => {
        for (const key of keys) if (localStorage.getItem(key) === null) localStorage.setItem(key, String(revision))
      }, { keys: [BRIEF_ID, VIEW_TOKEN.slice(0, 8)].map((id) => `openoptimize.brief-read.${id}`), revision: briefRead })
    }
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
export async function expectControlsUnclipped(region: Locator) {
  const clipped = await region.evaluate((root) => [...root.querySelectorAll('a, button, th, td')].flatMap((el) => {
    const r = el.getBoundingClientRect()
    const s = window.__e2e.shownRect(el)
    if (r.width === 0 || r.top < s.top || r.bottom > s.bottom) return []
    return window.__e2e.sidewaysShown(el) ? [] : [el.textContent?.trim().slice(0, 40) || el.getAttribute('aria-label') || el.tagName]
  }))
  expect(clipped, 'cut off at the side').toEqual([])
}

/** The page itself never scrolls sideways: wide content scrolls in its own region. */
export async function expectNoPageOverflow(page: Page) {
  const sizes = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth, tall: document.documentElement.scrollHeight, window: document.documentElement.clientHeight }))
  expect(sizes.scroll, 'the page is wider than the window').toBeLessThanOrEqual(sizes.client)
  // Only panels scroll. A taller page lets focus shift the whole app, with no way to scroll it back.
  expect(sizes.tall, 'the page is taller than the window').toBeLessThanOrEqual(sizes.window)
}

/**
 * Wholly visible, inside the window and every box that clips it, and what a click at its middle
 * lands on: somewhere a person can see and press.
 */
export async function reachable(locator: Locator) {
  return locator.evaluate((el) => window.__e2e.reachable(el))
}

/** Not cut off at either side by the window or by any box around it. */
export async function sidewaysShown(locator: Locator) {
  return locator.evaluate((el) => window.__e2e.sidewaysShown(el))
}

/** Where to put the pointer to scroll `over` with the wheel: low in the part of it on screen. */
async function wheelSpot(page: Page, over: Locator) {
  const size = page.viewportSize()!
  const whole = await box(over)
  const top = Math.max(whole.y, 0)
  const bottom = Math.min(whole.y + whole.height, size.height)
  const height = Math.max(bottom - top, 1)
  // Low down, so a pinned header at the top of the area is not what the wheel lands on; near the
  // right edge, in the padding, so the pointer does not rest on an item and raise its tooltip.
  return { x: whole.x + whole.width - 6, y: top + Math.max(height - 24, height / 2), height }
}

/**
 * Scrolls the way a person does, with the wheel over `over`, until `target` is wholly on screen.
 * Playwright's own clicks scroll elements into view by script, which works even inside a clipped
 * box nobody can scroll by hand, so the tests scroll this way before they look or click.
 */
export async function wheelUntilVisible(page: Page, over: Locator, target: Locator, step = 200, tries = 40) {
  const spot = await wheelSpot(page, over)
  await page.mouse.move(spot.x, spot.y)
  for (let i = 0; i < tries; i++) {
    if (await reachable(target)) return
    await page.mouse.wheel(0, step)
    await page.waitForTimeout(50)
  }
  expect(await reachable(target), 'scrolling with the wheel brings it on screen, unclipped').toBe(true)
}

/**
 * Scrolls with the wheel over `over` from the top to the bottom, noting every element of `items`
 * that was on screen and pressable at some point. Returns how many of them that was.
 */
export async function reachableWhileScrolling(page: Page, over: Locator, items: Locator, step = 150, tries = 80) {
  const spot = await wheelSpot(page, over)
  await page.mouse.move(spot.x, spot.y)
  // A step shorter than the visible area, so no row is scrolled past unseen.
  step = Math.max(Math.min(step, Math.floor(spot.height / 3)), 20)
  const seen = new Set<number>()
  const total = await items.count()
  for (let i = 0; i < tries; i++) {
    const now = await items.evaluateAll((els) => els.flatMap((el, at) => (!(el as HTMLButtonElement).disabled && window.__e2e.reachable(el) ? [at] : [])))
    now.forEach((at) => seen.add(at))
    if (seen.size === total) break
    await page.mouse.wheel(0, step)
    await page.waitForTimeout(50)
  }
  return seen.size
}
