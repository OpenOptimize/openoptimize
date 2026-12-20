import type { Page } from '@playwright/test'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { box, DESKTOPS, expect, expectNoPageOverflow, reachable, test } from './fixtures.ts'

// Wherever the brief is a drawer (under 1024 px), the score sits in the editor bar and opens it (#270).

const CHIP = /^Score \d+ of 100\. (Open|Close) the brief\.$/

async function chipScore(page: Page) {
  const label = await page.locator('.card.page').getByRole('button', { name: CHIP }).getAttribute('aria-label')
  return Number(/Score (\d+)/.exec(label ?? '')?.[1])
}

for (const width of [320, 360, 390, 640]) {
  test(`at ${width} px the score is in the editor bar and opens the brief`, async ({ page }) => {
    await page.setViewportSize({ width, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const card = page.locator('.card.page')
    const bar = card.locator('> div').first()
    const chip = bar.getByRole('button', { name: CHIP })
    await expect(chip).toBeVisible()
    expect(await reachable(chip)).toBe(true)
    await expect(bar.getByRole('button', { name: 'Show brief' })).toHaveCount(0)
    await expect(chip).toHaveAttribute('aria-expanded', 'false')
    if (width < 640) expect((await box(chip)).height, 'a thumb can find it').toBeGreaterThanOrEqual(40)

    // The keyword stays readable and the bar does not run past the card.
    expect((await box(bar.getByText('how to clean gutters', { exact: true }))).width).toBeGreaterThanOrEqual(100)
    expect(await bar.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
    await expectNoPageOverflow(page)

    // The number on the chip is the panel's.
    const score = await chipScore(page)
    await expect(chip).toContainText(String(score))
    await chip.click()
    const brief = page.getByRole('complementary', { name: 'Brief' })
    await expect(brief).toBeVisible()
    await expect(chip).toHaveAttribute('aria-expanded', 'true')
    await expect(brief.getByLabel(`Score ${score} of 100`, { exact: true })).toBeVisible()

    // Closing the drawer hands focus back to the chip.
    await page.keyboard.press('Escape')
    await expect(brief).toHaveCount(0)
    await expect(chip).toBeFocused()

    // Reached by keyboard while the drawer is open, the chip puts it away again.
    await chip.click()
    await expect(brief).toBeVisible()
    await chip.focus()
    await page.keyboard.press('Enter')
    await expect(brief).toHaveCount(0)
    await expect(chip).toHaveAttribute('aria-expanded', 'false')
  })
}

test('at 640 px a failed save keeps the keyword readable beside the chip', async ({ page, api }) => {
  api.failSaves = true
  await page.setViewportSize({ width: 640, height: 740 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' More words.')
  const bar = page.locator('.card.page > div').first()
  await expect(bar.getByRole('status').filter({ hasText: 'Not saved. Trying again…' })).toBeVisible({ timeout: 5000 })
  expect((await box(bar.getByText('how to clean gutters', { exact: true }))).width).toBeGreaterThanOrEqual(100)
  expect(await bar.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(await reachable(bar.getByRole('button', { name: CHIP }))).toBe(true)
})

test('the chip follows the draft as it is written', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const before = await chipScore(page)
  const draft = page.getByRole('textbox', { name: 'Draft' })
  await draft.click()
  await page.keyboard.press('End')
  await page.keyboard.type(' gutter term 1, gutter term 2, gutter term 3, gutter term 5 and gutter term 6.')
  await expect.poll(() => chipScore(page)).not.toBe(before)
  await page.locator('.card.page').getByRole('button', { name: CHIP }).click()
  // The score can still move once more after the first change, so compare the two as they settle.
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await expect
    .poll(async () => {
      const now = await chipScore(page)
      return brief.getByLabel(`Score ${now} of 100`, { exact: true }).isVisible()
    })
    .toBe(true)
})

test('a view-only link shows the score in the bar on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto(`/s/${VIEW_TOKEN}`)
  const chip = page.locator('.card.page').getByRole('button', { name: CHIP })
  await expect(chip).toBeVisible()
  await chip.click()
  await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
})

for (const size of [{ width: 1024, height: 768 }, ...DESKTOPS]) {
  test(`at ${size.width} px the editor bar has no chip: the score is beside the page`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
    const bar = page.locator('.card.page > div').first()
    await expect(bar.getByRole('button', { name: CHIP })).toHaveCount(0)
    // Hidden by hand, the panel comes back from Show brief, as before.
    await page.getByRole('button', { name: 'Hide brief' }).click()
    await expect(bar.getByRole('button', { name: 'Show brief' })).toBeVisible()
    await expect(bar.getByRole('button', { name: CHIP })).toHaveCount(0)
  })
}

test('focus on Show brief stays when the window narrows and it becomes the chip', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Hide brief' }).click()
  const show = page.getByRole('button', { name: 'Show brief' })
  await show.focus()
  await page.setViewportSize({ width: 800, height: 768 })
  const chip = page.locator('.card.page').getByRole('button', { name: CHIP })
  await expect(chip).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
})
