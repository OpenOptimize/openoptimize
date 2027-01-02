import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill, VISITS_SCREEN, visits } from './analytics-screen-data.ts'
import { SCREEN } from './search-console-data.ts'

// Google Analytics figures beside search (decision 0144). Every figure is made up.

const { chart } = VISITS_SCREEN
const PERIOD = SCREEN.search.period!

test.beforeEach(({ api }) => {
  fill(api)
  api.visitsBeside = { ...api.pageVisits!, connected: true, now: chart!.now, before: chart!.before, changing: chart!.changing, revenue_unknown: '', missing: 0, short: 0 }
  api.sitePages = {
    ...api.sitePages, total: 2, all: 2, search: structuredClone(SCREEN.search), analytics: true,
    visits: { measures: ['sessions', 'key_events', 'revenue'], currency: 'AUD', revenue_unknown: '', missing: 0, short: 0, compared: true },
    rows: [
      { ...api.visitTables.pages!.rows[0]!.page!, visits: visits(480, { key_events: 40 }), visits_before: visits(390) },
      { ...api.visitTables.pages!.rows[0]!.page!, id: 'page-2', address: 'https://www.example.com/second/', title: 'Second page', visits: null, visits_before: null },
    ],
  }
})

for (const width of [390, 768, 1100, 1440]) {
  test(`the second chart sits under the first at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    const toggle = page.getByRole('button', { name: 'Google Analytics', exact: true })
    await expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(api.besideAsked).toEqual([])
    await toggle.click()
    const under = page.getByRole('region', { name: 'Google Analytics' })
    await expect(under.getByRole('button', { name: 'Sessions' })).toContainText('2,480')
    await expect(under).toContainText('visits from everywhere, not only from Google Search')
    expect(api.besideAsked.at(-1)).toMatchObject({ start: PERIOD.start, end: PERIOD.end })
    await expectNoPageOverflow(page)
    // This browser remembers.
    await page.reload()
    await expect(under).toBeVisible()
  })
}

test('a chart Google Analytics can’t be narrowed to says why instead', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console?country=aus')
  await page.getByRole('button', { name: 'Google Analytics', exact: true }).click()
  await expect(page.getByText('Google Analytics data is hidden because it can’t use these filters')).toBeVisible()
  expect(api.besideAsked).toEqual([])
})

test('a site with no property is told where to choose one', async ({ page, api }) => {
  api.visitsBeside = null
  await page.goto('/sites/s1/search-console')
  await page.getByRole('button', { name: 'Google Analytics', exact: true }).click()
  await expect(page.getByText('This site has no Google Analytics property.')).toBeVisible()
})

test('missing days are said and never shown as none', async ({ page, api }) => {
  Object.assign(api.visitsBeside!, { missing: 2, before: null })
  await page.goto('/sites/s1/search-console')
  await page.getByRole('button', { name: 'Google Analytics', exact: true }).click()
  const under = page.getByRole('region', { name: 'Google Analytics' })
  await expect(under).toContainText('no data for 2 days of these dates')
  await expect(under).toContainText('so there’s no comparison')
})

test('Pages shows visits beside search, and a page without data has a dash', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('columnheader', { name: 'Sessions' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'Key events' })).toBeVisible()
  const rows = page.getByRole('row')
  await expect(rows.nth(1)).toContainText('480')
  await expect(rows.nth(2).getByRole('cell').filter({ hasText: /^–$/ })).not.toHaveCount(0)
  await page.getByRole('columnheader', { name: 'Sessions' }).getByRole('button').click()
  await expect(page).toHaveURL(/sort=sessions/)
})

test('without a property Pages has none of its columns', async ({ page, api }) => {
  Object.assign(api.sitePages, { analytics: false, visits: null })
  await page.setViewportSize({ width: 1600, height: 900 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('columnheader', { name: 'Clicks' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'Sessions' })).toHaveCount(0)
})

test('a page’s panel has its visits on the same dates', async ({ page, api }) => {
  await page.goto('/sites/s1/pages')
  await page.getByRole('row').nth(1).getByRole('button').first().click()
  const under = page.getByRole('region', { name: 'Google Analytics' })
  await expect(under).toContainText('Google doesn’t say which query')
  await expect(under.getByRole('button', { name: 'Sessions' })).toContainText('2,480')
  expect(api.besideAsked.at(-1)).toMatchObject({ page: api.sitePages.rows[0]!.id, start: PERIOD.start, end: PERIOD.end })
})
