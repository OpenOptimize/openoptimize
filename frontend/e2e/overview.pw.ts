import type { SiteSummary } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { chooseDates } from './dates.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill as fillFigures, numbers, SCREEN } from './search-console-data.ts'

// A site's Overview, and All sites (decision 0116). Every figure is made up.

const summary = (more: Partial<SiteSummary> = {}): SiteSummary => ({ pages: 120, scored: 14, search: SCREEN.search, now: numbers(100, 3900, 5.2), before: numbers(80, 3600, 6), opportunities: 3, ...more })
function fill(api: MockApi) {
  fillFigures(api)
  fillOpportunities(api)
  api.summary = summary()
}
test.beforeEach(({ api }) => fill(api))
const panel = (page: import('@playwright/test').Page, name: string) => page.getByRole('region', { name, exact: true })

for (const width of [390, 768, 1100, 1440]) {
  test(`how the site is doing and what to do next fit at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1')
    await expect(page).toHaveURL('/sites/s1/overview')
    await expect(panel(page, 'Clicks')).toContainText('100')
    await expect(panel(page, 'Clicks')).toContainText('20')
    for (const name of ['Clicks', 'Impressions', 'CTR', 'Position']) await expect(panel(page, name).getByRole('img')).toBeVisible()
    await expect(page.getByText(/3 (to 30 )?Nov/).first()).toBeVisible()
    await expect(panel(page, 'Pages to work on').getByRole('button', { name: /^Optimise/ }).first()).toBeVisible()
    await expect(panel(page, 'Top queries').getByRole('row')).toHaveCount(4)
    await expectNoPageOverflow(page)
  })
}

test('each list asks the screen it leads to, with the same dates', async ({ page, api }) => {
  await page.goto('/sites/s1/overview')
  await expect(panel(page, 'Gaining clicks')).toBeVisible()
  await chooseDates(page, { compare: 'last_year' })
  await expect.poll(() => api.tablesAsked.filter((t) => t.compare === 'last_year').map((t) => `${t.by} ${t.show ?? ''}`.trim()).sort()).toEqual(['pages declining', 'pages growing', 'queries'])
  await expect(page.getByRole('link', { name: 'See all: Losing clicks' })).toHaveAttribute('href', '/sites/s1/search-console?compare=last_year&by=pages&show=declining')
  await expect(page.getByRole('link', { name: 'See all: Pages to work on' })).toHaveAttribute('href', '/sites/s1/opportunities')
  await panel(page, 'Top queries').getByRole('link', { name: 'gutter guard' }).click()
  await expect(page).toHaveURL('/sites/s1/search-console?compare=last_year&open=gutter%20guard')
})

test('without a comparison nothing is said to gain or lose', async ({ page, api }) => {
  api.performance!.search.before = null
  api.performance!.chart!.before = null
  await page.goto('/sites/s1/overview?compare=none')
  await expect(panel(page, 'Top queries')).toBeVisible()
  await expect(panel(page, 'Gaining clicks')).toHaveCount(0)
})

test('optimising starts from here, with the cost first', async ({ page }) => {
  await page.goto('/sites/s1/overview')
  await panel(page, 'Pages to work on').getByRole('button', { name: /^Optimise/ }).first().click()
  await expect(page.getByRole('dialog')).toContainText('$0.03')
})

test('without Search Console it counts the pages and offers to connect', async ({ page, api }) => {
  api.performance = { ...api.performance!, chart: null, search: { ...SCREEN.search, state: 'connect', period: null, before: null } }
  await page.goto('/sites/s1/overview')
  await expect(page.getByRole('link', { name: 'Connect Search Console' })).toBeVisible()
  await expect(panel(page, 'Pages found')).toContainText('120')
  await expect(panel(page, 'Pages scored')).toContainText('14')
  await panel(page, 'Pages scored').getByRole('link').click()
  await expect(page.getByText('Content score at least 0').first()).toBeVisible()
})

test('an import shows how far it has got, with the days already in', async ({ page, api }) => {
  api.performance!.search = { ...SCREEN.search, importing: true, days_done: 40, days_total: 480 }
  await page.goto('/sites/s1/overview')
  await expect(page.getByText('40 of 480 days')).toBeVisible()
  await expect(panel(page, 'Clicks')).toContainText('100')
})

test('before the first day is in, the import and the pages show', async ({ page, api }) => {
  api.performance = { ...api.performance!, chart: null, search: { ...SCREEN.search, state: 'importing', importing: true, days_done: 0, days_total: 480, period: null, before: null } }
  await page.goto('/sites/s1/overview')
  await expect(page.getByText('0 of 480 days')).toBeVisible()
  await expect(panel(page, 'Pages found')).toBeVisible()
})

test('All sites shows how each is doing and where its import is', async ({ page, api }) => {
  api.sites = [api.sites[0]!, { ...api.sites[0]!, id: 's2', name: 'Second', is_default: false }]
  await page.goto('/sites')
  const row = page.getByRole('row', { name: /Second/ })
  await expect(row).toContainText('100')
  await expect(row).toContainText('Up to')
  await expect(row.getByRole('link', { name: '3 opportunities for Second' })).toHaveAttribute('href', '/sites/s2/opportunities')
  api.summary = summary({ now: null, before: null, opportunities: null, search: { ...SCREEN.search, state: 'importing', importing: true, days_done: 12, days_total: 480, period: null, before: null } })
  await page.reload()
  await expect(row).toContainText('12 of 480 days')
  await page.setViewportSize({ width: 390, height: 844 })
  await expectNoPageOverflow(page)
})
