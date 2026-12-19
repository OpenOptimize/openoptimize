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
    expect(await reachable(page, last)).toBe(false)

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

for (const size of DESKTOPS) {
  test(`on desktop at ${size.width} × ${size.height} the score and filter bar stay put while every term scrolls into view`, async ({ page }) => {
    await writerBrief(page, 'closed')
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)

    const panel = page.getByRole('complementary', { name: 'Brief' })
    const score = panel.getByLabel(/^Score \d+ of 100$/)
    const filter = panel.getByRole('button', { name: 'All terms' })
    const list = panel.locator('.brief-terms')
    await expect(score).toBeVisible()
    await expect(panel.getByRole('button', { name: 'Writer’s brief' })).toHaveAttribute('aria-expanded', 'false')

    const scoreBefore = await box(score)
    const filterBefore = await box(filter)
    expect(await reachable(page, score)).toBe(true)
    expect(await reachable(page, filter)).toBe(true)

    const terms = list.locator('.tag')
    expect(await reachable(page, terms.last())).toBe(false)
    expect(await reachableWhileScrolling(page, list, terms)).toBe(80)
    await wheelUntilVisible(page, list, terms.last())

    // Only the term list moved.
    expect(await list.evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
    expect(await box(score)).toEqual(scoreBefore)
    expect(await box(filter)).toEqual(filterBefore)
    expect(await reachable(page, score)).toBe(true)
    expect(await reachable(page, filter)).toBe(true)
  })

  // Everything about the open writer's brief that works today, checked apart from the known bug
  // below, so an unrelated break here cannot hide behind that test's expected failure.
  test(`on desktop at ${size.width} × ${size.height} a long writer's brief opens beside the score`, async ({ page }) => {
    await writerBrief(page, 'open')
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    const panel = page.getByRole('complementary', { name: 'Brief' })
    const score = panel.getByLabel(/^Score \d+ of 100$/)
    await expect(panel.getByRole('button', { name: 'Writer’s brief' })).toHaveAttribute('aria-expanded', 'true')
    await expect(score).toBeVisible()
    expect(await reachable(page, score)).toBe(true)
    expect(await reachable(page, panel.getByText('Writer note 1:'))).toBe(true)
    await expect(panel.locator('.brief-terms .tag')).toHaveCount(80)
  })

  test(`on desktop at ${size.width} × ${size.height} with a long writer's brief open, the filter bar and terms can be reached`, async ({ page }) => {
    test.fail(true, 'Known bug: https://github.com/OpenOptimize/openoptimize/issues/218')
    await writerBrief(page, 'open')
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    const panel = page.getByRole('complementary', { name: 'Brief' })
    await expect(panel.locator('.brief-terms .tag')).toHaveCount(80)
    // A fix may let the whole panel scroll on a short desktop, so scroll before judging.
    await wheelUntilVisible(page, panel.locator('.brief-panel'), panel.getByRole('button', { name: 'All terms' }))
    // Wheel over the term list: it scrolls the list, or the whole panel if that is what scrolls.
    expect(await reachableWhileScrolling(page, panel.locator('.brief-terms'), panel.locator('.brief-terms .tag'))).toBe(80)
  })
}
