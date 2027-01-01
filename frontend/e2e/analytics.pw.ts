import type { AnalyticsPart, AnalyticsProperty, GoogleAccount, Site } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Google Analytics: its accounts in Settings → Integrations, and a site's properties (decision 0141).

const site: Site = {
  id: 's1', name: 'Example', home: 'https://www.example.com/', is_default: true, scopes: [{ host: 'www.example.com', path: '/', kind: 'include' }], markets: [{ country: 'AU', language: 'en', is_primary: true }],
  sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z',
  page_count: 0, read_cost_max: 0, find_status: 'idle', find_error: '', find_problems: [], found_at: null,
  index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null,
  title_suffix: '', title_suffix_set: false, limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
}
const account = (over: Partial<GoogleAccount> = {}): GoogleAccount => ({
  id: 'g1', product: 'analytics', level: 'workspace', email: 'sam@agency.example', connected: '2026-12-20T02:00:00Z', connected_by: 'Sam Owner', problem: '', checked: null, revision: 'r1', ...over,
})
const part = (kind: AnalyticsPart['kind'], over: Partial<AnalyticsPart> = {}): AnalyticsPart => ({
  kind, days: 400, first: '2025-11-16', last: '2026-12-20', sampled: 0, held_back: 0, rolled_up: 0, revenue_hidden: 0, why: '', ...over,
})
const property = (over: Partial<AnalyticsProperty> = {}): AnalyticsProperty => ({
  id: 'a1', number: '123456789', name: 'Example shop', zone: 'Australia/Sydney', currency: 'AUD', status: 'done', error: '', days_total: 400, days_done: 400, waiting_until: null, imported_at: '2026-12-21T02:00:00Z', by_itself: false, automatic: true, next_due: '2026-12-23T03:20:00Z', shared: 0, since: '2025-11-16',
  history: { days: 400, first: '2025-11-16', last: '2026-12-20', parts: 3600 },
  parts: [part('total'), part('host'), part('landing'), part('landing-channel'), part('landing-source'), part('landing-country'), part('landing-device'), part('page'), part('event')],
  ...over,
})

test.beforeEach(({ api }) => { api.sites = [structuredClone(site)] })

for (const width of [390, 1440]) {
  test(`each Google API that is off is named, with where to turn it on, at ${width} px`, async ({ page, api }) => {
    api.workspaceAnalytics = { properties: [], problems: [{ email: 'sam@example.com', problem: 'api-off', apis: [
      { name: 'Google Analytics Admin API', about: 'Lists your properties', on: false, link: 'https://console.cloud.google.com/apis/library/analyticsadmin.googleapis.com?project=1' },
      { name: 'Google Analytics Data API', about: 'Gives their figures', on: true, link: 'https://console.cloud.google.com/apis/library/analyticsdata.googleapis.com?project=1' },
    ] }] }
    api.google.configured = true
    api.google.accounts = [account()]
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/settings/integrations')
    const list = page.getByRole('list', { name: 'Google APIs needed' })
    await expect(list.getByRole('listitem')).toHaveText([/Google Analytics Admin API: off\. Lists your properties\..*Turn on/, /Google Analytics Data API: on\. Gives their figures\./])
    await expect(list.getByRole('link')).toHaveCount(1)
    await expectNoPageOverflow(page)

    // It says it is asking, and says when it couldn't.
    let answer = () => {}
    const held = new Promise<void>((done) => { answer = done })
    await page.route('**/api/analytics/properties', async (route) => { await held; await route.fulfill({ status: 500, json: { detail: 'It broke.' } }) })
    await page.getByRole('button', { name: 'Check again' }).click()
    await expect(page.getByRole('button', { name: 'Checking…' })).toHaveAttribute('aria-disabled', 'true')
    answer()
    await expect(page.getByRole('region', { name: 'Google Analytics' }).getByText('It broke.')).toBeVisible()
    await expect(list).toBeVisible()
    await page.unroute('**/api/analytics/properties')

    api.workspaceAnalytics = { properties: [], problems: [] }
    await page.getByRole('button', { name: 'Check again' }).click()
    await expect(list).toHaveCount(0)
    await expect(page.getByText('It broke.')).toHaveCount(0)
    expect(await page.evaluate(() => document.activeElement?.tagName)).toBe('DIV')
  })
}

test('choosing a site’s properties names the API that is off too', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  api.analyticsAvailable = { properties: [], problems: [{ email: 'sam@example.com', problem: 'api-off', apis: [
    { name: 'Google Analytics Admin API', about: 'Lists your properties', on: false, link: 'https://console.cloud.google.com/a' },
    { name: 'Google Analytics Data API', about: 'Gives their figures', on: null, link: 'https://console.cloud.google.com/b' },
  ] }] }
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: /^Google Analytics for/ }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Choose properties' }).click()
  await expect(dialog.getByRole('listitem').filter({ hasText: 'Data API: couldn’t be checked' }).getByRole('link', { name: /Check it/ })).toBeVisible()
  api.analyticsAvailable = { properties: [], problems: [] }
  // Typing in the meantime isn't interrupted when the answer comes.
  let answer = () => {}
  const held = new Promise<void>((done) => { answer = done })
  await page.route('**/analytics/available', async (route) => { await held; await route.fallback() })
  await dialog.getByRole('button', { name: 'Check again' }).click()
  await dialog.getByRole('button', { name: 'Save properties' }).focus()
  answer()
  await expect(dialog.getByRole('list', { name: 'Google APIs needed' })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: 'Save properties' })).toBeFocused()
})

test('with only the API for figures off, an account with no properties still says so', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  api.workspaceAnalytics = { properties: [], problems: [{ email: 'sam@example.com', problem: 'api-off', apis: [
    { name: 'Google Analytics Admin API', about: 'Lists your properties', on: true, link: 'https://console.cloud.google.com/a' },
    { name: 'Google Analytics Data API', about: 'Gives their figures', on: false, link: 'https://console.cloud.google.com/b' },
  ] }] }
  await page.goto('/settings/integrations')
  await expect(page.getByText('The connected account has no Analytics properties.')).toBeVisible()
  await expect(page.getByRole('link', { name: /Turn on/ })).toHaveCount(1)
})

test('Analytics accounts connect on their own, apart from Search Console', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account({ id: 'g2', product: 'search_console', email: 'jo@client.example', revision: 'r2' })]
  await page.route('https://accounts.google.com/**', (route) => route.fulfill({ contentType: 'text/html', body: 'Google' }))
  await page.goto('/settings/integrations')
  const analytics = page.getByRole('region', { name: 'Google Analytics' })
  await expect(analytics.getByText('No Google account is connected yet.')).toBeVisible()
  await expect(analytics.getByText('jo@client.example')).toHaveCount(0)
  await analytics.getByRole('button', { name: 'Connect Analytics' }).click()
  const sent = page.waitForRequest('**/api/google/connect')
  await page.getByRole('dialog').getByRole('button', { name: 'Continue to Google' }).click()
  expect((await sent).postDataJSON()).toEqual({ product: 'analytics', level: 'organisation' })
  await page.waitForURL('https://accounts.google.com/**')

  api.google.accounts.push(account())
  api.workspaceAnalytics.properties = [
    { number: '123456789', name: 'Example shop', in_account: 'Agency', readable: true, sites: [{ id: 's1', name: 'Example' }] },
    { number: '222', name: 'Old blog', in_account: 'Agency', readable: true, sites: [] },
  ]
  await page.goto('/settings/integrations?google=connected&product=analytics')
  await expect(analytics.getByText('The Google account is connected.')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Google Search Console' }).getByText('The Google account is connected.')).toHaveCount(0)
  await expect(analytics.getByRole('row', { name: /Example shop Agency · 123456789 Example/ })).toBeVisible()
  await expect(analytics.getByRole('row', { name: /Old blog Agency · 222 No site/ })).toBeVisible()
  await expectNoPageOverflow(page)
})

test('choosing a property starts its import, and what is missing is said', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  api.analyticsAvailable.properties = [
    { number: '123456789', name: 'Example shop', in_account: 'Agency', history: null },
    { number: '222', name: 'Example shop', in_account: 'Client', history: null },
  ]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: /^Google Analytics for/ }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('No properties chosen yet.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Choose properties' }).click()
  await dialog.getByRole('checkbox', { name: /Agency · 123456789/ }).check()
  const sent = page.waitForRequest((r) => r.method() === 'PUT' && r.url().endsWith('/analytics'))
  await dialog.getByRole('button', { name: 'Save properties' }).click()
  expect((await sent).postDataJSON()).toEqual({ properties: ['123456789'], seen: [] })
  await expect(dialog.getByText('Waiting to import…')).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Import' })).toHaveCount(0)

  api.analyticsSummary = { first: '2026-11-23', last: '2026-12-20', sessions: 1234, nowhere: 5, missing: 3 }
  api.analytics.s1 = [property({
    parts: [part('total', { revenue_hidden: 30 }), part('landing', { sampled: 2, held_back: 1 }), part('landing-source', { days: 0, why: 'refused' })],
  })]
  await expect(dialog.getByText('1,234 sessions')).toBeVisible()
  await expect(page.getByText('3 of these days aren’t in, so this can be too low.')).toBeVisible()
  await expect(dialog.getByText('Another 5 sessions came to its host with no page named by Google')).toBeVisible()
  await expect(dialog.getByText('Revenue is unknown on 30 days')).toBeVisible()
  await expect(dialog.getByText('Property 123456789 · days in Australia/Sydney time · AUD')).toBeVisible()
  await dialog.getByText('What is imported').click()
  await expect(dialog.getByText('estimated by Google from a sample on 2 days, small numbers held back by Google on 1 day')).toBeVisible()
  await expect(dialog.getByText('refused by Google')).toBeVisible()
  await expectNoPageOverflow(page)
})

test('with the account gone, what was imported still shows', async ({ page, api }) => {
  await page.goto('/settings/sites')
  await expect(page.getByRole('button', { name: /^Google Analytics for/ })).toHaveCount(0)
  api.analytics.s1 = [property({ status: 'failed', error: 'No Google account is connected.' })]
  await page.reload()
  await page.getByRole('button', { name: /^Google Analytics for/ }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('No Google account is connected for Google Analytics, so nothing new can be imported.')).toBeVisible()
  await expect(dialog.getByText('400 days of figures, 16 Nov 2025 to 20 Dec 2026')).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Import' })).toHaveCount(0)
})

test('new days can be turned off, and what is wrong shows on the site', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  api.analytics.s1 = [property({ shared: 1 })]
  api.analyticsWarnings = [
    { site_id: 's1', number: '9', name: 'Example shop', message: 'No import has finished for 4 days.', stops: true, imported_at: '2026-12-21T02:00:00Z', under_way: false, next_due: null },
    { site_id: 's1', number: '10', name: 'Example blog', message: 'Revenue isn’t known.', stops: false, imported_at: null, under_way: false, next_due: null },
  ]
  await page.goto('/settings/sites')
  await expect(page.getByRole('alert')).toHaveCount(1)
  await expect(page.getByRole('alert')).toContainText('Google Analytics, Example shop (9): No import has finished for 4 days.')
  await expect(page.getByText('Google Analytics, Example blog (10): Revenue isn’t known.')).toBeVisible()
  await page.getByRole('button', { name: /^Google Analytics for/ }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Another site uses this property, so this changes it there too.')).toBeVisible()
  const sent = page.waitForRequest('**/analytics/automatic')
  await dialog.getByRole('checkbox', { name: 'Import new days of Example shop automatically' }).click()
  expect((await sent).postDataJSON()).toEqual({ property_id: 'a1', on: false })
  await expect(dialog.getByRole('checkbox', { name: 'Import new days of Example shop automatically' })).not.toBeChecked()
})

test('history is kept when a property is taken off, and deleted only by its name', async ({ page, api }) => {
  api.google.configured = true
  api.google.accounts = [account()]
  api.analyticsAvailable.properties = [{ number: '123456789', name: 'Example shop', in_account: 'Agency', history: null }]
  api.analytics.s1 = [property()]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: /^Google Analytics for/ }).click()
  await page.getByRole('button', { name: 'Choose properties' }).click()
  await page.getByRole('checkbox', { name: /Example shop/ }).uncheck()
  await expect(page.getByRole('radio', { name: /Stop importing, keep the history/ })).toBeChecked()
  await page.getByRole('button', { name: 'Save properties' }).click()
  await expect(page.getByText('No properties chosen yet.')).toBeVisible()
  await page.keyboard.press('Escape')
  const kept = page.getByRole('region', { name: 'Kept Google Analytics history' })
  await expect(kept.getByText('Property 123456789 · 400 days, from 16 Nov 2025 to 20 Dec 2026')).toBeVisible()
  await kept.getByRole('button', { name: 'Delete the history of Example shop' }).click()
  const dialog = page.getByRole('dialog')
  const gone = dialog.getByRole('button', { name: 'Delete for good' })
  await expect(gone).toBeDisabled()
  await expect(dialog).toContainText('Example shop: Property 123456789 · 400 days')
  await dialog.getByRole('textbox').fill('Example shop')
  const sent = page.waitForRequest('**/analytics/kept/a1/delete')
  await gone.click()
  expect((await sent).postDataJSON()).toEqual({ name: 'Example shop', days: 400, first: '2025-11-16', last: '2026-12-20', parts: 3600 })
  await expect(kept.getByText('Being deleted…')).toBeVisible()
})

test('deleting a site asks about each kind of history on its own', async ({ page, api }) => {
  api.analytics.s1 = [property()]
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Delete Example' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('group', { name: 'Google Analytics history' })).toBeVisible()
  await expect(dialog.getByRole('group', { name: 'Search Console history' })).toHaveCount(0)
  await dialog.getByRole('radio', { name: /Delete the history/ }).check()
  api.analyticsKept = [{ id: 'a1', number: '123456789', name: 'Example shop', deleting: false, days: 400, first: '2025-11-16', last: '2026-12-20', parts: 3600 }]
  await dialog.getByRole('button', { name: 'Delete site' }).click()
  await expect(page.getByRole('dialog', { name: 'Delete this history for good?' })).toContainText('Everything imported from Google Analytics for Example shop.')
})

for (const width of [1440, 390]) {
  for (const colorScheme of ['light', 'dark'] as const) {
    test(`warnings, the switch and kept history fit at ${width} px in the ${colorScheme} theme`, async ({ page, api }) => {
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme })
      const name = 'A property with quite a long name for one website'
      api.google.configured = true
      api.google.accounts = [account()]
      api.analytics.s1 = [property({ name, shared: 1 })]
      api.analyticsWarnings = [
        { site_id: 's1', number: '9', name, message: 'Google no longer accepts the account this is read with, so no new figures come in. Press Reconnect in Settings → Integrations.', stops: true, imported_at: '2026-12-21T02:00:00Z', under_way: false, next_due: '2026-12-23T03:20:00Z' },
        { site_id: 's1', number: '10', name: 'Example blog', message: 'Revenue isn’t known: no connected account is allowed to see it. Everything else comes in. To fill it in, connect an account that can see revenue.', stops: false, imported_at: null, under_way: false, next_due: null },
      ]
      api.analyticsKept = [{ id: 'a9', number: '9', name, deleting: false, days: 400, first: '2025-11-16', last: '2026-12-20', parts: 3600 }]
      await page.goto('/settings/sites')
      await expect(page.getByRole('region', { name: 'Kept Google Analytics history' })).toBeVisible()
      const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)
      expect(await fits()).toBe(true)
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/keep-sites-${width}-${colorScheme}.png`, fullPage: true })
      await page.getByRole('button', { name: /^Google Analytics for/ }).click()
      await expect(page.getByRole('checkbox', { name: /automatically/ })).toBeVisible()
      expect(await fits()).toBe(true)
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/keep-dialog-${width}-${colorScheme}.png` })
    })
  }
}
