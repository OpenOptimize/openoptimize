import { BRIEF_ID } from './mock-api.ts'
import { box, DESKTOPS, expect, PHONES, reachable, reachableWhileScrolling, TABLET, test, wheelUntilVisible, within } from './fixtures.ts'

const DRAWER_SIZES = [...PHONES.map((width) => ({ width, height: 640 })), { width: TABLET, height: 800 }]

for (const size of DRAWER_SIZES) {
  test(`a long brief in the drawer keeps every term reachable at ${size.width} × ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.getByRole('button', { name: /Open the brief\.$/ }).click()

    const drawer = page.getByRole('complementary', { name: 'Brief' })
    await expect(drawer).toBeVisible()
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
    await expect(drawer.locator('.brief-panel .h-12')).toContainText('Term')
  })
}

for (const size of DESKTOPS) {
  test(`on desktop at ${size.width} × ${size.height} the score and filter bar stay put while every term scrolls into view`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)

    const panel = page.getByRole('complementary', { name: 'Brief' })
    const score = panel.getByLabel(/^Score \d+ of 100$/)
    const filter = panel.getByRole('switch', { name: 'To do only' })
    const list = panel.locator('.brief-terms')
    await expect(score).toBeVisible()

    const scoreBefore = await box(score)
    const filterBefore = await box(filter)
    expect(await reachable(score)).toBe(true)
    expect(await reachable(filter)).toBe(true)

    const terms = list.locator('.tag')
    expect(await reachable(terms.last())).toBe(false)
    expect(await reachableWhileScrolling(page, list, terms)).toBe(80)
    await wheelUntilVisible(page, list, terms.last())

    // Only the term list moved.
    expect(await list.evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
    expect(await box(score)).toEqual(scoreBefore)
    expect(await box(filter)).toEqual(filterBefore)
    expect(await reachable(score)).toBe(true)
    expect(await reachable(filter)).toBe(true)
  })
}
