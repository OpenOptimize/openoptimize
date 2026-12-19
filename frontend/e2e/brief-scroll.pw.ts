import { BRIEF_ID } from './mock-api.ts'
import { box, DESKTOPS, expect, PHONES, reachable, TABLET, test, wheelUntilVisible, within } from './fixtures.ts'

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

    await wheelUntilVisible(page, drawer.locator('.brief-panel'), last)
    expect(within(await box(last), await box(drawer))).toBe(true)

    // The term still opens once scrolled to.
    await last.click()
    await expect(drawer.getByText('Why this term')).toBeVisible()
  })
}

const CASES = [
  { writer: 'closed', known: null },
  // A long, open writer's brief squeezes the term list to nothing on desktop: issue #218.
  { writer: 'open', known: 'https://github.com/OpenOptimize/openoptimize/issues/218' },
] as const

for (const size of DESKTOPS) {
  for (const { writer, known } of CASES) {
    test(`on desktop at ${size.width} × ${size.height}, with a long writer's brief ${writer}, the score and filter bar stay put while terms scroll`, async ({ page }) => {
      test.fail(known !== null, `Known bug: ${known}`)
      await page.addInitScript((state) => localStorage.setItem('openoptimize.writer-brief', state), writer)
      await page.setViewportSize(size)
      await page.goto(`/briefs/${BRIEF_ID}`)

      const panel = page.getByRole('complementary', { name: 'Brief' })
      const score = panel.getByLabel(/^Score \d+ of 100$/)
      const filter = panel.getByRole('button', { name: 'All terms' })
      const list = panel.locator('.brief-terms')
      await expect(score).toBeVisible()
      await expect(panel.getByRole('button', { name: 'Writer’s brief' })).toHaveAttribute('aria-expanded', String(writer === 'open'))

      const scoreBefore = await box(score)
      const filterBefore = await box(filter)
      expect(await reachable(page, score)).toBe(true)
      expect(await reachable(page, filter)).toBe(true)

      const last = list.locator('.tag').last()
      expect(await reachable(page, last)).toBe(false)
      await wheelUntilVisible(page, list, last)

      // Only the term list moved.
      expect(await list.evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
      expect(await box(score)).toEqual(scoreBefore)
      expect(await box(filter)).toEqual(filterBefore)
      expect(await reachable(page, score)).toBe(true)
      expect(await reachable(page, filter)).toBe(true)
    })
  }
}
