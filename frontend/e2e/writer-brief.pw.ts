import type { Page } from '@playwright/test'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectNoPageOverflow, reachable, test } from './fixtures.ts'

// The writer's brief is a view in the brief panel (decision 0087): it opens by itself the first time,
// then waits behind a button that says when it has changed.

const panel = (page: Page) => page.locator('.brief-panel')
const view = (page: Page) => page.getByRole('region', { name: 'Instructions' })
const button = (page: Page) => panel(page).locator('[data-opens="writer"]')
const back = (page: Page) => panel(page).getByRole('button', { name: 'Back', exact: true })

test.describe('on a first visit', () => {
  test.use({ briefRead: null })

  test('it fills the panel by itself, then opens on the scores from then on', async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 768 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(view(page)).toContainText('Writer note 1:')
    await expect(panel(page).locator('.h-12')).toContainText('not scored')
    // It opened by itself, so it does not take the keyboard from the page.
    await expect(back(page)).not.toBeFocused()
    await page.screenshot({ path: 'test-results/writer-brief/first-1366.png' })
    await view(page).getByText('Writer note 30:').scrollIntoViewIfNeeded()
    expect(await reachable(view(page).getByText('Writer note 30:'))).toBe(true)

    await back(page).click()
    await expect(button(page)).toBeFocused()
    await expect(panel(page).getByRole('heading', { name: 'Do next' })).toBeVisible()
    expect(await reachable(panel(page).getByRole('heading', { name: 'Do next' }))).toBe(true)
    await page.screenshot({ path: 'test-results/writer-brief/scores-1366.png' })

    await page.reload()
    await expect(button(page)).toHaveAccessibleName('Instructions: What the writer was asked for')
    await expect(view(page)).toHaveCount(0)
  })

  test('on a phone it waits for the drawer, and counts as read only once shown', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
    await page.reload()
    await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await expect(view(page)).toContainText('Writer note 1:')
    await page.screenshot({ path: 'test-results/writer-brief/first-360.png' })
    await expectNoPageOverflow(page)
    await back(page).click()
    await expect(button(page)).toBeVisible()
    await page.screenshot({ path: 'test-results/writer-brief/scores-360.png' })
  })

  test('a view-only link opens it once too, with nothing to edit', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(`/s/${VIEW_TOKEN}`)
    await expect(view(page)).toContainText('Writer note 1:')
    await expect(panel(page).locator('.h-12')).toContainText('View only')
    await expect(view(page).getByRole('toolbar')).toHaveCount(0)
    await page.reload()
    await expect(button(page)).toBeVisible()
    await expect(view(page)).toHaveCount(0)
  })
})

/** The five buttons under the scores take two lines at most, dot and all. */
async function expectTwoRowsAtMost(page: Page) {
  const tops = await panel(page).getByRole('navigation', { name: 'More in this brief' }).getByRole('button').evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top)))
  expect(tops).toHaveLength(5)
  expect(new Set(tops).size).toBeLessThanOrEqual(2)
}

test.describe('changed since it was read', () => {
  test.use({ briefRead: 0 })

  test('the button says so until it is opened', async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 768 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(button(page)).toHaveAccessibleName('Instructions: Changed since you read them')
    await expect(view(page)).toHaveCount(0)
    await expectTwoRowsAtMost(page)
    await page.screenshot({ path: 'test-results/writer-brief/changed-1366.png' })
    await button(page).click()
    await expect(view(page)).toBeVisible()
    await back(page).click()
    await expect(button(page)).toHaveAccessibleName('Instructions: What the writer was asked for')
  })

  test('the buttons still fit on two lines of a 360 px phone', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await expect(button(page)).toBeVisible()
    await expectTwoRowsAtMost(page)
    await page.screenshot({ path: 'test-results/writer-brief/changed-360.png' })
  })
})

test('your own change does not count as one to read, even saved after going back', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await button(page).click()
  await view(page).getByRole('textbox').click()
  await page.keyboard.type('Due Friday. ')
  const saved = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().endsWith('/writer-brief'))
  await back(page).click()
  await saved
  await expect(page.getByText(/^Saved/).first()).toBeVisible()
  await expect(button(page)).toHaveAccessibleName('Instructions: What the writer was asked for')
})

for (const width of [1366, 390]) {
  test(`at ${width} px Escape closes the link box before it leaves the writer’s brief`, async ({ page }) => {
    await page.setViewportSize({ width, height: 768 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await button(page).click()
    await view(page).getByRole('button', { name: 'Link' }).click()
    await expect(page.getByLabel('Link address')).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(page.getByLabel('Link address')).toHaveCount(0)
    await expect(view(page)).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(view(page)).toHaveCount(0)
    await expect(panel(page)).toBeVisible()
  })
}

test('a term change answered late leaves the writer’s brief open under the person typing', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  await page.route(`**/api/briefs/${BRIEF_ID}/terms`, async (route) => { await held; await route.fallback() })
  await panel(page).locator('[data-opens="term:term-1"]').click()
  await panel(page).getByRole('button', { name: 'Leave out' }).click()
  await back(page).click()
  await button(page).click()
  await view(page).getByRole('textbox').click()
  await page.keyboard.type('Before the answer, ')
  const answered = page.waitForResponse((r) => r.url().endsWith('/terms'))
  answer()
  await answered
  await page.keyboard.type('and after it.')
  await expect(view(page)).toContainText('Before the answer, and after it.')
})

test('Escape that cancels a composition stays in the writer’s brief', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await button(page).click()
  const box = view(page).getByRole('textbox')
  await box.click()
  await box.evaluate((el) => el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true, isComposing: true })))
  await page.waitForTimeout(200)
  await expect(view(page)).toBeVisible()
})
