import type { BingSite } from '../src/lib/types.ts'
import { DESKTOPS, expect, expectNoPageOverflow, PHONES, test } from './fixtures.ts'
import type { MockApi } from './mock-api.ts'
import { SITE } from './opportunities-data.ts'

// Bing Webmaster Tools keys in Settings → Integrations, and a site's Bing site (decision 0180).

const URL = 'https://www.a-rather-long-made-up-address.example.com/en-au/'

const held: BingSite = {
  id: 'bing-1',
  url: URL,
  status: 'done',
  error: '',
  total: 40,
  done: 40,
  waiting_until: null,
  imported_at: '2026-12-30T02:00:00Z',
  asked: true,
  automatic: true,
  next_due: '2026-12-31T18:00:00Z',
  shared: 0,
  covers_more: true,
  totals: { days: 160, first: '2026-07-01', last: '2026-12-28', missing: 21 },
  searches: { dates: 24, first: '2026-07-05', last: '2026-12-27', grain: 'week' },
  crawl_days: 180,
  linked_pages: 12,
  lists: [{ method: 'GetFeeds', rows: 0, error: '', asked: '2026-12-30T02:00:00Z' }],
  skipped: 3,
}

function fill(api: MockApi) {
  api.bingKeys = [
    { id: 'k1', name: 'Marketing', added: '2026-12-01T00:00:00Z', added_by: 'Sam Owner', problem: '' },
    { id: 'k2', name: '', added: '2026-11-01T00:00:00Z', added_by: '', problem: 'refused' },
  ]
  api.sites = [structuredClone(SITE)]
  api.bingFound = [{ url: URL, key_id: 'k1', verified: true, sites: [{ id: 's1', name: 'Example' }], matches: true, kept: false }]
}

for (const width of [PHONES[2], DESKTOPS[0].width]) {
  test(`keys and the sites they read fit at ${width}`, async ({ page, api }) => {
    fill(api)
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/settings/integrations')
    const section = page.getByRole('region', { name: 'Bing Webmaster Tools' })
    await expect(section.getByRole('list', { name: 'Sites at Bing' })).toContainText('Used by Example')
    await expect(section.getByText('Bing no longer accepts this key')).toBeVisible()
    await expectNoPageOverflow(page)
    await section.getByRole('button', { name: 'Add API key' }).click()
    await expect(page.getByRole('dialog').getByLabel('API key')).toHaveAttribute('type', 'password')
    await expectNoPageOverflow(page)
  })
}

const figures = (clicks: number, impressions: number, position: number | null = null) => ({ clicks, impressions, ctr: clicks / impressions, position })
const day = (n: number) => `2026-12-${String(n).padStart(2, '0')}`
const points = Array.from({ length: 28 }, (_, n) => ({ start: day(n + 1), end: day(n + 1), now: figures(20 + (n % 7) * 4, 900 + n * 10), before: figures(18 + (n % 5) * 3, 800), before_start: null, before_end: null, part: false }))
const PAGE = `${URL}a-guide-with-a-long-address-that-has-to-be-cut/`

function fillScreen(api: MockApi) {
  fill(api)
  const period = { start: day(1), end: day(28) }
  api.bingScreen = {
    search: { state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', range: '28', compare: 'previous', spans: { '28': period }, first: '2026-07-01', last: day(28), empty: [], period, before: { start: '2026-11-03', end: '2026-11-30' }, missing: null, partial: false },
    url: URL,
    covers_more: true,
    lists_grain: 'week',
    chart: { now: figures(880, 28_980), before: figures(672, 22_400), points, uneven: false, grain: 'day' },
  }
  api.bingTable = { by: 'queries', total: 2, page: 1, page_size: 50, compared: true, rows: [
    { name: 'how to keep a sourdough starter alive over a long holiday', now: figures(120, 2400, 3.4), before: figures(90, 2000, 5.1), page_id: null },
    { name: 'starter', now: figures(4, 300), before: null, page_id: null },
  ] }
  api.bingOne = { name: 'starter', page_id: null, now: figures(4, 300, 8), points: points.slice(0, 4), rows: [{ name: PAGE, now: figures(4, 300, 8), page_id: 'p1' }] }
}

for (const width of [PHONES[2], DESKTOPS[0].width]) {
  test(`the Bing screen fits at ${width}`, async ({ page, api }) => {
    fillScreen(api)
    await page.setViewportSize({ width, height: 900 })
    await page.goto(`/sites/${SITE.id}/bing`)
    await expect(page.getByRole('region', { name: 'Performance' })).toContainText('880')
    await expect(page.getByText('which takes in more than this site')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'starter', exact: true }).click()
    const panel = page.getByRole('complementary', { name: 'Details for starter' })
    await expect(panel.getByRole('link', { name: 'Open page' })).toHaveAttribute('href', /\/pages\?q=.+&open=p1$/)
    await expectNoPageOverflow(page)
  })
}

function fillCrawl(api: MockApi) {
  fillScreen(api)
  const days = Array.from({ length: 30 }, (_, n) => ({ day: day(n + 1), in_index: 400 + n, in_links: 90, crawled: 30 + (n % 6) * 5, errors: n % 4 })).filter((_, n) => n !== 12)
  api.bingCrawl = {
    days,
    latest: days.at(-1)!,
    note: '',
    given: { crawled: 29, errors: 29, code_2xx: 29, code_301: 29, code_302: 29, code_4xx: 29, code_5xx: 29, other_codes: 29, blocked_by_robots: 2, dns_failures: 29, timeouts: 0 },
    totals: { crawled: 1200, errors: 44, code_2xx: 1100, code_301: 40, code_302: 8, code_4xx: 36, code_5xx: 8, other_codes: 0, blocked_by_robots: 3, dns_failures: 0, timeouts: null },
    sitemaps: [{ url: `${URL}sitemap.xml`, parent: '', status: 'Success', url_count: 420, last_crawled: day(20) }],
  }
  api.bingIssues = { note: '', total: 1, page: 1, page_size: 50, rows: [{ address: PAGE, http_code: 404, issues: ['Client error (4xx)'], in_links: 12, first_seen: '2026-12-02T00:00:00Z', page_id: 'p1' }] }
  api.bingLinks = { note: '', total: 1, page: 1, page_size: 50, rows: [{ address: PAGE, count: 12, page_id: 'p1' }] }
  api.bingSources = { total: 1, rows: [{ source: 'https://another-made-up-site.example.net/a-long-list-of-things-worth-reading', anchor: 'a long guide to keeping a starter', first_seen: '2026-12-02T00:00:00Z', last_seen: '2026-12-28T00:00:00Z' }] }
}

for (const width of [PHONES[2], DESKTOPS[0].width]) {
  test(`Bing crawling and links fit at ${width}`, async ({ page, api }) => {
    fillCrawl(api)
    await page.setViewportSize({ width, height: 900 })
    await page.goto(`/sites/${SITE.id}/bing?view=crawl`)
    await expect(page.getByRole('region', { name: 'Crawling' })).toContainText('1,200')
    await expect(page.getByText('Client error (4xx), status 404')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Links' }).click()
    await page.getByRole('button', { name: /12 links/ }).click()
    await expect(page.getByText('a long guide to keeping a starter')).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

for (const width of [PHONES[2], DESKTOPS[0].width]) {
  test(`Bing beside Google fits at ${width}`, async ({ page, api }) => {
    fillScreen(api)
    const row = { query: 'starter', bing: figures(4, 300, 3.2), google: figures(1, 900, 24.6) }
    api.bingBeside = { start: day(1), end: day(28), google: true, note: '', notes: [], compared: 8, bing_only: 3, bing: [row], bing_total: 1, other: [], other_total: 0 }
    await page.setViewportSize({ width, height: 900 })
    await page.goto(`/sites/${SITE.id}/bing?view=google`)
    await expect(page.getByRole('region', { name: 'Page one on Bing, not on Google' })).toContainText('24.6')
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'starter', exact: true }).click()
    await expect(page.getByRole('complementary', { name: 'Details for starter' })).toBeVisible()
  })
}

test('a site with no Bing site is told where to choose one', async ({ page, api }) => {
  fill(api)
  api.bingScreen = { search: { state: 'connect', importing: false, days_done: 0, days_total: 0, problem: '', range: '', compare: '', spans: {}, first: null, last: null, empty: [], period: null, before: null, missing: null, partial: false }, url: '', covers_more: false, lists_grain: '', chart: null }
  await page.goto(`/sites/${SITE.id}/bing`)
  await expect(page.getByRole('link', { name: 'Choose Bing site' })).toBeVisible()
})

test('a site shows what Bing gave and what is missing', async ({ page, api }) => {
  fill(api)
  await page.goto('/settings/sites')
  const first = page.getByRole('button', { name: /^Bing for / }).first()
  await expect(first).toBeVisible()
  api.bingSites[SITE.id] = held
  await first.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('by week')).toBeVisible()
  await expect(dialog.getByText('No total for 21 days in between')).toBeVisible()
  await expectNoPageOverflow(page)
})

test('new figures can be asked for on the screen itself, and a refusal is said', async ({ page, api }) => {
  fillScreen(api)
  let asked = 0
  await page.route(`**/api/sites/${SITE.id}/bing/import`, async (route) => {
    asked += 1
    if (asked === 1) return route.fulfill({ status: 400, json: { detail: 'Bing is busy.' } })
    api.bingScreen!.search.importing = true
    return route.fulfill({ json: {} })
  })
  await page.goto(`/sites/${SITE.id}/bing`)
  await page.getByRole('button', { name: 'Import', exact: true }).click()
  await expect(page.getByText('Bing is busy.')).toBeVisible()
  await page.getByRole('button', { name: 'Import', exact: true }).click()
  const going = page.getByRole('button', { name: 'Importing…' })
  await expect(going).toBeFocused()
  await expect(page.getByText('Bing is busy.')).toHaveCount(0)
  await going.click({ force: true })
  expect(asked).toBe(2)
  await expectNoPageOverflow(page)
})
