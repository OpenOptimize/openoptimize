import type { Idea, IdeaList, Opportunity, OpportunityList, Site } from '../src/lib/types.ts'
import type { MockApi } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// The Opportunities screen (decision 0114). Every figure is made up.

const numbers = (clicks: number, impressions: number, position: number | null) => ({ clicks, impressions, ctr: impressions ? clicks / impressions : null, position })
const one = (n: number, more: Partial<Opportunity> = {}): Opportunity => ({
  id: `page-${n}`, address: `https://www.example.com/guides/gutter-guide-${n}/`, title: `How to look after your gutters, part ${n}`, brief: null,
  keyword: `gutter care ${n}`, keyword_source: 'suggested', keyword_better: '', keyword_position: 8, keyword_shared: false,
  score: null, score_at: null, score_old: false, score_error: '', paid: false, now: numbers(20, 500, 8), before: numbers(60, 700, 5), queries: null,
  why: ['losing', 'close'], estimate: { clicks: 40, lost: 40, impressions: 500, now: 20, position: 8, then: 50 }, ...more,
})
const SITE: Site = {
  id: 's1', name: 'Example', home: 'https://www.example.com/', is_default: true, scopes: [{ host: 'www.example.com', path: '/', kind: 'include' }], markets: [{ country: 'AU', language: 'en', is_primary: true }],
  sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z', page_count: 120, read_cost_max: 0, find_status: 'done', find_error: '', find_problems: [], found_at: null,
  index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false,
  limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
}
const LIST: OpportunityList = {
  rows: [
    one(1),
    one(2, { why: ['close'], before: numbers(18, 480, 9), brief: 'b1', keyword_source: 'brief', score: 62, score_at: '2026-12-20T00:00:00Z', estimate: { clicks: 30, lost: 0, impressions: 500, now: 20, position: 8, then: 50 } }),
    one(3, { why: ['losing'], keyword: '', keyword_source: '', estimate: { clicks: 12, lost: 12, impressions: null, now: null, position: null, then: null } }),
  ],
  total: 3, all: 3, dismissed: 1, pages: 120, page: 1, page_size: 50, rate: 0.1, cost: 0.03, cost_paid: 0.005,
  search: {
    state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', range: '28', compare: 'previous', ranges: ['28'], compares: ['previous'],
    period: { start: '2026-11-03', end: '2026-11-30' }, before: { start: '2026-10-06', end: '2026-11-02' }, missing: null, partial: false,
  },
}

const idea = (keyword: string, impressions: number, more: Partial<Idea> = {}): Idea => ({ keyword, impressions, position: 34.2, address: 'https://www.example.com/guides/gutter-guide-1/', page: 'page-1', title: 'How to look after your gutters, part 1', brief: null, paid: false, ...more })
const IDEAS: IdeaList = {
  rows: [idea('roof leak repair cost', 640), idea('how to unblock a downpipe without a plumber', 310, { brief: 'b1' }), idea('rainwater tank sizes', 90, { address: 'https://www.example.com/shop/', page: null, title: '' })],
  total: 3, all: 3, dismissed: 1, pages: 120, page: 1, page_size: 50, cost: 0.03, search: LIST.search,
}

export function fill(api: MockApi) {
  api.ideas = structuredClone(IDEAS)
  api.sites = [structuredClone(SITE)]
  api.opportunities = structuredClone(LIST)
  api.sitePage = { points: [], searches: [] }
}
test.beforeEach(({ api }) => fill(api))
const open = (page: import('@playwright/test').Page, tail = '') => page.goto(`/sites/s1/opportunities${tail}`)
const bare = (api: MockApi, more: Partial<OpportunityList>) => Object.assign(api.opportunities!, { rows: [], total: 0, all: 0, dismissed: 0, ...more })

for (const width of [390, 768, 1100, 1440]) {
  test(`each page says why it is there and what is next at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    await expect(page.getByRole('button', { name: /part 1/ }).first()).toBeVisible()
    await expect(page.getByText('Close to the top').locator('visible=true').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Optimise/ }).first()).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('the panel shows how the potential clicks were worked out', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  await page.getByRole('button', { name: LIST.rows[1]!.title }).first().click()
  await expect(page.getByText('Could bring about 30 more clicks in 28 days.')).toBeVisible()
  await expect(page.getByText('An estimate: 500 impressions for “gutter care 2” × 10.0%, your site’s CTR at position 3, is 50 clicks. It gets 20 now.')).toBeVisible()
  await expectNoPageOverflow(page)
})

test('without enough data there is no estimate, and it says so', async ({ page, api }) => {
  api.opportunities!.rate = null
  api.opportunities!.rows = [one(1, { estimate: null })]
  await open(page)
  await expect(page.getByRole('columnheader', { name: 'Potential clicks' })).toHaveCount(0)
  await expect(page.getByRole('columnheader', { name: 'Impressions' })).toHaveAttribute('aria-sort', 'descending')
  await page.getByRole('button', { name: LIST.rows[0]!.title }).first().click()
  await expect(page.getByText('Too little data to estimate the clicks it could bring.')).toBeVisible()
})

test('the list is narrowed and sorted on the server', async ({ page, api }) => {
  await open(page)
  await page.getByLabel('Why', { exact: true }).selectOption('Losing clicks')
  await page.getByLabel('Search pages').fill('part')
  await page.getByRole('button', { name: 'Clicks', exact: true }).click()
  await expect.poll(() => api.opportunitiesAsked.at(-1)).toEqual({ why: 'losing', q: 'part', sort: 'clicks', direction: 'desc' })
})

test('ticked pages are built once the cost is seen', async ({ page, api }) => {
  api.optimiseCost = { to_build: 1, have_brief: 1, without_keyword: 1, cost: 0.03 }
  await open(page)
  await page.getByLabel('Select every page listed').check()
  await expect(page.getByRole('button', { name: 'Assign' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Optimise', exact: true }).first().click()
  const dialog = page.getByRole('dialog', { name: 'Build 1 brief?' })
  await expect(dialog).toContainText('Your live pages won’t change.')
  await expect(dialog).toContainText('1 page without a target keyword will be skipped.')
  await expect(dialog).toContainText('1 page with a brief already will be skipped.')
  expect(api.optimised).toEqual([])
  await dialog.getByRole('button', { name: 'Build briefs' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.optimised).toEqual([{ pages: ['page-1', 'page-2', 'page-3'], agreed: 0.03 }])
})

test('pages are assigned to a guest writer', async ({ page, api }) => {
  api.guestPeople = 2
  await open(page)
  await page.getByLabel(`Select ${LIST.rows[0]!.title}`).check()
  await page.getByRole('button', { name: 'Assign' }).click()
  const dialog = page.getByRole('dialog', { name: 'Assign 2 pages?' })
  await dialog.getByLabel('Writer').selectOption('Person 3')
  await dialog.getByRole('button', { name: 'Assign' }).click()
  await expect.poll(() => api.optimised).toEqual([{ pages: ['page-1'], agreed: 0.06, writer: 'u3' }])
})

test('pages are dismissed, and brought back', async ({ page, api }) => {
  await open(page)
  await page.getByLabel(`Select ${LIST.rows[2]!.title}`).check()
  await page.getByRole('button', { name: 'Dismiss', exact: true }).click()
  await expect.poll(() => api.dismissed).toEqual([{ pages: ['page-3'], back: false }])
  await page.getByRole('button', { name: 'Dismissed 1' }).click()
  await expect.poll(() => api.opportunitiesAsked.at(-1)).toEqual({ dismissed: 'true' })
  await page.getByLabel(`Select ${LIST.rows[2]!.title}`).check()
  await page.getByRole('button', { name: 'Bring back' }).click()
  await expect.poll(() => api.dismissed.at(-1)).toEqual({ pages: ['page-3'], back: true })
  await expect(page.getByRole('button', { name: 'Dismissed 1' })).toBeVisible()
})

test('with nothing to show it says why, and what to do', async ({ page, api }) => {
  bare(api, {})
  await open(page)
  await expect(page.getByText('Nothing needs work right now')).toBeVisible()
  bare(api, { all: 4 })
  await page.reload()
  await expect(page.getByText('No pages match')).toBeVisible()
  bare(api, { search: { ...LIST.search, state: 'connect', period: null, before: null } })
  await page.reload()
  await expect(page.getByRole('link', { name: 'Connect Search Console' })).toBeVisible()
  bare(api, { pages: 0 })
  await page.reload()
  await expect(page.getByRole('link', { name: 'Find pages' })).toBeVisible()
})

test('the limits are changed in the site’s settings', async ({ page, api }) => {
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: /Edit/ }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByText('Opportunities', { exact: true }).click()
  await dialog.getByLabel('Impressions, at least').fill('40')
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect.poll(() => api.sites[0]!.limits.close_impressions).toBe(40)
})

for (const width of [390, 768, 1100, 1440]) {
  test(`content ideas are listed at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    await page.getByRole('button', { name: 'Content ideas' }).click()
    await expect(page.getByText('roof leak repair cost')).toBeVisible()
    await expect(page.getByText('Google hides rare queries, so there may be more.')).toBeVisible()
    await expect(page.getByRole('link', { name: 'How to look after your gutters, part 1' }).first()).toHaveAttribute('href', '/sites/s1/pages?q=%2Fguides%2Fgutter-guide-1%2F&open=page-1')
    await expectNoPageOverflow(page)
  })
}

test('an idea becomes a brief for the site and its main country, once the cost is seen', async ({ page, api }) => {
  await open(page, '?tab=ideas')
  await page.getByRole('button', { name: 'Create brief for roof leak repair cost' }).click()
  const dialog = page.getByRole('dialog', { name: 'Build a brief for “roof leak repair cost”?' })
  await expect(dialog).toContainText('Up to US$0.03.')
  expect(api.briefsAsked).toEqual([])
  await dialog.getByRole('button', { name: 'Build brief' }).click()
  await expect(page).toHaveURL(/\/briefs\//)
  expect(api.briefsAsked).toEqual([{ keyword: 'roof leak repair cost', country: 'AU', language: 'en', site: 's1' }])
})

test('an idea with a brief opens it', async ({ page }) => {
  await open(page, '?tab=ideas')
  await expect(page.getByRole('link', { name: 'Open the brief for how to unblock a downpipe without a plumber' })).toHaveAttribute('href', '/briefs/b1')
})

test('several ideas are built together, dismissed and brought back', async ({ page, api }) => {
  await open(page, '?tab=ideas')
  await page.getByLabel('Select every idea listed').check()
  await page.getByRole('button', { name: 'Create briefs' }).click()
  const dialog = page.getByRole('dialog', { name: 'Build 2 briefs?' })
  await expect(dialog).toContainText('1 idea with a brief already will be skipped.')
  await dialog.getByRole('button', { name: 'Build briefs' }).click()
  const all = IDEAS.rows.map((r) => r.keyword)
  await expect.poll(() => api.ideasSent).toEqual([['briefs', { ideas: all, agreed: 0.05 }]])
  await expect(dialog).toHaveCount(0)
  await page.getByLabel('Select rainwater tank sizes').check()
  await page.getByRole('button', { name: 'Dismiss', exact: true }).click()
  await expect.poll(() => api.ideasSent.at(-1)).toEqual(['dismiss', { ideas: ['rainwater tank sizes'], back: false }])
  await page.getByRole('button', { name: 'Dismissed 1' }).click()
  await expect.poll(() => api.ideasAsked.at(-1)).toEqual({ dismissed: 'true' })
  await page.getByLabel('Select rainwater tank sizes').check()
  await page.getByRole('button', { name: 'Bring back' }).click()
  await expect.poll(() => api.ideasSent.at(-1)).toEqual(['dismiss', { ideas: ['rainwater tank sizes'], back: true }])
})

test('ideas are searched and sorted on the server, and there may be none', async ({ page, api }) => {
  await open(page, '?tab=ideas')
  await page.getByLabel('Search ideas').fill('roof')
  await page.getByRole('button', { name: 'Position' }).click()
  await expect.poll(() => api.ideasAsked.at(-1)).toEqual({ q: 'roof', sort: 'position', direction: 'asc' })
  Object.assign(api.ideas!, { rows: [], total: 0, all: 0, dismissed: 0 })
  await page.reload()
  await expect(page.getByText('No ideas right now')).toBeVisible()
  await page.getByRole('button', { name: 'Pages to optimise' }).click()
  await expect(page.getByRole('button', { name: LIST.rows[0]!.title }).first()).toBeVisible()
})
