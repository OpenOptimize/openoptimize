import type { Page } from '@playwright/test'
import { BRIEF_ID, versionOf } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// What changed between a version and the draft, or the version before it (#76, decision 0130).

const text = (value: string) => ({ type: 'paragraph', content: [{ type: 'text', text: value }] })
const doc = (...lines: string[]) => ({ type: 'doc', content: [{ type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'How to clean gutters' }] }, ...lines.map(text)] })
const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000)
const open = (page: Page) => page.getByTestId('version-page')
const draft = (page: Page) => page.getByRole('textbox', { name: 'Draft' })
const compared = (page: Page) => page.getByRole('document', { name: 'What changed in the draft' })

async function pick(page: Page, n: number) {
  await page.getByRole('button', { name: /Open history$/ }).click()
  await page.getByRole('complementary', { name: 'History' }).getByRole('button', { name: /words/ }).nth(n).click()
}

for (const width of [375, 1366]) {
  test(`at ${width} px a version shows what it changed, without relying on colour`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 768 })
    api.versions = [
      versionOf('v2', minutesAgo(5), { by: 'Jo', doc: doc('Clear the leaves by hand first.', 'A paragraph that is new.'), seo_title: 'Clean your gutters' }),
      versionOf('v1', minutesAgo(90), { doc: doc('Clear the leaves with a rake first.', 'Something altogether different goes.'), seo_title: 'Clean the gutters' }),
    ]
    await page.goto(`/briefs/${BRIEF_ID}`)
    await pick(page, 0)
    await expect(open(page).getByRole('button', { name: 'Version', exact: true })).toHaveAttribute('aria-pressed', 'true')
    await open(page).getByRole('button', { name: 'What it changed' }).click()
    await expect(open(page).getByTestId('changes-summary')).toHaveText(/\d+ words added, \d+ words removed\./)
    await expect(compared(page).locator('ins.change-added').first()).toHaveCSS('text-decoration-line', 'underline')
    await expect(compared(page).locator('del.change-removed').first()).toHaveCSS('text-decoration-line', 'line-through')
    await expect(compared(page).locator('del')).toContainText(['with a rake', 'Something altogether different goes.'])
    await expect(open(page).getByTestId('changed-parts')).toContainText('SEO title')
    await expect(open(page).getByTestId('changed-parts').locator('del')).toHaveText('the')
    await expect(open(page).getByTestId('changed-parts')).not.toContainText('Slug')
    await expectNoPageOverflow(page)
    const tabs = (await open(page).getByRole('group', { name: 'What to show' }).boundingBox())!
    expect(tabs.x + tabs.width).toBeLessThanOrEqual(width)
    await open(page).getByRole('button', { name: 'Next change' }).click()
    // What was taken out is shown, and is no part of what a restore puts back.
    await open(page).getByRole('button', { name: 'Restore…' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click()
    await expect(draft(page)).toContainText('Clear the leaves by hand first.')
    await expect(draft(page)).not.toContainText('rake')
  })
}

test('the earliest version has nothing to compare with', async ({ page, api }) => {
  api.versions = [versionOf('v1', minutesAgo(90))]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await pick(page, 0)
  await open(page).getByRole('button', { name: 'What it changed' }).click()
  await expect(open(page)).toContainText('This is the earliest version kept')
})

test('an unsaved copy is not taken for the version before', async ({ page, api }) => {
  const unsaved = { what: 'unsaved' as const, by: 'Sam', link: false, at: minutesAgo(10).toISOString() }
  api.versions = [
    versionOf('v2', minutesAgo(5), { by: 'Jo', doc: doc('One two three four.') }),
    versionOf('mine', minutesAgo(10), { labels: [unsaved], doc: doc('Never the draft.') }),
    versionOf('v1', minutesAgo(90), { doc: doc('One two three five.') }),
  ]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await pick(page, 0)
  await open(page).getByRole('button', { name: 'What it changed' }).click()
  await expect(open(page).getByTestId('changes-summary')).toHaveText('1 word added, 1 word removed.')
})

test('changed since compares with what is on screen, saved or not, and each version opens on its own text', async ({ page, api }) => {
  api.versions = [versionOf('v2', minutesAgo(5), { by: 'Jo' }), versionOf('v1', minutesAgo(90))]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await draft(page).click()
  await page.keyboard.press('Control+End')
  await page.keyboard.type(' Typed just now.')
  await pick(page, 1)
  await open(page).getByRole('button', { name: 'Changed since' }).click()
  await expect(compared(page)).toContainText('Typed just now.')
  await page.getByRole('complementary', { name: 'History' }).getByRole('button', { name: /words/ }).first().click()
  await expect(open(page).getByRole('button', { name: 'Version', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(compared(page)).toHaveCount(0)
})
