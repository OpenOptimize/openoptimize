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
