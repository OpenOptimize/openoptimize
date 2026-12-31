import type { SearchUpdate } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill } from './search-console-data.ts'

// Google's search updates and what each did (decision 0171). Every update and figure is made up.

const update = (id: string, name: string, more: Partial<SearchUpdate> = {}): SearchUpdate => ({
  id, name, link: `https://status.search.google.com/incidents/${id}`, announced: null, start: '2026-10-06', end: '2026-10-19', source: 'web', state: 'none', ready: null,
  before: { start: '2026-09-08', end: '2026-10-05' }, after: { start: '2026-10-20', end: '2026-11-16' }, clicks_before: 1467, clicks_after: 1204, change: -0.179, ordinary: { low: -0.12, high: 0.14, count: 41 }, also: [], ...more,
})
const none = { before: null, after: null, clicks_before: null, clicks_after: null, change: null, ordinary: null }

test.beforeEach(({ api }) => {
  fill(api)
  api.marks = [{ kind: 'update', id: 'u3', start: '2026-11-10', end: '2026-11-24', title: 'November core update', whole_site: true, pages: [], at: null, by: '', brief: null, revision: null, score: null }]
  api.searchUpdates = {
    read: '2026-12-02T01:00:00Z', failed: false, on: true,
    updates: [
      update('u5', 'January core update', { ...none, state: 'announced', start: null, end: null, announced: '2026-12-01' }),
      update('u4', 'December spam update', { ...none, state: 'running', start: '2026-12-01', end: null }),
      update('u3', 'November core update', { ...none, state: 'early', start: '2026-11-10', end: '2026-11-28', ready: '2026-12-05' }),
      update('u2', 'October core update', { state: 'down', also: ['October spam update'] }),
      update('u1', 'October spam update', { state: 'short', ordinary: null }),
      update('u0', 'September spam update', { change: -0.02, clicks_after: 1438 }),
    ],
  }
})

for (const width of [1440, 390]) {
  test(`each update says what it did at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/changes?kind=update')
    for (const said of ['Announced 1 Dec 2026', 'Still rolling out', 'Needs figures up to 5 Dec 2026', 'Clicks down 18%', 'Not enough history', 'No clear change']) await expect(page.getByText(said)).toBeVisible()
    await page.getByRole('button', { name: /October core update/ }).click()
    await expect(page.getByText('1,467 clicks before, 1,204 after (−18%)')).toBeVisible()
    await expect(page.getByText('−12% to +14% from the same comparison at 41 other times')).toBeVisible()
    await expect(page.getByText('October spam update. Their effects can’t be told apart.')).toBeVisible()
    const pages = page.getByRole('region', { name: 'Pages' })
    await expect(pages.getByRole('listitem').first()).toBeVisible()
    await expectNoPageOverflow(page)
    // Every row leads to that page on the same dates.
    await pages.getByRole('link').first().click()
    await expect(page).toHaveURL(/search-console\?range=2026-10-20_2026-11-16&compare=2026-09-08_2026-10-05&by=pages&show=declining&open=/)
  })
}

test('nothing is listed as lost when days are unknown, and a rise below the usual isn’t called a fall', async ({ page, api }) => {
  api.searchUpdates.on = false
  api.searchUpdates.updates = [
    update('m', 'March core update', { state: 'missing', clicks_after: null, change: null, ordinary: null }),
    update('d', 'June core update', { state: 'down', change: 0.07, clicks_after: 1570 }),
  ]
  await page.goto('/sites/s1/changes?kind=update&open=m')
  await expect(page.getByText('Some of these days have no figures')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Pages' })).toHaveCount(0)
  await expect(page.getByText('Worse than usual')).toBeVisible()
  await expect(page.getByText('turned off on this install')).toBeVisible()
})

test('another kind starts at its first page', async ({ page }) => {
  await page.goto('/sites/s1/changes?page=3')
  await page.getByRole('button', { name: 'Notes' }).click()
  await expect(page).toHaveURL(/changes\?kind=note$/)
})

test('an update is on the chart and in the list', async ({ page }) => {
  await page.goto('/sites/s1/search-console')
  const chart = page.getByRole('region', { name: 'Performance' })
  await expect(chart.locator('[data-mark="update"]')).toHaveCount(1)
  await expect(chart.locator('[data-band]')).toHaveCount(1)
  await page.goto('/sites/s1/changes')
  await page.getByRole('link', { name: 'November core update' }).click()
  await expect(page.getByText('Too early to say')).toBeVisible()
})

test('someone without the figures sees when an update was, not what it did', async ({ page, api }) => {
  api.role = 'member'
  await page.goto('/sites/s1/changes?kind=update')
  await expect(page.getByText('November core update')).toBeVisible()
  await expect(page.getByText('Too early to say')).toHaveCount(0)
})
