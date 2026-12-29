import type { Performance, PerformanceRow, PerformanceTable, SitePageRow } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// The Search Console screen (decision 0113). Every figure is made up.

const numbers = (clicks: number, impressions: number, position: number | null) => ({ clicks, impressions, ctr: impressions ? clicks / impressions : null, position })
const day = (n: number) => new Date(Date.UTC(2026, 10, n)).toISOString().slice(0, 10)
const own = (n: number, more: Partial<SitePageRow> = {}): SitePageRow => ({
  id: `page-${n}`, address: `https://www.example.com/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, brief: null,
  keyword: `gutter care ${n}`, keyword_source: 'suggested', keyword_better: '', keyword_position: null, keyword_shared: false,
  score: null, score_at: null, score_old: false, score_error: '', paid: false, now: numbers(20, 400, 4), before: numbers(12, 300, 6), queries: null, ...more,
})
const row = (name: string, clicks: number, was: number, more: Partial<PerformanceRow> = {}): PerformanceRow => ({ name, short: '', now: numbers(clicks, clicks * 30 + 40, 4.2), before: numbers(was, was * 30 + 40, 6.1), address: '', page: null, ...more })
const table = (by: PerformanceTable['by'], rows: PerformanceRow[], more: Partial<PerformanceTable> = {}): PerformanceTable => ({ by, rows, total: rows.length, page: 1, page_size: 50, clicks: 60, counted: 'property', absent: false, partial: false, bands: null, cost: 0.03, cost_paid: 0.005, ...more })
const SCREEN: Performance = {
  search: {
    state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', range: '28', compare: 'previous', ranges: ['28', '91', '487', 'all'], compares: ['previous', 'last_year'],
    period: { start: day(3), end: day(30) }, before: { start: '2026-10-06', end: '2026-11-02' }, missing: null, partial: false,
  },
  type: 'web', position: true, lists: ['queries', 'pages', 'countries', 'devices', 'dates'],
  types: [{ id: 'web', part_of: null }, { id: 'web-ai', part_of: 'web' }, { id: 'multimodal', part_of: null }, { id: 'image', part_of: null }],
  countries: [['aus', 'AU'], ['nzl', 'NZ'], ['zzz', '']],
  chart: {
    now: numbers(100, 3900, 5.2), before: numbers(80, 3600, 6), counted: 'property', absent: false,
    points: Array.from({ length: 28 }, (_, n) => ({ start: day(n + 3), end: day(n + 3), now: n === 9 ? null : numbers(3 + (n % 5), 100 + n * 3, 5 + (n % 3)), before: numbers(2 + (n % 4), 90 + n, 6), before_start: day(n - 25), before_end: day(n - 25), part: false })),
    changing: [{ day: '2026-12-01', ...numbers(2, 60, 5) }, { day: '2026-12-02', ...numbers(1, 30, 5) }],
  },
}

function fill(api: MockApi) {
  api.sites = [{
    id: 's1', name: 'Example', home: 'https://www.example.com/', is_default: true, scopes: [{ host: 'www.example.com', path: '/', kind: 'include' }], markets: [{ country: 'AU', language: 'en', is_primary: true }],
    sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z', page_count: 120, read_cost_max: 0, find_status: 'done', find_error: '', find_problems: [], found_at: null,
    index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false, limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
  }]
  api.performance = structuredClone(SCREEN)
  api.performanceTables = {
    queries: table('queries', [
      row('gutter cleaning', 30, 20, { address: own(1).address, page: own(1) }), row('how to clean gutters without a ladder', 18, 25, { address: own(2).address, page: own(2) }),
      row('gutter guard', 12, 12, { address: 'https://www.example.com/shop/' }),
    ], { bands: { 3: 4, 10: 11, 20: 6, more: 2 }, total: 120 }),
    pages: table('pages', [row(own(1).address, 30, 20, { address: own(1).address, page: own(1) }), row('https://www.example.com/shop/', 9, 4, { address: 'https://www.example.com/shop/' })]),
    countries: table('countries', [row('aus', 50, 40, { short: 'AU' }), row('zzz', 1, 0)]),
    devices: table('devices', [row('mobile', 60, 40), row('desktop', 20, 25)]),
    dates: table('dates', [row(day(30), 4, 3), row(day(29), 6, 2)]),
  }
  api.queryDetail = { now: numbers(30, 900, 4.2), before: numbers(20, 700, 6), points: SCREEN.chart!.points, pages: [row(own(1).address, 28, 20, { page: own(1) }), row('https://www.example.com/shop/', 2, 1)] }
  api.sitePage = { points: SCREEN.chart!.points, searches: [{ query: 'gutter cleaning', ...numbers(20, 400, 3.1) }] }
}

test.beforeEach(({ api }) => fill(api))

for (const width of [390, 768, 1100, 1440]) {
  test(`one chart over one table at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    const chart = page.getByRole('region', { name: 'Performance' })
    await expect(chart.getByRole('button', { name: 'Total clicks' })).toHaveAttribute('aria-pressed', 'true')
    await expect(chart.getByRole('img')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'gutter cleaning', exact: true })).toBeVisible()
    await expect(page.getByText('Google hides the queries behind 40 of 100 clicks.')).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('each tile turns its line on or off, and one always stays', async ({ page }) => {
  await page.goto('/sites/s1/search-console')
  const chart = page.getByRole('region', { name: 'Performance' })
  await expect(chart.locator('[data-line]')).toHaveCount(2)
  await chart.getByRole('button', { name: 'Average position' }).click()
  await expect(chart.locator('[data-line]')).toHaveCount(3)
  for (const name of ['Total clicks', 'Total impressions', 'Average position']) await chart.getByRole('button', { name }).click()
  await expect(chart.locator('[data-line="position"]')).toHaveCount(1)
})

test('the chart is read with the arrow keys, and days that may change are dotted', async ({ page }) => {
  await page.goto('/sites/s1/search-console')
  const chart = page.getByRole('region', { name: 'Performance' })
  await expect(chart.locator('[data-line="clicks"] [data-changing]')).toHaveCount(2)
  await chart.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('3 Nov 2026: Clicks 3, was 2. Impressions 100, was 90')
  for (let n = 0; n < 9; n++) await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('12 Nov 2026: missing')
  for (let n = 0; n < 30; n++) await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('2 Dec 2026: Clicks 1. Impressions 30. May still change')
})

test('the search type changes everything, in Google’s words', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console?country=aus')
  await page.getByRole('button', { name: 'Search type: Web: text-based' }).click()
  await expect(page.getByRole('group', { name: 'Search type' }).getByRole('button')).toHaveText(['Web: text-based', 'Generative AI', 'Web: multimodal', 'Image'])
  await page.getByRole('button', { name: 'Web: Generative AI' }).click()
  await expect(page.getByRole('group', { name: 'List' }).getByRole('button')).toHaveText(['Pages', 'Countries', 'Devices', 'Dates'])
  await expect(page.getByRole('button', { name: 'Average position' })).toHaveCount(0)
  await expect(page.getByRole('columnheader', { name: 'Position' })).toHaveCount(0)
  await expect.poll(() => api.performanceAsked.at(-1)).toMatchObject({ type: 'web-ai', country: 'aus' })
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ type: 'web-ai', country: 'aus', by: 'pages' })
})

test('dates, country and device are asked of the chart and the table', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console')
  await page.getByLabel('Dates', { exact: true }).selectOption('Last 16 months')
  await page.getByLabel('Compare with').selectOption('No comparison')
  await page.getByLabel('Country').selectOption('New Zealand')
  await page.getByLabel('Device').selectOption('Mobile')
  const wanted = { range: '487', compare: 'none', country: 'nzl', device: 'mobile' }
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual(wanted)
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject(wanted)
})

test('filters changed faster than the screen can draw all stick', async ({ page, api, browserName }) => {
  test.skip(browserName !== 'chromium', 'only Chromium can be slowed down')
  await page.goto('/sites/s1/search-console')
  await expect(page.getByLabel('Country')).toBeVisible()
  const slow = await page.context().newCDPSession(page)
  await slow.send('Emulation.setCPUThrottlingRate', { rate: 20 })
  await page.getByLabel('Dates', { exact: true }).selectOption('Last 16 months')
  await page.getByLabel('Compare with').selectOption('No comparison')
  await page.getByLabel('Country').selectOption('New Zealand')
  await page.getByLabel('Device').selectOption('Mobile')
  // Whether they stick is settled by now. How long so slow a browser takes to ask for them is not the point.
  await slow.send('Emulation.setCPUThrottlingRate', { rate: 1 })
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual({ range: '487', compare: 'none', country: 'nzl', device: 'mobile' })
})

test('a country leads to its queries', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console?by=countries')
  await expect(page.getByRole('button', { name: 'Unknown' })).toBeVisible()
  await page.getByRole('button', { name: 'Australia' }).click()
  await expect(page.getByRole('button', { name: 'Queries' })).toHaveAttribute('aria-pressed', 'true')
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ by: 'queries', country: 'aus' })
})

test('the table is narrowed, and starts again on another list', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console')
  await page.getByLabel('Position', { exact: true }).selectOption('4 to 10 (11)')
  await page.getByLabel('Show', { exact: true }).selectOption('Declining')
  await page.getByLabel('Search queries').fill('gutter')
  await page.getByRole('button', { name: 'Filters' }).click()
  await page.getByRole('button', { name: 'Add filter' }).click()
  await page.getByRole('textbox', { name: 'Value' }).fill('ladder')
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ band: '10', show: 'declining', q: 'gutter', filters: JSON.stringify([{ on: 'name', operator: 'contains', value: 'ladder', to: '' }]) })
  await page.keyboard.press('Escape')
  await expect(page.getByRole('list', { name: 'Filters in use' })).toHaveText('Query contains ladder')
  // Part of the list, so nothing can be said of what Google hides.
  await expect(page.getByText('Google hides')).toHaveCount(0)
  await page.getByRole('group', { name: 'List' }).getByRole('button', { name: 'Pages' }).click()
  await expect.poll(() => api.tablesAsked.at(-1)).toEqual({ type: 'web', by: 'pages' })
  await expect(page.getByLabel('Search URLs')).toHaveValue('')
})

for (const width of [390, 1440]) {
  test(`a query opens its own chart and pages at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    await page.getByRole('button', { name: 'gutter cleaning', exact: true }).click()
    const panel = page.getByRole('complementary', { name: 'Details for gutter cleaning' })
    await expect(panel.getByRole('region', { name: 'Performance' })).toBeVisible()
    await expect(panel.getByRole('listitem')).toHaveCount(2)
    await panel.getByRole('button', { name: /^Optimise/ }).click()
    await expect(page.getByRole('dialog')).toContainText('Optimise this page')
    await page.keyboard.press('Escape')
    await panel.getByRole('button', { name: 'Close' }).click()
    await expect(page.getByRole('button', { name: 'gutter cleaning', exact: true })).toBeFocused()
    await expectNoPageOverflow(page)
  })
}

test('a page opens the same panel as on Pages', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/search-console?by=pages')
  await page.getByRole('button', { name: own(1).title, exact: true }).click()
  await expect(page.getByRole('complementary', { name: /^Details/ })).toContainText('Target keyword')
  await expect(page.getByRole('link', { name: '/shop/', exact: true })).toBeVisible()
})

test('what isn’t in yet is said', async ({ page, api }) => {
  Object.assign(api.performance!.search, { importing: true, days_done: 3, days_total: 90 })
  api.performanceTables.queries = table('queries', [], { absent: true })
  await page.goto('/sites/s1/search-console?country=aus&device=mobile')
  await expect(page.getByRole('progressbar', { name: 'Import' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Queries by country and device are still importing' })).toBeVisible()
  api.performance = { ...SCREEN, chart: null, search: { ...SCREEN.search, state: 'connect' } }
  await page.reload()
  await expect(page.getByRole('link', { name: 'Connect Search Console' })).toBeVisible()
})

test('it is only in the menu for owners and admins', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/search-console')
  await expect(page.getByRole('navigation', { name: 'Example' }).getByRole('link')).toHaveText(['Opportunities', 'Pages', 'Search Console'])
  api.role = 'member'
  await page.reload()
  await expect(page.getByRole('navigation', { name: 'Example' }).getByRole('link')).toHaveText(['Pages'])
  await expect(page.getByRole('heading', { name: 'Only owners and admins can see Search Console' })).toBeVisible()
})
