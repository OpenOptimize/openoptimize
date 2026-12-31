import type { KeptHistory, SearchPart, SearchProperty, Site } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Choosing a site's Search Console properties and importing them (decision 0071).

const site: Site = {
  id: 'au', name: 'Example AU', home: 'https://example.com/au/', is_default: true,
  scopes: [{ host: 'example.com', path: '/au/', kind: 'include' }],
  markets: [{ country: 'AU', language: 'en', is_primary: true }],
  sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z',
  page_count: 0, read_cost_max: 0, find_status: 'idle', find_error: '', find_problems: [], found_at: null,
  index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false, limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
}
const property = (over: Partial<SearchProperty> = {}): SearchProperty => ({
  id: 'p1', level: 'workspace', site_url: 'sc-domain:example.com', status: 'done', error: '', stage: 'web', parts: [], automatic: true, by_itself: false, next_due: '2026-12-23T03:20:00Z', shared: 0, days_total: 480, days_done: 480, waiting_until: null,
  final_until: '2026-12-20', imported_at: '2026-12-22T02:00:00Z', days: 480, first: '2025-08-23', last: '2026-12-20', capped: 0, short: 0, partial: 0, provisional: null, history: { days: 480, first: '2025-08-23', last: '2026-12-20', parts: 25000 }, ...over,
})
const live = { connected: '2026-12-20T02:00:00Z', connected_by: 'Sam Owner', problem: '' as const, checked: null, revision: 'r1' }

test.beforeEach(({ api }) => {
  api.sites = [structuredClone(site)]
  api.google.configured = true
  api.google.workspace = live
})

test('without Google keys a site offers no Search Console', async ({ page, api }) => {
  api.google.configured = false
  api.google.workspace = null
  const asked = page.waitForResponse('**/api/google')
  await page.goto('/settings/sites')
  await asked
  await expect(page.getByRole('button', { name: 'Edit Example AU' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Search Console for Example AU' })).toHaveCount(0)
})

test('choosing a property, importing it and stopping', async ({ page, api }) => {
  api.searchAvailable.properties = [
    { level: 'workspace', site_url: 'sc-domain:example.com', covers: true, history: null },
    { level: 'workspace', site_url: 'https://other.example/', covers: false, history: null },
  ]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('No properties chosen yet.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Choose properties' }).click()
  await expect(dialog.getByText('Doesn’t look like part of this site')).toHaveCount(1)
  await dialog.getByRole('checkbox', { name: 'example.com (whole domain)' }).check()
  const saved = page.waitForRequest((r) => r.method() === 'PUT')
  await dialog.getByRole('button', { name: 'Save properties' }).click()
  expect((await saved).postDataJSON()).toEqual({ properties: [{ level: 'workspace', site_url: 'sc-domain:example.com' }], seen: [] })
  await expect(dialog.getByText('No figures yet')).toBeVisible()

  const sent = page.waitForRequest('**/search-console/import')
  await dialog.getByLabel('Go back').selectOption('3')
  await dialog.getByRole('button', { name: 'Import' }).click()
  expect((await sent).postDataJSON()).toEqual({ months: 3 })
  await expect(dialog.getByText('Waiting to import…')).toBeVisible()
  // It checks back by itself while the import runs.
  Object.assign(api.searchConsole.au[0], { status: 'importing', days_total: 90, days_done: 12, days: 12, first: '2026-12-09', last: '2026-12-20' })
  await expect(dialog.getByText('Importing web search… 12 of 90 days')).toBeVisible()
  await expect(dialog.getByText('12 days of figures, 9 Dec 2026 to 20 Dec 2026')).toBeVisible()
  await dialog.getByRole('button', { name: 'Stop' }).click()
  await expect(dialog.getByText('Stopped. Import again to continue now, or the next automatic import will.')).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Import' })).toBeVisible()
})

test('a look answered after Stop does not bring the import back', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'importing', days_done: 12 })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Importing web search… 12 of 480 days')).toBeVisible()
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  const old = structuredClone(api.searchConsole.au)
  let asked = false
  await page.route('**/api/sites/au/search-console', async (route) => {
    // Only the look sent before Stop is slow.
    if (asked) return route.fallback()
    asked = true
    await held
    await route.fulfill({ json: { connected: true, joining: false, properties: old } })
  })
  await page.waitForRequest('**/api/sites/au/search-console')
  await dialog.getByRole('button', { name: 'Stop' }).click()
  await expect(dialog.getByText('Stopped. Import again to continue now, or the next automatic import will.')).toBeVisible()
  const late = page.waitForResponse('**/api/sites/au/search-console')
  answer()
  await late
  await expect(dialog.getByText('Stopped. Import again to continue now, or the next automatic import will.')).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Stop' })).toHaveCount(0)
})

test('a late answer to Stop does not hide an import started since', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'importing', days_done: 12 })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  const stopped = [property({ status: 'stopped', days_done: 12 })]
  await page.route('**/search-console/stop', async (route) => {
    // Stopped at the server, then started again from another tab before the answer gets back.
    api.searchConsole.au = [property({ status: 'importing', days_done: 1 })]
    await held
    await route.fulfill({ json: { connected: true, joining: false, properties: stopped } })
  })
  await dialog.getByRole('button', { name: 'Stop' }).click()
  await expect(dialog.getByText('Importing web search… 1 of 480 days')).toBeVisible()
  const late = page.waitForResponse('**/search-console/stop')
  answer()
  await late
  await expect(dialog.getByRole('button', { name: 'Stop' })).toBeEnabled()
  await expect(dialog.getByText('Importing web search… 1 of 480 days')).toBeVisible()
})

test('an import started elsewhere shows even when Stop is answered first', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'importing', days_done: 12 })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await page.route('**/search-console/stop', async (route) => {
    api.searchConsole.au = [property({ status: 'importing', days_done: 1 })]
    await route.fulfill({ json: { connected: true, joining: false, properties: [property({ status: 'stopped', days_done: 12 })] } })
  })
  await dialog.getByRole('button', { name: 'Stop' }).click()
  await expect(dialog.getByText('Importing web search… 1 of 480 days')).toBeVisible()
})

test('an import whose answer was lost still shows', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await page.route('**/search-console/import', (route) => {
    api.searchConsole.au = [property({ status: 'importing', days_done: 1 })]
    return route.abort()
  })
  await dialog.getByRole('button', { name: 'Import' }).click()
  await expect(dialog.getByText('Importing web search… 1 of 480 days')).toBeVisible()
})

test('an import whose answer was lost still shows once the connection is back', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  const importing = dialog.getByRole('button', { name: 'Import' })
  await expect(importing).toBeVisible()
  let looks = 0
  await page.route('**/api/sites/au/search-console', (route) => (++looks === 1 ? route.abort() : route.fallback()))
  await page.route('**/search-console/import', (route) => {
    api.searchConsole.au = [property({ status: 'importing', days_done: 1 })]
    return route.abort()
  })
  await importing.click()
  await expect(dialog.getByText('Importing web search… 1 of 480 days')).toBeVisible()
  expect(looks).toBeGreaterThan(1)
})

test('what is wrong is said, and a chosen property stays listed while Google can’t be asked', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'failed', error: 'Google no longer accepts the connection.' })]
  api.searchAvailable = { properties: [], problems: { workspace: 'reconnect' } }
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Google no longer accepts the connection.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Choose properties' }).click()
  await expect(dialog.getByText(/Reconnect it in Settings → Integrations/)).toBeVisible()
  await expect(dialog.getByRole('checkbox', { name: 'example.com (whole domain)' })).toBeChecked()
  await dialog.getByRole('checkbox', { name: 'example.com (whole domain)' }).uncheck()
  await expect(dialog.getByRole('radio', { name: /Stop importing, keep the history/ })).toBeChecked()
})

test('after a disconnect the figures stay and nothing can be imported', async ({ page, api }) => {
  api.google.workspace = null
  api.searchConsole.au = [property()]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('No Google account is connected, so nothing new can be imported.')).toBeVisible()
  await expect(dialog.getByText('480 days of figures, 23 Aug 2025 to 20 Dec 2026')).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Import' })).toHaveCount(0)
})

test('pages the figures added show on the site once the dialog is closed', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  await page.goto('/settings/sites')
  await expect(page.getByRole('button', { name: 'Read pages of Example AU' })).toBeDisabled()
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  Object.assign(api.sites.find((s) => s.id === 'au')!, { page_count: 3 })
  await page.keyboard.press('Escape')
  await expect(page.getByText('3 pages listed so far')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Read pages of Example AU' })).toBeEnabled()
})

test('pages the figures add after the dialog is closed show on the site', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'importing', days_done: 1 })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  await expect(page.getByRole('dialog').getByText('Importing web search… 1 of 480 days')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  api.searchConsole.au = [property()]
  Object.assign(api.sites.find((s) => s.id === 'au')!, { page_count: 3 })
  await expect(page.getByText('3 pages listed so far')).toBeVisible({ timeout: 9000 })
})

test('the addresses are looked up again once figures are matched to pages', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  api.searchJoining = true
  api.searchUnmatched = { total: 1, outside: 0, rows: [{ address: 'https://example.com/au/new', clicks: 1, impressions: 9, position: 4, why: 'not-yet' }] }
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Matching figures to pages…')).toBeVisible()
  await expect(dialog.getByRole('button', { name: '1 address matches no page' })).toBeVisible()
  api.searchJoining = false
  api.searchUnmatched = { total: 0, outside: 0, rows: [] }
  await expect(dialog.getByText('Matching figures to pages…')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '1 address matches no page' })).toHaveCount(0)
})

test('a site says how it did and which addresses match no page', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  api.searchFigures = { first: '2026-11-23', last: '2026-12-20', clicks: 1234, impressions: 56789 }
  api.searchUnmatched = {
    total: 60, outside: 12,
    rows: Array.from({ length: 60 }, (_, n) => ({ address: `https://example.com/au/${n}`, clicks: n === 0 ? 1 : 0, impressions: 90, position: 4.2, why: n === 0 ? 'not-yet' as const : 'no-clicks' as const })),
  }
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('1,234 clicks · 56,789 impressions')).toBeVisible()
  await expect(dialog.getByText('28 days of figures, 23 Nov 2026 to 20 Dec 2026')).toBeVisible()
  await expect(dialog.getByText('These properties also hold 12 addresses outside what this site covers')).toBeVisible()
  await dialog.getByRole('button', { name: '60 addresses match no page' }).click()
  const list = dialog.getByRole('list', { name: 'Addresses that match no page' })
  await expect(list.getByRole('listitem')).toHaveCount(50)
  await expect(list.getByRole('listitem').first()).toContainText('1 click · 90 impressions · position 4.2')
  await expect(list.getByRole('listitem').first()).toContainText('Gets clicks')
  await dialog.getByRole('button', { name: 'Next' }).click()
  await expect(list.getByRole('listitem')).toHaveCount(10)
  await dialog.getByRole('button', { name: 'Previous' }).click()
  await expect(list.getByRole('listitem')).toHaveCount(50)
  // Fewer are left by the time the next ones are asked for.
  api.searchUnmatched = { ...api.searchUnmatched, total: 30, rows: api.searchUnmatched.rows.slice(0, 30) }
  await dialog.getByRole('button', { name: 'Next' }).click()
  await expect(list.getByRole('listitem')).toHaveCount(30)
})

const part = (over: Partial<SearchPart>): SearchPart => ({ source: 'web', kind: 'page', days: 480, of: 480, first: '2025-08-23', last: '2026-12-20', capped: 0, short: 0, why: '', ...over })
const parts = [
  part({ kind: 'total' }), part({ kind: 'property' }), part({ kind: 'own-query' }), part({ kind: 'own-query-device' }), part({ kind: 'page-total' }), part({}), part({ kind: 'query-device', days: 478, capped: 3 }), part({ kind: 'appearance' }),
  part({ kind: 'brand', days: 300, of: 303 }), part({ kind: 'hour', days: 9, of: 9 }),
  part({ source: 'web-ai', kind: 'total', days: 217, of: 217 }), part({ source: 'web-ai', kind: 'page', days: 217, of: 217 }), part({ source: 'web-ai', kind: 'query', days: 0, of: 217, why: 'refused' }),
  part({ source: 'multimodal', kind: '', days: 0, of: 0, why: 'no-answer' }),
  part({ source: 'image' }), part({ source: 'image', kind: 'query' }),
  part({ source: 'discover', days: 31, of: 31 }),
]

test('the site’s figures show while everything else comes in', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'importing', stage: 'rest', days_done: 12 })]
  api.searchFigures = { first: '2026-11-23', last: '2026-12-20', clicks: 1234, impressions: 56789 }
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Importing everything else… 12 of 480 days')).toBeVisible()
  await expect(dialog.getByText('1,234 clicks · 56,789 impressions')).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Stop' })).toBeVisible()
  await expect(dialog.getByText('What else is imported')).toHaveCount(0)
})

test('days that leave clicks out are said, and what becomes of them', async ({ page, api }) => {
  api.searchConsole.au = [property({ partial: 120, short: 1, stage: 'rest', parts: [part({ source: 'image', kind: 'page-total', short: 2 })] })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText(/^120 days came in without rare searches.*Import again/)).toBeVisible()
  await expect(dialog.getByText(/^On 1 day the pages Google gave add up to far less than its own total/)).toBeVisible()
  await dialog.getByText('What else is imported').click()
  await expect(dialog.getByText('Pages: far below Google’s own total on 2 days')).toBeVisible()
})

test('what else is imported says what Google cut short or wouldn’t give', async ({ page, api }) => {
  api.searchConsole.au = [property({ stage: 'rest', parts })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByText('What else is imported').click()
  const items = dialog.getByRole('list', { name: 'What else is imported from example.com (whole domain)' }).getByRole('listitem')
  await expect(items).toHaveCount(5)
  await expect(items.nth(0)).toContainText('Searches by page and device: 478 of 480 days, cut short by Google on 3 days')
  // Not of 480: Google hasn't had these for longer.
  await expect(items.nth(0)).toContainText('Branded and other searches: 300 of 303 days')
  await expect(items.nth(0)).not.toContainText('Totals by hour')
  await expect(items.nth(1)).toContainText('217 days')
  await expect(items.nth(1)).toContainText('Searches by page: 0 of 217 days, Google refused some or all of it')
  await expect(items.nth(2)).toContainText('All of it: Google gave no usable answer')
  await expect(dialog.getByText(/^No figures at Google: Generative AI in multimodal search, Video search/)).toBeVisible()
})

test('importing new days is on from the first import and can be turned off', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'idle', automatic: false, next_due: null, days: 0, first: null, last: null, imported_at: null, shared: 1 })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  const automatic = dialog.getByRole('checkbox', { name: 'Import new days of example.com (whole domain) automatically' })
  await expect(dialog.getByText('No figures yet')).toBeVisible()
  await expect(automatic).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Import' }).click()
  await expect(automatic).toBeChecked()
  await expect(dialog.getByText(/Import new days automatically · next look/)).toBeVisible()
  await expect(dialog.getByText('Another site uses this property, so this changes it there too.')).toBeVisible()
  const sent = page.waitForRequest('**/search-console/automatic')
  await automatic.click()
  expect((await sent).postDataJSON()).toEqual({ property_id: 'p1', on: false })
  await expect(automatic).not.toBeChecked()
})

test('Import takes over from an automatic import under way', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'importing', by_itself: true })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('button', { name: 'Stop' })).toBeVisible()
  const sent = page.waitForRequest('**/search-console/import')
  await dialog.getByRole('button', { name: 'Import' }).click()
  await sent
  await expect(dialog.getByRole('button', { name: 'Import' })).toHaveCount(0)
})

test('Import stays when only one property is under way by hand', async ({ page, api }) => {
  api.searchConsole.au = [property({ status: 'importing' }), property({ id: 'p2', site_url: 'https://www.example.com/', status: 'importing', by_itself: true })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  await expect(page.getByRole('dialog').getByRole('button', { name: 'Import' })).toBeVisible()
})

test('with the install’s keys gone, a site with trouble can still be opened to turn it off', async ({ page, api }) => {
  api.google.configured = false
  api.searchConsole.au = [property()]
  api.searchWarnings = [warnings[0]]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  await expect(page.getByRole('dialog').getByRole('checkbox', { name: /automatically/ })).toBeVisible()
})

const warnings = [
  { site_id: 'au', site_url: 'sc-domain:example.com', message: 'Google no longer accepts the connection, so no new figures come in. Press Reconnect in Settings → Integrations.', imported_at: '2026-12-16T02:00:00Z', under_way: false, next_due: '2026-12-23T03:20:00Z' },
  { site_id: 'au', site_url: 'https://www.example.com/a-long-section-name/', message: 'The connected Google account can’t read this property. Give it access in Search Console, or connect an account that has it.', imported_at: null, under_way: false, next_due: null },
]

test('an import that isn’t working is said on the site’s own row', async ({ page, api }) => {
  api.searchWarnings = [warnings[0], { ...warnings[1], site_id: 'another' }]
  await page.goto('/settings/sites')
  const said = page.getByRole('alert').filter({ hasText: 'Search Console, example.com (whole domain): Google no longer accepts the connection' })
  await expect(said).toContainText(/Last imported on 16 .* next try/)
  await expect(page.getByText(/can’t read this property/)).toHaveCount(0)
  // Put right, it goes when the window closes.
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  api.searchWarnings = []
  await page.keyboard.press('Escape')
  await expect(page.getByText(/no longer accepts the connection/)).toHaveCount(0)
})

test('it says which days are provisional', async ({ page, api }) => {
  api.searchConsole.au = [property({ provisional: { first: '2026-12-21', last: '2026-12-22' } })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('21 Dec 2026 to 22 Dec 2026 are provisional: Google can still change those figures')).toBeVisible()
  await expect(dialog.getByText(/480 days of figures, .* to 20 Dec 2026/)).toBeVisible()
})

const keptRow: KeptHistory = { id: 'k1', site_url: 'https://www.example.com/a-long-section-name/', name: 'https://www.example.com/a-long-section-name/', deleting: false, days: 480, first: '2025-08-23', last: '2026-12-20', parts: 25000 }

test('taking a property off its last site keeps the history unless someone says otherwise', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  api.searchAvailable.properties = [{ level: 'workspace', site_url: 'sc-domain:example.com', covers: true, history: null }]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Choose properties' }).click()
  await expect(dialog.getByRole('radio')).toHaveCount(0)
  await dialog.getByRole('checkbox', { name: 'example.com (whole domain)' }).uncheck()
  await expect(dialog.getByText('480 days, from 23 Aug 2025 to 20 Dec 2026')).toBeVisible()
  await expect(dialog.getByRole('radio', { name: /Stop importing, keep the history/ })).toBeChecked()
  await dialog.getByRole('button', { name: 'Save properties' }).click()
  await expect(dialog.getByText('No properties chosen yet.')).toBeVisible()
  await page.keyboard.press('Escape')
  const kept = page.getByRole('region', { name: 'Kept Search Console history' })
  await expect(kept.getByText('480 days, from 23 Aug 2025 to 20 Dec 2026')).toBeVisible()
  expect(api.searchKept.map((k) => k.deleting)).toEqual([false])
})

test('one another site still uses is taken off without a question', async ({ page, api }) => {
  api.searchConsole.au = [property({ shared: 1 })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Choose properties' }).click()
  await dialog.getByRole('checkbox', { name: 'example.com (whole domain)' }).uncheck()
  await expect(dialog.getByRole('button', { name: 'Save properties' })).toBeEnabled()
  await expect(dialog.getByRole('radio')).toHaveCount(0)
})

test('deleting the history names what is lost and needs the property’s name', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Choose properties' }).click()
  await page.getByRole('checkbox', { name: 'example.com (whole domain)' }).uncheck()
  await page.getByRole('radio', { name: /Delete the history/ }).check()
  await page.getByRole('button', { name: 'Save properties' }).click()
  const confirm = page.getByRole('dialog', { name: 'Delete this history for good?' })
  await expect(confirm.getByText('example.com: 480 days, from 23 Aug 2025 to 20 Dec 2026.')).toBeVisible()
  await expect(confirm.getByText(/Google only keeps the last 16 months, so days older than that can never be recovered/)).toBeVisible()
  const go = confirm.getByRole('button', { name: 'Delete for good' })
  await expect(go).toBeDisabled()
  await confirm.getByLabel(/to confirm/).fill('example')
  await expect(go).toBeDisabled()
  await confirm.getByLabel(/to confirm/).fill('example.com')
  const sent = page.waitForRequest('**/search-console/kept/p1/delete')
  await go.click()
  expect((await sent).postDataJSON()).toEqual({ name: 'example.com', days: 480, first: '2025-08-23', last: '2026-12-20', parts: 25000 })
  await expect(confirm).toHaveCount(0)
})

test('kept history can be deleted later, and says so when it has changed since', async ({ page, api }) => {
  api.searchKept = [keptRow]
  api.searchKeptRefusal = { status: 409, detail: 'This has changed since you looked. Reload and check it again.' }
  await page.goto('/settings/sites')
  const kept = page.getByRole('region', { name: 'Kept Search Console history' })
  await kept.getByRole('button', { name: /Delete the history of/ }).click()
  const confirm = page.getByRole('dialog', { name: 'Delete this history for good?' })
  await confirm.getByLabel(/to confirm/).fill(keptRow.name)
  await confirm.getByRole('button', { name: 'Delete for good' }).click()
  await expect(confirm.getByText(/This has changed since you looked/)).toBeVisible()
  api.searchKeptRefusal = null
  await confirm.getByRole('button', { name: 'Delete for good' }).click()
  await expect(kept.getByText('Being deleted…')).toBeVisible()
  api.searchKept = []
  await expect(kept).toHaveCount(0, { timeout: 10_000 })
})

test('kept history can be used again without Google', async ({ page, api }) => {
  api.google.configured = false
  api.google.workspace = null
  api.searchKept = [keptRow]
  api.searchAvailable.properties = [{ level: 'workspace', site_url: keptRow.site_url, covers: true, history: { days: 480, first: '2025-08-23', last: '2026-12-20', parts: 25000 } }]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Choose properties' }).click()
  await expect(dialog.getByText('History kept: 480 days, from 23 Aug 2025 to 20 Dec 2026')).toBeVisible()
  await dialog.getByRole('checkbox', { name: keptRow.site_url }).check()
  const saved = page.waitForRequest((r) => r.method() === 'PUT')
  await dialog.getByRole('button', { name: 'Save properties' }).click()
  expect((await saved).postDataJSON()).toEqual({ properties: [{ level: 'workspace', site_url: keptRow.site_url }], seen: [] })
})

test('figures a site took over can be opened with Google’s keys gone and nothing to warn of', async ({ page, api }) => {
  api.google.configured = false
  api.google.workspace = null
  api.searchConsole.au = [property({ automatic: false, next_due: null })]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
  await expect(page.getByRole('dialog').getByText(/480 days of figures/)).toBeVisible()
})

test('deleting the last site that uses a property asks the same', async ({ page, api }) => {
  api.searchConsole.au = [property()]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Delete Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('radio', { name: /Stop importing, keep the history/ })).toBeChecked()
  await dialog.getByRole('radio', { name: /Delete the history/ }).check()
  await dialog.getByRole('button', { name: 'Delete site' }).click()
  const confirm = page.getByRole('dialog', { name: 'Delete this history for good?' })
  await expect(confirm.getByText('example.com: 480 days, from 23 Aug 2025 to 20 Dec 2026.')).toBeVisible()
  // Thought better of: it is still there.
  await confirm.getByRole('button', { name: 'Keep it' }).click()
  await expect(page.getByRole('region', { name: 'Kept Search Console history' }).getByText('example.com', { exact: true })).toBeVisible()
})

for (const width of [390, 1440]) {
  for (const colorScheme of ['light', 'dark'] as const) {
    test(`it fits at ${width} px in the ${colorScheme} theme`, async ({ page, api }) => {
      api.searchConsole.au = [
        property({ status: 'waiting', waiting_until: '2026-12-22T04:15:00Z', days_done: 200, days: 200, first: '2026-06-04', provisional: { first: '2026-12-21', last: '2026-12-22' } }),
        property({ id: 'p2', site_url: 'https://www.example.com/a-long-section-name/another-long-section-name/', capped: 3, partial: 120, short: 2, shared: 1 }),
      ]
      await page.emulateMedia({ colorScheme })
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/settings/sites')
      await expectNoPageOverflow(page)
      await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByText(/Waiting for Google/)).toBeVisible()
      await expectNoPageOverflow(page)
      expect(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth)).toBe(true)
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/import-${width}-${colorScheme}.png` })
    })

    test(`keeping and deleting history fits at ${width} px in the ${colorScheme} theme`, async ({ page, api }) => {
      api.searchKept = [keptRow]
      api.searchConsole.au = [property()]
      await page.emulateMedia({ colorScheme })
      await page.setViewportSize({ width, height: 900 })
      const shot = async (name: string) => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}-${width}-${colorScheme}.png` }) }
      await page.goto('/settings/sites')
      await expect(page.getByRole('region', { name: 'Kept Search Console history' })).toBeVisible()
      await expectNoPageOverflow(page)
      await shot('kept')
      await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('button', { name: 'Choose properties' }).click()
      await dialog.getByRole('checkbox', { name: 'example.com (whole domain)' }).uncheck()
      await expect(dialog.getByRole('radio')).toHaveCount(2)
      expect(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth)).toBe(true)
      await shot('keep-or-delete')
      await page.keyboard.press('Escape')
      await page.getByRole('button', { name: /Delete the history of/ }).click()
      await dialog.getByLabel(/to confirm/).fill(keptRow.name)
      expect(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth)).toBe(true)
      await shot('delete')
    })

    test(`warnings fit at ${width} px in the ${colorScheme} theme`, async ({ page, api }) => {
      api.searchWarnings = warnings
      await page.emulateMedia({ colorScheme })
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/settings/sites')
      await expect(page.getByText(/Never finished an import · not imported automatically/)).toBeVisible()
      await expectNoPageOverflow(page)
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/warnings-${width}-${colorScheme}.png` })
    })

    test(`what else is imported fits at ${width} px in the ${colorScheme} theme`, async ({ page, api }) => {
      api.searchConsole.au = [property({ status: 'importing', stage: 'rest', days_done: 310, parts })]
      api.searchFigures = { first: '2026-11-23', last: '2026-12-20', clicks: 1234, impressions: 56789 }
      await page.emulateMedia({ colorScheme })
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/settings/sites')
      await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
      const dialog = page.getByRole('dialog')
      await dialog.getByText('What else is imported').click()
      await expectNoPageOverflow(page)
      expect(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth)).toBe(true)
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/everything-${width}-${colorScheme}.png` })
    })

    test(`figures fit at ${width} px in the ${colorScheme} theme`, async ({ page, api }) => {
      api.searchConsole.au = [property()]
      api.searchFigures = { first: '2026-11-23', last: '2026-12-20', clicks: 1234, impressions: 56789 }
      api.searchUnmatched = {
        total: 5, outside: 212,
        rows: [
          { address: 'https://example.com/au/guides/a-page-missing-from-the-sitemap-with-a-long-name', clicks: 42, impressions: 1810, position: 6.4, why: 'not-yet' },
          { address: 'https://example.com/au/search?q=gutters', clicks: 9, impressions: 310, position: 11.2, why: 'left-out' },
          { address: 'https://example.com/au/old-offer', clicks: 4, impressions: 95, position: 8.1, why: 'leads-elsewhere' },
          { address: 'android-app://com.example/offers', clicks: 1, impressions: 12, position: 3, why: 'not-a-page' },
          { address: 'https://example.com/au/tag/misc', clicks: 0, impressions: 77, position: 41.6, why: 'no-clicks' },
        ],
      }
      await page.emulateMedia({ colorScheme })
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/settings/sites')
      await page.getByRole('button', { name: 'Search Console for Example AU' }).click()
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('button', { name: '5 addresses match no page' }).click()
      await expect(dialog.getByText('Not a web address')).toBeVisible()
      await expectNoPageOverflow(page)
      expect(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth)).toBe(true)
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/figures-${width}-${colorScheme}.png` })
    })
  }
}
