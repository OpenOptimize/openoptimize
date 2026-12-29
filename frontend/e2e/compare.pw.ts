import type { Page } from '@playwright/test'
import type { Brief } from '../../packages/scorer/src/index.ts'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, test } from './fixtures.ts'

// Issue #447: the draft's figures beside the ranking pages', in one view.

const panel = (page: Page) => page.locator('.brief-panel')
const measured = (b: Brief): Brief => ({
  ...b,
  checks: [
    { id: 'title', kind: 'keyword_in_title' },
    { id: 'subheadings', kind: 'subheading_range', min: 2, max: 6 },
    { id: 'paragraphs', kind: 'paragraph_range', min: 1, max: 41 },
    { id: 'images', kind: 'image_range', min: 1, max: 12 },
  ],
  reading: { average: { min: 14, max: 19 }, long: { min: 5, max: 20 }, grade: { min: 7, max: 9 } },
  competitors: b.competitors.map((c, i) => ({
    ...c, domain: `a-very-long-address-for-a-ranking-page-${i + 1}.example.com.au`, words: [1500, 12400, 900][i]!, subheadings: [5, 18, 3][i]!, paragraphs: 100 + i, images: i * 10,
    score: [72, 41, 60][i]!, reading: { sentences: 40, average: 15, long: 10, grade: 8 + i },
  })),
})
const order = (page: Page) => panel(page).locator('.compare-pages tbody .ev-rank').allTextContents()

async function open(page: Page, width: number, path = `/briefs/${BRIEF_ID}`) {
  await page.setViewportSize({ width, height: 800 })
  await page.goto(path)
  await expect(page.locator('.prose-draft').first()).toBeVisible()
  if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await panel(page).getByRole('button', { name: /^Compare: / }).press('Enter')
}

for (const width of [375, 1280]) {
  test(`at ${width} px every figure fits, and the pages sort from the keyboard`, async ({ page, api }) => {
    api.shapeBrief = measured
    await open(page, width)
    const row = (id: string) => panel(page).locator(`[data-measure="${id}"]`)
    await expect(row('headings')).toContainText(/Headings\s*Scored.*0.*2 to 6.*Below/)
    await expect(row('paragraphs')).toContainText(/Scored.*1.*1 to 41.*In range/)
    await expect(row('words')).toContainText(/Guide.*900 to 3,000.*Below/)
    await expect(row('grade')).toContainText(/Guide.*7 to 9/)
    await expectControlsUnclipped(panel(page))
    await expectNoPageOverflow(page)

    expect(await order(page)).toEqual(['1', '2', '3'])
    const figures = panel(page).locator('.compare-pages tbody tr:last-child')
    expect(await figures.evaluateAll((rows) => rows.map((r) => [...r.children].map((c) => c.textContent)))).toEqual([
      ['1,500', '5', '100', '0', '8', '72'], ['12,400', '18', '101', '10', '9', '41'], ['900', '3', '102', '20', '10', '60'],
    ])
    await expect(panel(page).getByRole('button', { name: 'Sort by headings (Heads)' })).toBeVisible()
    await expect(panel(page).getByRole('button', { name: 'Sort by paragraphs (Paras)' })).toBeVisible()
    const words = panel(page).getByRole('button', { name: 'Sort by words' })
    await words.press('Enter')
    expect(await order(page)).toEqual(['2', '1', '3'])
    await expect(panel(page).getByRole('columnheader', { name: 'Sort by words' })).toHaveAttribute('aria-sort', 'descending')
    await words.press('Enter')
    expect(await order(page)).toEqual(['3', '1', '2'])
    await panel(page).getByRole('button', { name: 'Sort by score' }).press('Enter')
    // Not the order the words sort left, so the button has to have worked.
    expect(await order(page)).toEqual(['1', '3', '2'])
    await panel(page).getByRole('button', { name: 'Sort by search position' }).press('Enter')
    expect(await order(page)).toEqual(['1', '2', '3'])
    await panel(page).getByRole('button', { name: 'Sort by search position, first to last' }).press('Enter')
    expect(await order(page)).toEqual(['3', '2', '1'])
    await expectControlsUnclipped(panel(page))
  })
}

test('a view-only link shows it too', async ({ page, api }) => {
  api.shapeBrief = measured
  await open(page, 1280, `/s/${VIEW_TOKEN}`)
  await expect(panel(page).locator('[data-measure]')).toHaveCount(5)
})
