import type { AnonymizedAmount } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { day, fill, own, row, table } from './search-console-data.ts'

// Searches Google counts and doesn't name (decision 0163). Every address and figure is made up.

const amount = (clicks: number, anonymized_clicks: number): AnonymizedAmount => ({ clicks, impressions: clicks * 30, anonymized_clicks, anonymized_impressions: anonymized_clicks * 45 })
const GUIDE = 'https://example.com/guides/how-to-choose-a-gutter-guard-that-lasts/'

for (const width of [390, 1440]) {
  test(`anonymized queries are shown over time and by page at ${width} px`, async ({ page, api }) => {
    fill(api)
    api.anonymizedQueries = {
      now: amount(100, 40), before: null, why: '', days: 26, days_asked: 28, days_missing: 1, days_cut: 1, pages_days: 26, pages_total: 2, counted: 'property', pages_why: '',
      points: Array.from({ length: 28 }, (_, n) => ({ start: day(n + 3), end: day(n + 3), now: n === 9 || n === 20 ? null : n === 12 ? amount(0, 0) : amount(10, 3 + (n % 4)) })),
      pages: [{ address: GUIDE, ...amount(60, 30) }, { address: 'https://example.com/', ...amount(40, 10) }],
    }
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    await page.getByRole('button', { name: 'Anonymized', exact: true }).click()
    const all = page.getByRole('region', { name: 'Anonymized queries' })
    await expect(all).toContainText('40% of clicks, 40 of 100')
    await expect(all).toContainText('cover the other 60%')
    await expect(all).toContainText('Measured on 26 of 28 days. Left out: 1 day not fully imported and 1 day for which Google gave only the top rows.')
    const pages = page.getByRole('region', { name: 'Pages with the most anonymized' })
    await expect(pages.getByRole('row').nth(1)).toContainText('3050%')
    await expectNoPageOverflow(page)
    await all.getByRole('img').focus()
    for (let n = 0; n < 13; n++) await page.keyboard.press('ArrowRight')
    await expect(all).toContainText('No clicks')
    api.performanceTables.pages = table('pages', [row(GUIDE, 60, 50, { page: own(1, { address: GUIDE }) })])
    await pages.getByRole('button', { name: /how-to-choose/ }).click()
    await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ by: 'pages', filters: JSON.stringify([{ on: 'address', operator: 'is', value: GUIDE, to: '' }]) })
    await expect(page).toHaveURL(/open=/)
    await expect(page.getByRole('list', { name: 'Filters in use' })).toContainText(GUIDE)
  })
}

test('why anonymized queries can’t be told is said', async ({ page, api }) => {
  fill(api)
  api.anonymizedQueries = { now: null, before: null, points: [], pages: [], pages_total: 0, days: 0, days_asked: 0, days_missing: 0, days_cut: 0, pages_days: 0, counted: 'property', pages_why: '', why: 'For pages, Google leaves anonymized queries out when a country or a device is chosen. Clear those to see them.' }
  await page.goto('/sites/s1/search-console?by=anonymized&country=aus')
  await expect(page.getByText('Clear those to see them.')).toBeVisible()
})
