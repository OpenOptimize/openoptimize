import type { SitePageList, SitePageRow } from '../src/lib/types.ts'
import { BRIEF_ID, type MockApi } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// A site's Pages screen and its place in the menu (decision 0110). Every figure is made up.

const numbers = (clicks: number, impressions: number, position: number | null) => ({ clicks, impressions, ctr: impressions ? clicks / impressions : null, position })
const page = (n: number, more: Partial<SitePageRow> = {}): SitePageRow => ({
  id: `page-${n}`, address: `https://www.example.com/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, brief: null,
  keyword: `gutter care ${n}`, keyword_source: 'suggested', keyword_better: '', keyword_position: 4, keyword_shared: false,
  score: null, score_at: null, score_old: false, score_error: '', score_refused: false, paid: false,
  now: numbers(120 - n * 9, 4000 - n * 300, 3.4 + n), before: numbers(100, 3500, 5), queries: 40 - n, ...more,
})
const day = (n: number) => new Date(Date.UTC(2026, 10, n)).toISOString().slice(0, 10)
const LIST: SitePageList = {
  rows: [page(1), page(2, { brief: BRIEF_ID }), page(3, { title: '' }), page(4, { now: numbers(0, 0, null), before: numbers(3, 40, 9), queries: 0 })],
  total: 120, all: 120, unread: 1, page: 1, page_size: 50, cost: 0.03, cost_paid: 0.005, scoring: null,
  search: {
    state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', range: '28', compare: 'previous', spans: { 7: { start: day(24), end: day(30) }, 28: { start: day(3), end: day(30) }, 91: { start: '2026-09-01', end: day(30) }, last_month: { start: '2026-10-01', end: '2026-10-31' }, 487: { start: '2025-08-01', end: day(30) }, all: { start: '2025-06-01', end: day(30) } }, first: '2025-06-01', last: day(30), empty: ['2026-11-12'],
    period: { start: day(3), end: day(30) }, before: { start: '2026-10-06', end: '2026-11-02' }, missing: null, partial: false,
  },
}

async function addSite(api: MockApi, name = 'Example') {
  const n = api.sites.length + 1
  api.sites.push({
    id: `s${n}`, name, home: 'https://www.example.com/', is_default: n === 1, scopes: [{ host: 'www.example.com', path: '/', kind: 'include' }], markets: [{ country: 'AU', language: 'en', is_primary: true }],
    sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z', page_count: 120, read_cost_max: 0, find_status: 'done', find_error: '', find_problems: [], found_at: null,
    index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false, limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
  })
}

test.beforeEach(async ({ api }) => {
  await addSite(api)
  api.sitePages = structuredClone(LIST)
  api.sitePage = {
    points: Array.from({ length: 28 }, (_, n) => ({ start: day(n + 3), end: day(n + 3), now: n === 9 ? null : numbers(3 + (n % 5), 100 + n * 3, 4), before: numbers(2 + (n % 4), 90, 5), before_start: day(n - 25), before_end: day(n - 25), part: false })),
    searches: [{ query: 'gutter cleaning', ...numbers(20, 400, 3.1) }, { query: 'how to clean gutters', ...numbers(9, 300, 6) }],
  }
})

test('the menu opens the site, changes to another and lists them all', async ({ page, api }) => {
  await addSite(api, 'Second')
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/briefs')
  await page.getByRole('navigation', { name: 'Example' }).getByRole('link', { name: 'Pages' }).click()
  await expect(page).toHaveURL('/sites/s1/pages')
  await page.getByRole('button', { name: 'Site: Example. Change site' }).click()
  await page.getByRole('button', { name: 'Second' }).click()
  await expect(page).toHaveURL('/sites/s2/pages')
  // Kept to on other screens, and after coming back.
  await page.getByRole('link', { name: 'Briefs', exact: true }).click()
  await page.reload()
  await page.getByRole('button', { name: 'Site: Second. Change site' }).click()
  await page.getByRole('button', { name: 'All sites', exact: true }).click()
  await expect(page.getByRole('row')).toHaveCount(3)
  await page.getByRole('row', { name: /Example/ }).first().getByRole('link', { name: 'Example' }).click()
  await expect(page).toHaveURL('/sites/s1/overview')
})

test('a site has its icon in the menu and the list of sites, or its first letter', async ({ page, api }) => {
  await addSite(api, 'Shop')
  Object.assign(api.sites[1]!, { home: 'https://shop.example.org/' })
  api.icons = ['example.com']
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites')
  await expect(page.getByRole('button', { name: /^Site: Example/ }).locator('img')).toBeVisible()
  await expect(page.getByRole('row', { name: /Example/ }).locator('img')).toBeVisible()
  await expect(page.getByRole('row', { name: /Shop/ }).locator('img')).toHaveCount(0)
  await expect(page.getByRole('row', { name: /Shop/ }).getByText('S', { exact: true })).toBeVisible()
})

test('one site opens right away, and without one there is a way to add it', async ({ page, api }) => {
  await page.goto('/sites')
  await expect(page).toHaveURL('/sites/s1/overview')
  api.sites = []
  await page.goto('/briefs')
  await page.getByRole('link', { name: 'Add site' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
})

for (const width of [390, 768, 1100, 1440]) {
  test(`the list and a page fit at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/sites/s1/pages')
    await expect(page.getByRole('heading', { name: 'Pages' })).toBeVisible()
    const title = page.getByRole('button', { name: /part 1/ }).first()
    await expect(title).toBeVisible()
    await expectNoPageOverflow(page)
    await title.click()
    const panel = page.getByRole('complementary', { name: /^Details for/ })
    await expect(panel.getByText('gutter cleaning')).toBeVisible()
    await expect(panel.getByRole('img', { name: /^Clicks, / })).toBeVisible()
    await expectNoPageOverflow(page)
    await page.keyboard.press('Escape')
    await expect(panel).toHaveCount(0)
    await expect(title).toBeFocused()
  })
}

test('it is searched, sorted, filtered and paged by the server, and kept in the URL', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages')
  await page.getByRole('button', { name: 'Impressions' }).click()
  await expect.poll(() => api.pagesAsked.at(-1)).toMatchObject({ sort: 'impressions', direction: 'desc' })
  await page.getByRole('button', { name: 'Impressions' }).click()
  await expect.poll(() => api.pagesAsked.at(-1)).toMatchObject({ direction: 'asc' })
  await page.getByRole('button', { name: 'Next page' }).click()
  await expect.poll(() => api.pagesAsked.at(-1)).toMatchObject({ page: '2' })
  await page.getByLabel('Search pages').fill('gutter')
  await expect.poll(() => api.pagesAsked.at(-1)).toMatchObject({ q: 'gutter' })
  // A new search starts from the first page.
  expect(api.pagesAsked.at(-1)).not.toHaveProperty('page')
  await page.getByRole('button', { name: 'Filters' }).click()
  await page.getByRole('button', { name: 'Losing clicks' }).click()
  await page.getByRole('button', { name: 'Add filter' }).click()
  await page.getByRole('group', { name: 'Filter 2' }).getByLabel('Value').fill('/guides/')
  const used = [{ on: 'clicks_change', operator: 'at_most', value: '-1', to: '' }, { on: 'address', operator: 'contains', value: '/guides/', to: '' }]
  await expect.poll(() => JSON.parse(api.pagesAsked.at(-1)!.filters ?? '[]')).toEqual(used)
  await page.keyboard.press('Escape')
  await page.reload()
  await expect(page.getByRole('list', { name: 'Filters in use' }).getByRole('listitem')).toHaveCount(2)
  const file = new URL((await openMore(page))!, 'http://x')
  expect(file.pathname).toBe('/api/sites/s1/pages.csv')
  expect(JSON.parse(file.searchParams.get('filters')!)).toEqual(used)
})

async function openMore(page: import('@playwright/test').Page) {
  await page.getByRole('button', { name: 'More', exact: true }).click()
  return page.getByRole('link', { name: 'Export to CSV' }).getAttribute('href')
}

test('Optimize says the cost and asks for a brief for the page', async ({ page, api }) => {
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('link', { name: /^Continue/ })).toHaveAttribute('href', `/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: /^Optimize .*part 1/ }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel('Target keyword')).toHaveValue('gutter care 1')
  await expect(dialog.getByText('Up to US$0.03')).toBeVisible()
  await dialog.getByRole('button', { name: 'Build brief' }).click()
  await expect.poll(() => api.briefsAsked).toEqual([{ keyword: 'gutter care 1', country: 'AU', language: 'en', site: 's1', page: 'page-1' }])
})

test('a target keyword is picked from the queries or typed, and can be let go', async ({ page, api }) => {
  api.sitePages.rows[1]!.keyword_shared = true
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByText('Used on another page')).toHaveCount(1)
  const button = page.getByRole('button', { name: /^(Change|Add a) target keyword for .*part 1/ })
  const dialog = page.getByRole('dialog')
  await button.click()
  await dialog.getByRole('radio', { name: 'how to clean gutters' }).check()
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(button).toHaveAccessibleName(/how to clean gutters, chosen by a person$/)
  await page.getByRole('button', { name: 'Columns' }).click()
  await page.getByRole('checkbox', { name: 'Keyword position' }).check()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('row', { name: /part 1/ }).getByRole('cell').last()).toHaveText('6.0')
  await button.click()
  await expect(dialog.getByRole('radio', { name: 'how to clean gutters' })).toBeChecked()
  await dialog.getByLabel('Type a keyword').fill('clean my gutters')
  await page.keyboard.press('Enter')
  await expect(button).toHaveAccessibleName(/: clean my gutters, chosen by a person$/)
  await button.click()
  await dialog.getByRole('button', { name: 'Use the suggested keyword' }).click()
  await expect(button).toHaveAccessibleName(/: gutter cleaning$/)
})

const scored = (score: number, more: Partial<SitePageRow> = {}) => ({ score, score_at: '2026-12-20T03:00:00Z', ...more })

test('pages are scored once the cost is agreed, and the run can be stopped', async ({ page, api }) => {
  Object.assign(api.sitePages.rows[0]!, scored(84))
  api.sitePages.rows[2]!.keyword = ''
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('button', { name: /^Score page: / })).toHaveCount(3)
  await page.getByRole('button', { name: 'Score pages' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading')).toHaveText('Score 2 pages?')
  await expect(dialog.getByText('Up to US$0.06.')).toBeVisible()
  await expect(dialog.getByText('1 page without a target keyword will be skipped.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  expect(api.scoresAsked).toEqual([])

  await page.getByRole('checkbox', { name: /^Select .*part 1$/ }).check()
  await page.getByRole('checkbox', { name: /^Select .*part 2$/ }).check()
  await expect(page.getByText('2 selected')).toBeVisible()
  await page.getByRole('button', { name: 'Score', exact: true }).click()
  await dialog.getByRole('button', { name: 'Score' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.scoresAsked).toEqual([{ pages: ['page-1', 'page-2'], agreed: 0.06 }])
  await expect(page.getByRole('progressbar', { name: 'Scoring' })).toHaveAttribute('aria-valuenow', '1')
  await expect(page.getByRole('button', { name: 'Score pages' })).toBeDisabled()
  await page.getByRole('button', { name: 'Stop' }).click()
  await expect(page.getByRole('progressbar', { name: 'Scoring' })).toHaveCount(0)
})

test('one page is scored from its row, and asked for a keyword first without one', async ({ page, api }) => {
  Object.assign(api.sitePages.rows[0]!, scored(84))
  Object.assign(api.sitePages.rows[1]!, scored(61, { score_old: true }))
  api.sitePages.rows[2]!.keyword = ''
  api.sitePages.rows[3]!.score_error = 'We couldn’t read that page.'
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages')
  // One that still counts is scored again from its panel.
  await expect(page.getByRole('row', { name: /part 1/ }).getByRole('button', { name: /^Score/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Score again: .*part 4$/ })).toBeVisible()
  const dialog = page.getByRole('dialog')
  await page.getByRole('button', { name: /^Score page: / }).click()
  await expect(dialog.getByRole('heading')).toHaveText('Add a target keyword first')
  await dialog.getByRole('button', { name: 'Add keyword' }).click()
  await expect(dialog.getByRole('textbox')).toBeVisible()
  // The first dialog hands focus back as this one opens, and must not take it.
  await expect.poll(() => dialog.evaluate((d) => d.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: /^Score again: .*part 2$/ }).click()
  await expect(dialog.getByRole('heading')).toHaveText('Score 1 page?')
  await dialog.getByRole('button', { name: 'Score' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.scoresAsked).toEqual([{ pages: ['page-2'], agreed: 0.03 }])
  await expect(page.getByRole('button', { name: /^Score again: .*part 4$/ })).toBeDisabled()
})

test('titles are brought in from the list, and can be switched off', async ({ page, api }) => {
  const titled = api.sitePages
  api.sitePages = { ...titled, unread: 120, rows: titled.rows.map((r) => ({ ...r, title: '' })) }
  Object.assign(api.sites[0]!, { read_cost_max: 0.6 })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByText('usually free, and US$0.60 at most')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Titles' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Read pages' }).click()
  await expect(page.getByText('Reading pages… 0 of 120')).toBeVisible()
  expect(api.siteReads).toEqual(['/sites/s1/read-pages'])
  Object.assign(api.sites[0]!, { index_status: 'done', index_read: 120 })
  api.sitePages = titled
  const title = page.getByRole('row').getByRole('button', { name: 'How to look after your gutters, part 1', exact: true })
  await expect(title).toBeVisible()
  await expect(page.getByText('Reading pages…')).toHaveCount(0)
  const byAddress = page.waitForRequest((r) => r.url().includes('titles=false'))
  await page.getByRole('button', { name: 'Titles' }).click()
  await byAddress
  await expect(title).toHaveCount(0)
  await expect(page.getByRole('row').getByRole('button', { name: '/guides/gutter-guide-1/', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: 'Titles' })).toHaveAttribute('aria-pressed', 'false')
})

test('on a phone Score pages is under More', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('button', { name: /part 1/ }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Score pages' })).toBeHidden()
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await page.getByRole('button', { name: 'Score pages' }).click()
  await expect(page.getByRole('dialog').getByRole('heading')).toHaveText('Score 4 pages?')
})

test('a score says its date, an old keyword and why it couldn’t be made', async ({ page, api }) => {
  Object.assign(api.sitePages.rows[0]!, scored(61, { score_old: true, paid: true }))
  api.sitePages.rows[1]!.score_error = 'We couldn’t read that page.'
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('row', { name: /part 1/ }).getByText('Keyword changed')).toBeVisible()
  await expect(page.getByRole('row', { name: /part 2/ }).getByText('Couldn’t score')).toBeVisible()
  await page.getByRole('button', { name: /^Optimize .*part 1/ }).click()
  // The brief for its keyword is already paid for, until another keyword is typed.
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Up to US$0.005')).toBeVisible()
  await dialog.getByLabel('Target keyword').fill('something else')
  await expect(dialog.getByText('Up to US$0.03')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: /part 1$/ }).first().click()
  await expect(page.getByRole('complementary').getByText('Scored 20 Dec 2026')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Filters' }).click()
  await page.getByRole('button', { name: 'Score under 70' }).click()
  await expect.poll(() => JSON.parse(api.pagesAsked.at(-1)!.filters ?? '[]')).toEqual([{ on: 'score', operator: 'at_most', value: '69', to: '' }])
})

test('without Search Console the pages are listed, with a way to connect', async ({ page, api }) => {
  api.sitePages.search = { ...LIST.search!, state: 'connect', spans: {}, first: null, last: null, empty: [], period: null, before: null }
  api.sitePages.rows.forEach((r) => Object.assign(r, { now: null, before: null, queries: null }))
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('link', { name: 'Connect' })).toBeVisible()
  await expect(page.getByRole('button', { name: /part 1/ }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Clicks' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Dates: / })).toHaveCount(0)
})

test('an import, missing days and an empty site each say so', async ({ page, api }) => {
  api.sitePages.search = { ...LIST.search!, importing: true, days_done: 12, days_total: 480 }
  await page.goto('/sites/s1/pages')
  await expect(page.getByText('12 of 480 days')).toBeVisible()
  api.sitePages.search = { ...LIST.search!, missing: { days: 3, first: day(8), last: day(11) } }
  await page.reload()
  await expect(page.getByText('3 days between 8 Nov and 11 Nov 2026 are missing')).toBeVisible()
  api.sitePages = { ...LIST, rows: [], total: 0, all: 0, unread: 0 }
  await page.reload()
  await expect(page.getByText('No pages yet')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Find pages' })).toBeVisible()
})

test('a brief for a page brings the live page in by itself, once', async ({ page, api }) => {
  api.bringIn = 'https://www.example.com/guides/gutter-guide-1/'
  api.importFails = 'That page couldn’t be read.'
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByText('That page couldn’t be read.')).toBeVisible()
  api.importFails = ''
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('What it says now.')).toBeVisible()
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc ?? null)).toContain('What it says now.')
  expect(api.imports).toEqual([api.bringIn, api.bringIn])
})

test('a page brought in fills the empty SEO fields and slug, and keeps what was written', async ({ page, api }) => {
  api.bringIn = 'https://www.example.com/guides/gutter-guide-1/'
  api.importFails = 'That page couldn’t be read.'
  api.importSays = { title: 'Gutters | Example', description: 'Clear a gutter safely.', slug: 'Gutter_Guide-1', social_title: 'Your gutters are full', social_description: 'Here is what to do.' }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByText('That page couldn’t be read.')).toBeVisible()
  await page.getByRole('textbox', { name: 'Meta description' }).fill('Mine.')
  api.importFails = ''
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('What it says now.')).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'SEO title' })).toHaveValue('Gutters | Example')
  await expect(page.getByRole('textbox', { name: 'Meta description' })).toHaveValue('Mine.')
  await expect(page.getByRole('textbox', { name: 'Slug' })).toHaveValue('gutter-guide-1')
  await expect.poll(() => api.savedDraft).toMatchObject({ seo_title: 'Gutters | Example', description: 'Mine.', slug: 'gutter-guide-1', properties: { social: { title: 'Your gutters are full', description: 'Here is what to do.' } } })
})

test('a site that turns reads away says so here, with how to let them in', async ({ page, api }) => {
  Object.assign(api.sites[0]!, { index_status: 'done', index_read: 118, index_refused: 2 })
  Object.assign(api.sitePages.rows[0]!, { score_error: 'The site blocked OpenOptimize, so this page couldn’t be scored.', score_refused: true })
  Object.assign(api.sitePages.rows[1]!, { score_error: 'The search found nothing.' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByText('The site blocked OpenOptimize from 2 pages.')).toBeVisible()
  const guide = page.getByRole('link', { name: 'Let OpenOptimize read your site' })
  await expect(guide).toHaveAttribute('href', 'https://docs.openoptimize.io/read-your-site/')
  await expectNoPageOverflow(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages?open=page-1')
  await expect(page.getByText(/blocked OpenOptimize, so this page couldn’t be scored/)).toBeVisible()
  await expect(guide).toHaveCount(2)
  await page.goto('/sites/s1/pages?open=page-2')
  await expect(page.getByText('The search found nothing.')).toBeVisible()
  await expect(guide).toHaveCount(1)
})
