import type { Page } from '@playwright/test'
import type { Brief } from '../../packages/scorer/src/index.ts'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectNoPageOverflow, reachable, test } from './fixtures.ts'

// Questions and headings from the outline go to the instructions (decision 0099).

const outlined = (b: Brief): Brief => ({
  ...b,
  questions: ['How often should gutters be cleaned?'],
  competitors: b.competitors.map((c, i) => (i === 0
    ? { ...c, headings: [{ level: 2, text: 'Ladder safety' }, { level: 3, text: 'A much longer subheading about where the ladder should and should not stand on soft ground' }] }
    : { ...c, headings: [] })),
})

const panel = (page: Page) => page.locator('.brief-panel')
const toOutline = (page: Page) => panel(page).locator('[data-opens="outline"]').click()
const addButton = (page: Page, text: string) => panel(page).getByRole('button', { name: `Add to instructions: ${text}` })
const thereButton = (page: Page, text: string) => panel(page).getByRole('button', { name: `Already in the instructions: ${text}` })
const said = (page: Page) => page.getByTestId('cover-said')
const instructions = (page: Page) => page.getByRole('textbox', { name: 'Instructions' })
const back = (page: Page) => panel(page).getByRole('button', { name: 'Back', exact: true })

test.beforeEach(({ api }) => { api.shapeBrief = outlined })

test('lines go under one heading, save, and undo one at a time', async ({ page, api }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await toOutline(page)
  // The instructions view is not open: the lines go in all the same.
  // What the server holds, which is what a reload would show.
  const kept = () => JSON.stringify(api.savedWriter?.doc ?? null)
  await addButton(page, 'How often should gutters be cleaned?').click()
  await expect(said(page)).toHaveText('Added to the instructions: How often should gutters be cleaned?')
  await expect(thereButton(page, 'How often should gutters be cleaned?')).toBeFocused()
  await addButton(page, 'Ladder safety').click()
  await expect.poll(kept).toContain('Ladder safety')
  expect(kept()).toContain('Cover these')
  expect(kept()).toContain('How often should gutters be cleaned?')
  await thereButton(page, 'Ladder safety').press('Enter')
  await expect(said(page)).toHaveText('Already in the instructions: Ladder safety')
  await page.screenshot({ path: 'test-results/cover-these/outline-1280.png' })

  // "Add to draft" works beside it as before.
  await panel(page).getByRole('button', { name: 'Add to the end of the draft: Ladder safety' }).click()
  await expect(page.getByRole('textbox', { name: 'Draft' }).getByRole('heading', { name: 'Ladder safety' })).toBeVisible()

  await back(page).click()
  await panel(page).locator('[data-opens="writer"]').click()
  await expect(instructions(page).getByRole('heading', { name: 'Cover these' })).toHaveCount(1)
  await expect(instructions(page).getByRole('listitem')).toHaveText(['How often should gutters be cleaned?', 'Ladder safety'])
  await instructions(page).click()
  await page.keyboard.press('ControlOrMeta+Z')
  await expect(instructions(page).getByRole('listitem')).toHaveText(['How often should gutters be cleaned?'])
  await expect.poll(kept).not.toContain('Ladder safety')
  expect(kept()).toContain('How often should gutters be cleaned?')
  await page.reload()
  await panel(page).locator('[data-opens="writer"]').click()
  await expect(instructions(page).getByRole('listitem')).toHaveText(['How often should gutters be cleaned?'])
  await back(page).click()
  await toOutline(page)
  await expect(addButton(page, 'Ladder safety')).toBeEnabled()
})

test('works from the keyboard on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 740 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await toOutline(page)
  const long = 'A much longer subheading about where the ladder should and should not stand on soft ground'
  await addButton(page, long).focus()
  expect(await reachable(addButton(page, long))).toBe(true)
  await page.keyboard.press('Enter')
  await expect(thereButton(page, long)).toBeFocused()
  await expect(panel(page).getByText('In the instructions', { exact: true })).toBeVisible()
  await expectNoPageOverflow(page)
  await page.screenshot({ path: 'test-results/cover-these/outline-375.png' })
})

test('a copy changed somewhere else takes no more lines', async ({ page }) => {
  await page.route(`**/api/briefs/${BRIEF_ID}/writer-brief`, (route) => route.fulfill({ status: 409, contentType: 'application/json', body: '{"detail":"Changed somewhere else"}' }))
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await toOutline(page)
  await addButton(page, 'Ladder safety').click()
  const refused = addButton(page, 'How often should gutters be cleaned?')
  await expect(refused).toHaveAttribute('aria-disabled', 'true')
  await expect(panel(page).getByText(/changed somewhere else\. Reload/).first()).toBeVisible()
  // Playwright will not click what says it is disabled; a person can, and is told why nothing happened.
  await refused.press('Enter')
  await expect(said(page)).toContainText('Reload the page')
  await expect(refused).toBeFocused()
  await expect(refused).toHaveAttribute('aria-label', /^Add to instructions/)
})

test('a link that may change the instructions is offered it, and saves through the link', async ({ page, api }) => {
  api.linkWrites = true
  api.linkInstructs = true
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await toOutline(page)
  await addButton(page, 'Ladder safety').click()
  await expect(thereButton(page, 'Ladder safety')).toBeVisible()
  await expect.poll(() => JSON.stringify(api.savedWriter?.doc ?? null)).toContain('Ladder safety')
  expect(api.writes).toContain(`PUT /shared/${VIEW_TOKEN}/writer-brief`)
})

test('someone who cannot change the instructions is not offered it', async ({ page, api }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await toOutline(page)
  await expect(panel(page).getByText('Ladder safety')).toBeVisible()
  await expect(panel(page).getByRole('button', { name: /instructions/i })).toHaveCount(0)

  // A link that writes the draft but may not change the instructions.
  api.linkWrites = true
  await page.goto(`/s/${VIEW_TOKEN}`)
  await toOutline(page)
  await expect(panel(page).getByRole('button', { name: 'Add to the end of the draft: Ladder safety' })).toBeVisible()
  await expect(panel(page).getByRole('button', { name: /instructions/i })).toHaveCount(0)

  api.role = 'viewer'
  await page.goto(`/briefs/${BRIEF_ID}`)
  await toOutline(page)
  await expect(panel(page).getByRole('button', { name: /instructions/i })).toHaveCount(0)
})
