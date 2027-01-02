import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill, SITEMAPS } from './indexing-data.ts'

// The Indexing screen (decision 0196). Every figure is made up.

test.beforeEach(({ api }) => fill(api))
const open = (page: import('@playwright/test').Page, tail = '') => page.goto(`/sites/s1/indexing${tail}`)

for (const width of [390, 768, 1100, 1440]) {
  test(`how many are indexed, why not, and each page at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    const totals = page.getByRole('region', { name: 'Indexed pages' })
    await expect(totals.getByText('82', { exact: true })).toBeVisible()
    await expect(totals.getByText('of 112 checked, 5 to go')).toBeVisible()
    await expect(page.getByRole('region', { name: 'Status by reason' }).getByRole('button', { name: /^Crawled/ })).toContainText('14')
    await expect(page.getByRole('button', { name: /part 3/ }).first()).toBeVisible()
    await expect(page.getByText('Not checked yet').locator('visible=true')).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('the chart is read with the arrow keys, and a day with no checks is a gap', async ({ page }) => {
  await open(page)
  const totals = page.getByRole('region', { name: 'Indexed pages' })
  await expect(totals.locator('[data-line="indexed"] polyline')).toHaveCount(2)
  await totals.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(totals.locator('[aria-live]')).toHaveText('21 Nov 2026: Indexed 34, Checked 40')
  for (let n = 0; n < 12; n++) await page.keyboard.press('ArrowRight')
  await expect(totals.locator('[aria-live]')).toHaveText('3 Dec 2026: nothing checked')
})

test('what changed on the site is marked on the chart', async ({ page, api }) => {
  api.marks = [{ kind: 'note', id: 'n1', start: '2026-11-21', end: '2026-11-21', title: 'Moved the guides', whole_site: true, pages: [], at: null, by: 'Sam', brief: null, revision: null, score: null }]
  await open(page)
  const totals = page.getByRole('region', { name: 'Indexed pages' })
  await expect(totals.locator('[data-mark="note"]')).toHaveCount(1)
  await totals.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(totals.locator('[aria-live]')).toHaveText('21 Nov 2026: Indexed 34, Checked 40. Note 21 Nov 2026: Moved the guides')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toBeVisible()
})

test('a reason narrows the list, and says what it means', async ({ page, api }) => {
  await open(page)
  const reasons = page.getByRole('region', { name: 'Status by reason' })
  await reasons.getByRole('button', { name: 'What is Crawled - currently not indexed?' }).click()
  await expect(page.getByText('Google read the page and chose not to index it.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(reasons.getByRole('button', { name: 'What is Something new from Google?' })).toHaveCount(0)
  await reasons.getByRole('button', { name: /^Crawled/ }).click()
  await expect.poll(() => api.indexAsked.at(-1)).toEqual({ reason: 'Crawled - currently not indexed' })
  await page.getByRole('button', { name: /^Show every reason/ }).click()
  await expect.poll(() => api.indexAsked.at(-1)).toEqual({})
  await page.getByLabel('Status', { exact: true }).selectOption('unknown')
  await expect.poll(() => api.indexAsked.at(-1)).toEqual({ status: 'unknown' })
})

test('what needs attention is counted, explained and narrows the list', async ({ page, api }) => {
  await open(page)
  const needs = page.getByRole('region', { name: 'Needs attention' })
  await expect(needs.getByRole('listitem')).toHaveCount(5)
  await expect(needs.getByRole('button', { name: /^Not crawled/ })).toHaveCount(0)
  await expect(needs.getByRole('button', { name: /^Clicks, but/ })).toBeDisabled()
  await needs.getByRole('button', { name: 'What is Clicks, but not in the sitemap?' }).click()
  await expect(page.getByText('It needs Search Console data, and none has been imported yet.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(needs.getByRole('button', { name: /^In the sitemap/ })).toHaveText(/21\+/)
  await needs.getByRole('button', { name: /^Dropped out/ }).click()
  await expect.poll(() => api.indexAsked.at(-1)).toEqual({ need: 'dropped' })
  await expect(page.getByText('Dropped out 12 Dec').locator('visible=true')).toBeVisible()
  await page.getByRole('button', { name: /^Show every page, not only/ }).click()
  await expect.poll(() => api.indexAsked.at(-1)).toEqual({})
})

test('a page shows its history and leads to Search Console', async ({ page }) => {
  await open(page)
  await page.getByRole('button', { name: /part 3/ }).click()
  const panel = page.getByRole('complementary', { name: /part 3/ })
  await expect(panel.getByRole('link', { name: 'Request indexing' })).toHaveAttribute('href', /^https:\/\/search\.google\.com\//)
  await expect(panel.getByRole('listitem').filter({ hasText: '20 Nov' })).toContainText('Submitted and indexed')
  await expect(panel.getByRole('listitem').filter({ hasText: '12 Dec' })).toContainText('Rich results: none found')
  await expect(panel.getByText('Error: Missing field “name”')).toBeVisible()
  await expect(panel.getByText('and 2 more')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(panel).toHaveCount(0)
  await expect(page.getByRole('button', { name: /part 3/ })).toBeFocused()
})

test('chosen pages are checked now, within what is left today', async ({ page, api }) => {
  await open(page)
  await page.getByRole('checkbox', { name: /part 3/ }).check()
  await page.getByRole('checkbox', { name: /part 4/ }).check()
  await expect(page.getByText('1,360 checks left today')).toBeVisible()
  await page.getByRole('button', { name: 'Check now' }).click()
  await expect(page.getByText('0 of 2')).toBeVisible()
  expect(api.indexChecked).toEqual([['page-3', 'page-4']])
  api.indexing!.checking.now = null
  await expect(page.getByText('Checking the chosen pages')).toHaveCount(0, { timeout: 8000 })
})

test('with none left today, nothing can be checked now', async ({ page, api }) => {
  api.indexing!.checking.properties[0]!.used = 2000
  await open(page)
  await page.getByRole('checkbox', { name: /part 3/ }).check()
  await expect(page.getByText('0 checks left today')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Check now' })).toBeDisabled()
})

test('choosing pages starts again when the list is narrowed', async ({ page, api }) => {
  api.indexing!.list.rows[4]!.site_url = ''
  await open(page)
  await expect(page.getByRole('checkbox', { name: /gutter-guide-5/ })).toBeDisabled()
  await page.getByRole('checkbox', { name: 'Select every page listed' }).check()
  await expect(page.getByText('5 selected')).toBeVisible()
  await page.getByRole('region', { name: 'Status by reason' }).getByRole('button', { name: /^Crawled/ }).click()
  await expect(page.getByText('5 selected')).toHaveCount(0)
})

test('a panel says why its page wasn’t checked, and stays when the page leaves the list', async ({ page, api }) => {
  await page.setViewportSize({ width: 390, height: 900 })
  api.indexing!.checking.now = { state: 'failed', total: 1, done: 0, error: 'Google isn’t answering. Try again soon.' }
  await open(page)
  await page.getByRole('button', { name: /part 3/ }).click()
  const panel = page.getByRole('complementary', { name: /part 3/ })
  await expect(panel.getByText('Google isn’t answering.')).toBeVisible()
  api.indexing!.list.rows = api.indexing!.list.rows.filter((r) => r.id !== 'page-3')
  api.indexing!.detail.row.reason = 'Submitted and indexed'
  await panel.getByRole('button', { name: 'Check now' }).click()
  await expect(panel.getByText('Submitted and indexed').first()).toBeVisible({ timeout: 9000 })
})

test('it keeps up with checks that start by themselves', async ({ page, api }) => {
  Object.assign(api.indexing!.checking, { checking: true, indexed: 1 })
  await open(page)
  await expect(page.getByRole('region', { name: 'Indexed pages' }).getByText('1', { exact: true })).toBeVisible()
  api.indexing!.checking.indexed = 77
  await expect(page.getByRole('region', { name: 'Indexed pages' }).getByText('77', { exact: true })).toBeVisible({ timeout: 9000 })
})

test('it starts and stops', async ({ page, api }) => {
  Object.assign(api.indexing!.checking, { state: 'off', checked: 0, indexed: 0, round_days: 4 })
  await open(page)
  await expect(page.getByText('Checking all 117 pages takes about 4 days.')).toBeVisible()
  await page.getByRole('button', { name: 'Start checking' }).click()
  await page.getByRole('button', { name: 'Stop checking' }).click()
  expect(api.indexing!.checking.state).toBe('off')
})

test('what is in the way is said', async ({ page, api }) => {
  api.indexing!.checking.properties[0]!.problem = 'no-access'
  api.indexing!.checking.now = { state: 'failed', total: 4, done: 1, error: 'Google isn’t answering. Try again soon.' }
  await open(page)
  await expect(page.getByText('It needs full access in Search Console.')).toBeVisible()
  await expect(page.getByText('1 of 4 pages were checked.')).toBeVisible()
})

test('without a property it leads to connecting one', async ({ page, api }) => {
  Object.assign(api.indexing!.checking, { state: 'connect', checked: 0, indexed: 0, properties: [] })
  await open(page)
  await expect(page.getByRole('link', { name: 'Connect Search Console' })).toHaveAttribute('href', '/settings/sites')
})

for (const width of [1440, 390]) {
  test(`sitemaps, how Google got on with each, and the pages in one at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    await page.getByRole('button', { name: 'Sitemaps', exact: true }).click()
    await expect(page.getByText('We couldn’t read it. The URL answered with error 404.')).toBeVisible()
    await expect(page.getByRole('link', { name: '1 error' })).toHaveAttribute('href', /search-console\/sitemaps/)
    await expect(page.getByText('Google found 14')).toBeVisible()
    await expect(page.getByRole('link', { name: '2 not in Pages' })).toBeVisible()
    // What is in an index comes right after it.
    const order = await page.getByRole('link', { name: /\.xml$/ }).allTextContents()
    expect(order).toEqual(['/old.xml', '/sitemap.xml', '/guides.xml', '/news.xml', '/shop.xml'])
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    api.indexing!.list.sitemap = 'https://www.example.com/guides.xml'
    await page.getByRole('button', { name: 'Show 22 pages not indexed in /guides.xml' }).click()
    await expect(page.getByRole('button', { name: /not only those in/ })).toHaveText('In /guides.xml')
    expect(api.indexAsked.at(-1)).toMatchObject({ sitemap: 'guides', status: 'not-indexed' })
  })
}

test('sitemaps are read again, and there may be none', async ({ page, api }) => {
  api.indexing!.sitemaps.sitemaps = []
  await page.goto('/sites/s1/indexing?view=sitemaps')
  await expect(page.getByText('Search Console has no sitemaps for this site')).toBeVisible()
  await page.getByRole('button', { name: 'Read sitemaps' }).click()
  await expect(page.getByRole('button', { name: 'Reading…' })).toBeDisabled()
  Object.assign(api.indexing!.sitemaps, { reading: false, sitemaps: structuredClone(SITEMAPS.sitemaps) })
  await expect(page.getByRole('button', { name: 'Read again' })).toBeVisible({ timeout: 9000 })
})
