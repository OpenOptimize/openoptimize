import type { Page } from '@playwright/test'
import { BRIEF_ID } from './mock-api.ts'
import { box, DESKTOPS, expect, PHONES, reachable, reachableWhileScrolling, TABLET, test, wheelUntilVisible, within } from './fixtures.ts'

const DRAWER_SIZES = [...PHONES.map((width) => ({ width, height: 640 })), { width: TABLET, height: 800 }]

for (const size of DRAWER_SIZES) {
  test(`a long brief in the drawer keeps every term reachable at ${size.width} × ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.getByRole('button', { name: 'Show brief' }).click()

    const drawer = page.getByRole('complementary', { name: 'Brief' })
    await expect(drawer).toBeVisible()
    // The writer's brief is open and long, so the terms start well down.
    await expect(drawer.getByText('Writer note 30:')).toBeAttached()
    expect(within(await box(drawer), { x: 0, y: 0, ...size })).toBe(true)

    const terms = drawer.locator('.brief-terms .tag')
    await expect(terms).toHaveCount(80)
    const last = terms.last()
    expect(await reachable(last)).toBe(false)

    // Every term, not only the last, comes on screen unclipped at some point while scrolling down.
    expect(await reachableWhileScrolling(page, drawer.locator('.brief-panel'), terms)).toBe(80)
    await wheelUntilVisible(page, drawer.locator('.brief-panel'), last)
    expect(within(await box(last), await box(drawer))).toBe(true)

    // The term still opens once scrolled to.
    await last.click()
    await expect(drawer.getByText('Why this term')).toBeVisible()
  })
}

/** Starts the page with the writer's brief card open or collapsed, as if chosen on an earlier visit. */
async function writerBrief(page: Page, state: 'open' | 'closed') {
  await page.addInitScript((value) => localStorage.setItem('openoptimize.writer-brief', value), state)
}

// On desktop the whole sidebar under its header scrolls as one: the writer's brief, the score, the
// rows and every term. Only the header (Brief, date, Share) stays put. See issue #218.
for (const size of DESKTOPS) {
  for (const state of ['open', 'closed'] as const) {
    test(`on desktop at ${size.width} × ${size.height} with the writer's brief ${state}, the sidebar scrolls as one under its header`, async ({ page }) => {
      await writerBrief(page, state)
      await page.setViewportSize(size)
      await page.goto(`/briefs/${BRIEF_ID}`)

      const panel = page.getByRole('complementary', { name: 'Brief' })
      const scroller = panel.locator('.brief-scroll')
      const header = panel.getByRole('button', { name: 'Hide brief' })
      const score = panel.getByLabel(/^Score \d+ of 100$/)
      const filter = panel.getByRole('button', { name: 'All terms' })
      const terms = panel.locator('.brief-terms .tag')
      await expect(terms).toHaveCount(80)
      await expect(panel.getByRole('button', { name: 'Writer’s brief' })).toHaveAttribute('aria-expanded', state === 'open' ? 'true' : 'false')

      // The terms start below the fold. The writer's brief comes first when open, so the score may
      // sit below it on a short window; either way it is the first thing at the top that is shown.
      const top = state === 'open' ? panel.getByText('Writer note 1:') : score
      expect(await reachable(terms.last())).toBe(false)
      expect(await reachable(top)).toBe(true)
      const headerBefore = await box(header)
      expect(await reachable(header)).toBe(true)

      // Nothing inside has a scroll box of its own: one box scrolls, and it holds everything.
      const nested = await scroller.evaluate((root) => [...root.querySelectorAll('*')].filter((el) => {
        const o = getComputedStyle(el).overflowY
        return (o === 'auto' || o === 'scroll') && el.scrollHeight > el.clientHeight + 1
      }).length)
      expect(nested).toBe(0)

      // The filter bar and every term come on screen while scrolling with the wheel.
      await wheelUntilVisible(page, scroller, filter)
      expect(await reachableWhileScrolling(page, scroller, terms)).toBe(80)
      await wheelUntilVisible(page, scroller, terms.last())

      // The sidebar moved, but its header did not.
      expect(await scroller.evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
      expect(await reachable(header)).toBe(true)
      expect(await box(header)).toEqual(headerBefore)
      expect(await reachable(top)).toBe(false)

      // And it scrolls back up to the top.
      await page.mouse.wheel(0, -5000)
      await expect.poll(() => scroller.evaluate((el) => el.scrollTop)).toBe(0)
      expect(await reachable(top)).toBe(true)
      await wheelUntilVisible(page, scroller, score)

      // A term still opens, and Back returns to the list.
      await wheelUntilVisible(page, scroller, terms.last())
      await terms.last().click()
      await expect(panel.getByText('Why this term')).toBeVisible()
      // Scrolling the evidence does not take Back out of reach.
      await wheelUntilVisible(page, scroller, panel.getByRole('button', { name: 'Back' }))
      await panel.getByRole('button', { name: 'Back' }).click()
      await expect(filter).toBeVisible()
    })
  }
}
