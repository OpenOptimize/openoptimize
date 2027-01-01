import type { BrandSplit } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { day, fill, numbers } from './search-console-data.ts'

// Branded searches and the rest (decision 0162). Every name and figure is made up.

const side = (clicks: number, was: number): NonNullable<BrandSplit['branded']> => ({
  now: numbers(clicks, clicks * 20, 3), before: numbers(was, was * 20, 3), counted: 'property', absent: false, rare_left_out: true, changing: [],
  points: Array.from({ length: 28 }, (_, n) => ({ start: day(n + 3), end: day(n + 3), now: n === 9 ? null : numbers(Math.round(clicks / 28) + (n % 4), 40, 3), before: null, before_start: null, before_end: null, part: false })),
})

for (const width of [390, 1440]) {
  test(`branded searches are told apart both ways at ${width} px`, async ({ page, api }) => {
    fill(api)
    api.brandSplits = {
      words: { by: 'words', branded: side(40, 30), other: side(35, 45), neither: { clicks: 25, impressions: 600 }, since: null, missing: 0, why: '' },
      google: { by: 'google', branded: side(48, 30), other: side(52, 50), neither: { clicks: 0, impressions: 0 }, since: '2026-02-21', missing: 2, why: '' },
    }
    api.brandPreview = { first: day(3), last: day(30), total: 2, clicks: 38, rows: [{ query: 'example gutters', clicks: 30, impressions: 300, misspelled: false }, { query: 'exmaple', clicks: 8, impressions: 60, misspelled: true }] }
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    await page.getByRole('button', { name: 'Branded', exact: true }).click()
    const mine = page.getByRole('region', { name: 'By your brand words' })
    await expect(mine).toContainText('Add what people call this site')
    await mine.getByRole('button', { name: 'Add brand words' }).click()
    await page.getByRole('group', { name: 'Suggested' }).getByRole('button', { name: 'Example' }).click()
    await expect(page.getByRole('region', { name: 'What these find' })).toContainText('exmaplemisspelled8')
    await page.getByRole('button', { name: 'Save' }).click()
    expect(api.brandWords.words).toEqual(['Example'])
    await expect(mine.getByRole('row', { name: /Anonymized by Google/ })).toContainText('25%')
    const google = page.getByRole('region', { name: 'By Google' })
    await expect(google).toContainText('2 days of these dates have no answer.')
    await expect(google.getByRole('row', { name: /Anonymized|Not told/ })).toHaveCount(0)
    await expectNoPageOverflow(page)
    await mine.getByRole('button', { name: 'Not branded' }).click()
    await expect.poll(() => JSON.parse(api.tablesAsked.at(-1)!.filters ?? '[]')).toMatchObject([{ on: 'branded', operator: 'is', value: 'no' }])
    await expect(page.getByRole('list', { name: 'Filters in use' })).toContainText('Branded: No')
    await expect(page.getByRole('button', { name: 'Queries', exact: true })).toHaveAttribute('aria-pressed', 'true')
  })
}

test('a week with days missing says so', async ({ page, api }) => {
  fill(api)
  const weeks = (clicks: number) => ({ ...side(clicks, 30), points: [{ start: day(3), end: day(9), now: numbers(4, 40, 3), before: null, before_start: null, before_end: null, part: true }, { start: day(10), end: day(16), now: numbers(clicks, 400, 3), before: null, before_start: null, before_end: null, part: false }] })
  api.brandSplits = { google: { by: 'google', branded: weeks(48), other: weeks(52), neither: null, since: '2026-02-21', missing: 5, why: '' } }
  await page.goto('/sites/s1/search-console?by=branded')
  const google = page.getByRole('region', { name: 'By Google' })
  await google.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(google.getByText('Some days are missing', { exact: true })).toBeVisible()
  await page.keyboard.press('ArrowRight')
  await expect(google.getByText('Some days are missing', { exact: true })).toHaveCount(0)
})
