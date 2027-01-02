import type { Page } from '@playwright/test'
import { BRIEF_ID } from './mock-api.ts'
import { expect, PHONES, sidewaysShown, TABLET, test } from './fixtures.ts'

// Each wide list scrolls sideways in its own named region, which a keyboard user reaches with Tab
// and scrolls with the arrow keys.
const REGIONS = [
  { screen: '/briefs', name: 'Briefs list' },
  { screen: '/links', name: 'Shared links' },
  { screen: '/settings/people', name: 'Workspace people' },
  { screen: '/how-scores-work', name: 'Coverage credit by uses' },
]

async function tabTo(page: Page, name: string) {
  for (let i = 0; i < 80; i++) {
    await page.keyboard.press('Tab')
    const here = await page.evaluate(() => {
      const el = document.activeElement
      return el?.getAttribute('role') === 'region' ? el.getAttribute('aria-label') : null
    })
    if (here === name) return
  }
  throw new Error(`Tab never reached the "${name}" region`)
}

// The How scores work table is narrow enough to fit at every width here now that a phone has no menu rail
// (#269), so there it only needs to be reached. Shared links stacks each link at all of them, and People each person on a phone. Everything else is wider than a phone or a tablet.
const fits = (width: number, name: string) => name === 'Coverage credit by uses' || name === 'Shared links' || (name === 'Workspace people' && width < 640)

for (const width of [...PHONES, TABLET]) {
  for (const { screen, name } of REGIONS) {
    test(`${name} on ${screen} is reached by Tab and scrolls sideways by keyboard at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 })
      await page.goto(screen)
      const region = page.getByRole('region', { name })
      await expect(region).toBeVisible()
      // Wait for the rows, so the region has its full width before measuring.
      await expect(region.locator('a, td, button').first()).toBeVisible()

      const overflow = await region.evaluate((el) => el.scrollWidth - el.clientWidth)
      if (fits(width, name)) expect(overflow).toBeLessThanOrEqual(0)
      else expect(overflow, 'the region is wider than the window, so it needs to scroll').toBeGreaterThan(0)

      // The region itself is not cut off by the card around it, so scrolling it shows every column.
      expect(await sidewaysShown(region), 'the region fits inside its card').toBe(true)

      await page.locator('body').click({ position: { x: 1, y: 1 } })
      await tabTo(page, name)
      await expect(region).toBeFocused()
      // A visible focus ring, so a keyboard user can see where they are.
      expect(await region.evaluate((el) => getComputedStyle(el).boxShadow)).not.toBe('none')
      if (fits(width, name)) return

      expect(await region.evaluate((el) => el.scrollLeft)).toBe(0)
      await page.keyboard.press('ArrowRight')
      await expect.poll(() => region.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
      await page.keyboard.press('End')
      // End may scroll down as well as across; across is what matters here.
      for (let i = 0; i < 40; i++) await page.keyboard.press('ArrowRight')
      await expect.poll(() => region.evaluate((el) => el.scrollWidth - el.clientWidth - el.scrollLeft)).toBeLessThanOrEqual(1)
      await page.keyboard.press('ArrowLeft')
      await expect.poll(() => region.evaluate((el) => el.scrollWidth - el.clientWidth - el.scrollLeft)).toBeGreaterThan(1)
    })
  }
}

// The field draws no ring of its own, so the box around it has to.
test('typing a term to add shows where the keyboard is', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const field = page.getByRole('textbox', { name: 'Add a term' })
  const outline = () => field.evaluate((el) => getComputedStyle(el.parentElement!).outlineStyle)
  await expect(field).toBeAttached()
  expect(await outline()).toBe('none')
  await field.focus()
  await expect.poll(outline).toBe('solid')
})
