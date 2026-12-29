import type { Page } from '@playwright/test'
import type { Brief } from '../../packages/scorer/src/index.ts'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, test } from './fixtures.ts'

// Issue #456: a word goal and ranges of your own, marked wherever they show and put back exactly.

const panel = (page: Page) => page.locator('.brief-panel')
const row = (page: Page, id: string) => panel(page).locator(`[data-measure="${id}"]`)
const ranged = (b: Brief): Brief => ({
  ...b,
  checks: [
    { id: 'title', kind: 'keyword_in_title' },
    { id: 'subheadings', kind: 'subheading_range', min: 2, max: 6 },
    { id: 'paragraphs', kind: 'paragraph_range', min: 18, max: 41 },
  ],
  competitors: b.competitors.map((c) => ({ ...c, paragraphs: 30, images: 0 })),
})

async function open(page: Page, width: number, view: RegExp, path = `/briefs/${BRIEF_ID}`) {
  await page.setViewportSize({ width, height: 800 })
  await page.goto(path)
  await expect(page.locator('.prose-draft').first()).toBeVisible()
  if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await panel(page).getByRole('button', { name: view }).press('Enter')
}

for (const width of [375, 1280]) {
  test(`at ${width} px a range is set and put back from the keyboard`, async ({ page, api }) => {
    api.shapeBrief = ranged
    await open(page, width, /^Compare: /)
    const paragraphs = row(page, 'paragraphs')
    await expect(paragraphs).toContainText(/18 to 41.*Below/)
    await paragraphs.getByRole('button', { name: 'Set your own paragraphs range' }).press('Enter')
    await expect(paragraphs.getByLabel('From')).toBeFocused()
    await expect(paragraphs.getByLabel('From')).toHaveValue('18')
    await expectControlsUnclipped(panel(page))
    await expectNoPageOverflow(page)

    // Escape leaves the form and nothing else.
    await page.keyboard.press('Escape')
    await expect(paragraphs.getByLabel('From')).toHaveCount(0)
    await expect(paragraphs.getByRole('button', { name: 'Set your own paragraphs range' })).toBeFocused()

    await page.keyboard.press('Enter')
    await page.keyboard.type('9')
    await page.keyboard.press('Tab')
    await page.keyboard.type('3')
    await page.keyboard.press('Enter')
    await expect(paragraphs.getByRole('alert')).toHaveText('A range cannot start above where it ends.')
    await paragraphs.getByLabel('From').fill('1')
    await page.keyboard.press('Enter')
    await expect(paragraphs).toContainText(/1 to 3.*In range.*Set by you\. Ranking pages: 18 to 41/)
    await expect(paragraphs.getByRole('button', { name: 'Change paragraphs range' })).toBeFocused()
    await expectControlsUnclipped(panel(page))
    await expectNoPageOverflow(page)

    await paragraphs.getByRole('button', { name: 'Use the ranking pages’ range' }).press('Enter')
    await expect(paragraphs).toContainText(/18 to 41.*Below/)
    await expect(paragraphs).not.toContainText('Set by you')
    await expect(paragraphs.getByRole('button', { name: 'Set your own paragraphs range' })).toBeFocused()
  })
}

test('a word goal shows by the word count, and images can be asked for when the pages have none', async ({ page, api }) => {
  api.shapeBrief = ranged
  await open(page, 1280, /^Compare: /)
  await expect(page.getByText(/ words$/).first()).toContainText('of 900+ words')
  await row(page, 'words').getByRole('button', { name: 'Set your own word goal' }).click()
  await page.keyboard.type('1200')
  await page.keyboard.press('Enter')
  await expect(row(page, 'words')).toContainText(/1,200 or more.*Set by you\. Ranking pages: 900 to 3,000/)
  await expect(page.getByText('of your 1,200-word goal')).toBeVisible()

  await expect(row(page, 'images')).toContainText(/Guide.*No range from the pages/)
  await row(page, 'images').getByRole('button', { name: 'Set your own images range' }).click()
  await row(page, 'images').getByLabel('From').fill('1')
  await row(page, 'images').getByLabel('to').fill('4')
  await row(page, 'images').getByRole('button', { name: 'Save' }).click()
  await expect(row(page, 'images')).toContainText(/Scored.*1 to 4.*Below.*The ranking pages gave no range/)

  await panel(page).getByRole('button', { name: 'Back' }).click()
  await panel(page).getByRole('button', { name: /^Content score/ }).click()
  await expect(panel(page)).toContainText(/Images: 1 to 4 \(this draft has 0\)Set by you\. The ranking pages gave no range/)
})

test('two targets set at once both stay, whichever answer comes last', async ({ page, api }) => {
  api.shapeBrief = ranged
  api.targetsDelays = [600]
  await open(page, 1280, /^Compare: /)
  await row(page, 'words').getByRole('button', { name: 'Set your own word goal' }).click()
  await page.keyboard.type('1200')
  await page.keyboard.press('Enter')
  await row(page, 'paragraphs').getByRole('button', { name: 'Set your own paragraphs range' }).click()
  await row(page, 'paragraphs').getByLabel('From').fill('1')
  await row(page, 'paragraphs').getByLabel('to').fill('3')
  await page.keyboard.press('Enter')
  await expect(row(page, 'words')).toContainText('Set by you')
  await expect(row(page, 'words').getByRole('button', { name: 'Change word goal' })).toBeEnabled()
  await expect(row(page, 'paragraphs')).toContainText(/1 to 3.*Set by you/)
})

test('a target score saved late keeps a range set since, and changes only itself', async ({ page, api }) => {
  api.shapeBrief = ranged
  api.targetScoreDelay = 900
  await open(page, 1280, /^Compare: /)
  await page.getByRole('button', { name: 'More', exact: true }).last().click()
  await page.getByRole('button', { name: 'Raise target' }).click()
  await page.keyboard.press('Escape')
  await row(page, 'paragraphs').getByRole('button', { name: 'Set your own paragraphs range' }).click()
  await row(page, 'paragraphs').getByLabel('From').fill('1')
  await row(page, 'paragraphs').getByLabel('to').fill('3')
  await page.keyboard.press('Enter')
  // The target score's answer has landed by now, whichever of the two came last.
  await expect.poll(() => api.targetScore).toBeGreaterThan(0)
  await page.waitForTimeout(1200)
  await expect(row(page, 'paragraphs')).toContainText(/1 to 3.*Set by you/)
  await panel(page).getByRole('button', { name: 'Back' }).click()
  await panel(page).getByRole('button', { name: /^Content score/ }).click()
  await expect(panel(page)).toContainText(`Target ${api.targetScore}`)
  await expect(panel(page)).toContainText('Paragraphs: 1 to 3')
})

test('a save that ends leaves the keyboard where the person has gone', async ({ page, api }) => {
  api.shapeBrief = ranged
  api.targetsDelays = [800]
  await open(page, 1280, /^Compare: /)
  await row(page, 'words').getByRole('button', { name: 'Set your own word goal' }).click()
  await page.keyboard.type('1200')
  await page.keyboard.press('Enter')
  await row(page, 'paragraphs').getByRole('button', { name: 'Set your own paragraphs range' }).click()
  const from = row(page, 'paragraphs').getByLabel('From')
  await expect(from).toBeFocused()
  await expect(row(page, 'words').getByRole('button', { name: 'Change word goal' })).toBeEnabled()
  await expect(from).toBeFocused()
})

test('a refusal is said beside the form, which stays open', async ({ page, api }) => {
  api.shapeBrief = ranged
  api.targetsRefused = 'This brief is not ready for its targets to be changed'
  await open(page, 1280, /^Compare: /)
  await row(page, 'words').getByRole('button', { name: 'Set your own word goal' }).click()
  await page.keyboard.press('Enter')
  await expect(row(page, 'words').getByRole('alert')).toHaveText(api.targetsRefused)
  await expect(row(page, 'words').getByRole('textbox', { name: 'Goal' })).toBeVisible()
})

test('a shared link shows a changed target and cannot change it', async ({ page, api }) => {
  api.shapeBrief = (b) => {
    const r = ranged(b)
    return { ...r, words: { ...r.words, goal: 1200 }, checks: r.checks.map((c) => (c.kind === 'paragraph_range' ? { ...c, min: 1, max: 3, original: { min: 18, max: 41 } } : c)) }
  }
  await open(page, 1280, /^Compare: /, `/s/${VIEW_TOKEN}`)
  await expect(row(page, 'paragraphs')).toContainText('Set for this brief. Ranking pages: 18 to 41')
  await expect(page.getByText('of the 1,200-word goal')).toBeVisible()
  await expect(panel(page).getByRole('button', { name: /Set your own|Change|Use the ranking/ })).toHaveCount(0)
})
