import type { SeoTest, SeoTestResult } from '../src/lib/types.ts'
import { BRIEF_ID, connection } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill } from './search-console-data.ts'

// SEO tests (decision 0173). Every test and figure is made up.

const flights = { id: 'p1', title: 'Cheap flights to Bali', address: 'https://example.com/au/flights' }
const seoTest = (id: string, name: string, more: Partial<SeoTest> = {}): SeoTest => ({ id, name, changed: '2026-10-20', weeks: 4, ready: '2026-11-17', over: true, pages: [flights], by: 'Sam', brief: null, revision: null, score: null, score_before: null, ...more })
const n = (clicks: number, position = 6.2) => ({ clicks, impressions: clicks * 30, ctr: 0.033, position })
const similar = Array.from({ length: 8 }, (_, i) => ({ page: { id: `q${i}`, title: `Similar guide ${i + 1}`, address: `https://example.com/au/guide-${i}` }, now: n(300 - i), before: n(310 - i) }))
const result = (more: Partial<SeoTestResult> = {}): SeoTestResult => ({
  state: 'up', before: { start: '2026-09-22', end: '2026-10-19' }, after: { start: '2026-10-21', end: '2026-11-17' }, low: 0.08, high: 0.31, similar_change: -0.03, weeks: 52, now: n(410, 5.1), was: n(355),
  pages: [{ page: flights, now: n(410), before: n(355) }], similar, unread: 3, young: [], cut_short: 0, updates: ['October core update'], changes: [{ day: '2026-11-02', page: flights }], ...more,
})
const unsaid = { low: null, high: null, similar_change: null, now: null, was: null, pages: [], similar: [], unread: 0, young: [], cut_short: 0, updates: [], changes: [] }

test.beforeEach(({ api }) => {
  fill(api)
  api.pageNames = [flights]
  api.seoTests = [
    seoTest('t1', 'Shorter titles', { score: 74.2, score_before: 51, brief: 'b1', revision: 4 }),
    seoTest('t2', 'New FAQ', { changed: '2026-11-20', ready: '2026-12-18', over: false }),
    seoTest('t3', 'Price table'),
  ]
  api.testResults = { t1: result(), t2: result({ state: 'early', ...unsaid }), t3: result({ state: 'none', low: -0.09, high: 0.12, updates: [], changes: [] }) }
  api.marks = [{ kind: 'test', id: 't1', start: '2026-10-20', end: '2026-10-20', title: 'Shorter titles', whole_site: false, pages: [flights], at: null, by: 'Sam', brief: null, revision: null, score: null }]
})

for (const width of [1440, 390]) {
  test(`a test says what the change did, and how that was worked out, at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/changes')
    await page.getByRole('link', { name: 'Shorter titles' }).click()
    await expect(page.getByText('+8% to +31% clicks')).toBeVisible()
    await expect(page.getByText('355 before, 410 after (+15%)')).toBeVisible()
    await expect(page.getByText('51 before, 74 after')).toBeVisible()
    await expect(page.getByText('October core update')).toBeVisible()
    await expect(page.getByText('3 weren’t read both before and after')).toBeVisible()
    await expectNoPageOverflow(page)
    const like = page.getByRole('region', { name: 'Similar pages' })
    await expect(like.getByRole('link')).toHaveCount(5)
    await like.getByRole('button', { name: 'Show all 8' }).click()
    await expect(like.getByRole('link')).toHaveCount(8)
    await like.getByRole('link').first().click()
    await expect(page).toHaveURL(/\/pages\?q=.*guide-0&open=q0/)
  })
}

test('it says when it can’t tell yet, and when there is no clear effect', async ({ page }) => {
  await page.goto('/sites/s1/changes?kind=test&open=t2')
  await expect(page.getByText('Too early to say')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Similar pages' })).toHaveCount(0)
  await page.getByRole('button', { name: /Price table/ }).click()
  await expect(page.getByText('No clear effect')).toBeVisible()
  await expect(page.getByText('Somewhere from −9% to +12%')).toBeVisible()
})

test('one is started, and deleted', async ({ page, api }) => {
  api.seoTests = []
  await page.goto('/sites/s1/changes?kind=test')
  await page.getByRole('button', { name: 'Start test' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('What changed').fill('New intro')
  await dialog.getByLabel('Day it changed').fill('2026-12-01')
  await dialog.getByRole('button', { name: '6', exact: true }).click()
  await dialog.getByRole('button', { name: /Cheap flights/ }).click()
  await dialog.getByRole('button', { name: 'Start test' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.testsStarted).toEqual([{ name: 'New intro', changed: '2026-12-01', weeks: 6, pages: ['p1'] }])
  await page.getByRole('button', { name: 'Delete test' }).click()
  await page.getByRole('button', { name: 'Delete for good' }).click()
  await expect(page.getByText('No tests yet')).toBeVisible()
})

test('a link to an older test opens its page, and the others can still be reached', async ({ page, api }) => {
  api.seoTests = Array.from({ length: 25 }, (_, i) => seoTest(`n${i}`, `Test number ${i + 1}`))
  api.testResults = Object.fromEntries(['n22', 't26'].map((id) => [id, result({ state: 'early', ...unsaid })]))
  await page.goto('/sites/s1/changes?kind=test&open=n22')
  await expect(page.getByText('Page 2 of 2')).toBeVisible()
  await expect(page.getByText('Too early to say')).toBeVisible()
  await page.getByRole('button', { name: 'Previous page' }).click()
  await expect(page.getByText('Page 1 of 2')).toBeVisible()
  await expect(page.getByRole('button', { name: /Test number 1\b/ })).toBeVisible()
  // One started from the second page is shown where it is.
  await page.getByRole('button', { name: 'Next page' }).click()
  await expect(page.getByText('Page 2 of 2')).toBeVisible()
  await page.getByRole('button', { name: 'Start test' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('What changed').fill('New intro')
  await dialog.getByRole('button', { name: /Cheap flights/ }).click()
  await dialog.getByRole('button', { name: 'Start test' }).click()
  await expect(page.getByRole('button', { name: /New intro/ })).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByText('Page 1 of 2')).toBeVisible()
})

test('someone without the figures sees that there is a test, not what it found', async ({ page, api }) => {
  api.role = 'member'
  await page.goto('/sites/s1/changes?kind=test&open=t1')
  await expect(page.getByText('Owners and admins see what it did')).toBeVisible()
  await expect(page.getByText('+8% to +31%')).toHaveCount(0)
})

test('a live page updated from here can be tested in a click', async ({ page, api }) => {
  api.connections = [connection()]
  api.found = { id: 12, type: 'page', title: 'Gutter cleaning', link: 'https://example.com/clean-gutters/', status: 'publish', slug: 'clean-gutters', nested: false, by: 'source', can_update: true, version: 'v1', keeps_versions: true, other: '' }
  api.sends = [{ sending: false, progress: '', sent_at: '2026-12-31T00:00:00Z', post: { link: 'https://example.com/clean-gutters/', edit_link: 'https://example.com/e', status: 'publish', date: null, slug: 'clean-gutters', asked_slug: '' } }]
  api.testOffer = { site: 's1', send: 'a1', day: '2026-12-30', page: { id: 'p9', title: 'Gutter cleaning', address: 'https://example.com/clean-gutters/' } }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Update the live page' }).click()
  await dialog.getByRole('button', { name: 'Start SEO test' }).click()
  await expect(dialog.getByText('SEO test started. It needs figures up to 5 Jan 2027.')).toBeVisible()
  expect(api.testsStarted).toEqual([{ name: 'Updated Gutter cleaning', weeks: 4, send: 'a1' }])
  await dialog.getByRole('link', { name: 'See the test' }).click()
  await expect(page).toHaveURL(/\/sites\/s1\/changes\?kind=test&open=t4$/)
})
