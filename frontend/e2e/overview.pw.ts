import type { SiteSummary } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { chooseDates } from './dates.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill as fillFigures, numbers, SCREEN } from './search-console-data.ts'

// A site's Overview (decision 0116). Every figure is made up.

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
    const chart = panel(page, 'Performance')
    await expect(chart.getByRole('button', { name: /clicks/i }).first()).toContainText('100')
    await expect(chart.getByRole('button', { name: /clicks/i }).first()).toContainText('20')
    for (const name of [/clicks/i, /impressions/i, /ctr/i, /position/i]) await expect(chart.getByRole('button', { name }).first()).toBeVisible()
    await expect(chart.getByRole('img')).toBeVisible()
    await expect(page.getByText(/3 (to 30 )?Nov/).first()).toBeVisible()
    await expect(panel(page, 'Top opportunities').getByRole('button', { name: /^Optimize/ }).first()).toBeVisible()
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
  await expect(page.getByRole('link', { name: 'See all: Top opportunities' })).toHaveAttribute('href', '/sites/s1/opportunities')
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

test('optimizing starts from here, with the cost first', async ({ page }) => {
  await page.goto('/sites/s1/overview')
  await panel(page, 'Top opportunities').getByRole('button', { name: /^Optimize/ }).first().click()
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
  await expect(panel(page, 'Performance')).toContainText('100')
})

test('before the first day is in, the import and the pages show', async ({ page, api }) => {
  api.performance = { ...api.performance!, chart: null, search: { ...SCREEN.search, state: 'importing', importing: true, days_done: 0, days_total: 480, period: null, before: null } }
  await page.goto('/sites/s1/overview')
  await expect(page.getByText('0 of 480 days')).toBeVisible()
  await expect(panel(page, 'Pages found')).toBeVisible()
})

test('each person chooses which boxes show, and in what order', async ({ page, api }) => {
  await page.goto('/sites/s1/overview')
  const boxes = () => page.getByRole('region').evaluateAll((all) => all.map((r) => r.getAttribute('aria-label')))
  await expect(panel(page, 'Losing clicks')).toBeVisible()
  expect(await boxes()).toEqual(['Performance', 'Top opportunities', 'Top queries', 'Gaining clicks', 'Losing clicks'])
  await page.getByRole('button', { name: 'Customize' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('button', { name: 'Move Performance up' })).toBeDisabled()
  await dialog.getByRole('checkbox', { name: /Top opportunities/ }).uncheck()
  await dialog.getByRole('button', { name: 'Move Losing clicks up' }).click()
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(dialog).toHaveCount(0)
  expect(await boxes()).toEqual(['Performance', 'Top queries', 'Losing clicks', 'Gaining clicks'])
  // Kept for the next visit, where a box that is off asks for nothing.
  api.opportunitiesAsked = []
  await page.reload()
  await expect(panel(page, 'Gaining clicks')).toBeVisible()
  expect(await boxes()).toEqual(['Performance', 'Top queries', 'Losing clicks', 'Gaining clicks'])
  expect(api.opportunitiesAsked).toEqual([])
  await page.getByRole('button', { name: 'Customize' }).click()
  await dialog.getByRole('button', { name: 'Reset' }).click()
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(panel(page, 'Top opportunities')).toBeVisible()
  expect(api.overviewLayout.boxes).toEqual([])
})

for (const width of [390, 1440]) {
  test(`a chart for each figure fits at ${width} px`, async ({ page, api }) => {
    api.overviewLayout = { boxes: [{ name: 'each-figure', shown: true }, { name: 'performance', shown: false }] }
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/overview')
    for (const name of ['Clicks', 'Impressions', 'CTR', 'Position']) await expect(panel(page, name).getByRole('img')).toBeVisible()
    await expect(panel(page, 'Performance')).toHaveCount(0)
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Customize' }).click()
    await expect(page.getByRole('dialog').getByRole('button', { name: 'Save' })).toBeInViewport()
  })
}

test('dates nothing is known of never read as 0', async ({ page, api }) => {
  const { chart, search } = api.performance!
  const nothing = { clicks: 0, impressions: 0, ctr: null, position: null }
  api.performance = {
    ...api.performance!,
    search: { ...search, before: null, missing: { days: 28, first: '2026-11-03', last: '2026-11-30' } },
    chart: { ...chart!, absent: true, now: nothing, before: null, points: chart!.points.map((p) => ({ ...p, now: null, before: null })) },
  }
  await page.goto('/sites/s1/overview')
  await expect(page.getByText('No data for these dates.')).toBeVisible()
  await expect(panel(page, 'Top opportunities')).toBeVisible()
  for (const name of ['Performance', 'Top queries', 'Gaining clicks', 'Losing clicks']) await expect(panel(page, name)).toHaveCount(0)
  expect(api.tablesAsked).toEqual([])
  await page.goto('/sites/s1/search-console')
  await expect(page.getByText('No data for these dates.')).toBeVisible()
  await expect(panel(page, 'Performance')).toHaveCount(0)
})
