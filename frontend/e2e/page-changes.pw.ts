import type { PageChangeDetail, PageSaid } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill, own } from './search-console-data.ts'

// How a site's pages changed between reads (decision 0172). Every page is made up.

const page1 = { id: own(1).id, title: own(1).title, address: own(1).address }
const page2 = { id: own(2).id, title: own(2).title, address: own(2).address }
const was: PageSaid = {
  address: page1.address, blocked: false, status: 200, redirect: '', title: 'Gutter guards', description: 'Compare gutter guards.', headings: [[1, 'Gutter guards'], [2, 'What they cost']], words: 812,
  text: 'A guard keeps leaves out.\n\nMost cost ten dollars a foot.\n\nAsk for a quote.', links: [], canonical: page1.address, robots: '',
}
const now: PageSaid = { ...was, title: 'Best gutter guards', headings: [[1, 'Gutter guards'], [2, 'What each one costs']], words: 940, text: 'A guard keeps leaves out.\n\nMost cost twelve dollars a foot.\n\nAsk for a quote.', links: [['https://example.com/quote', 'quote']] }
const changed: PageChangeDetail = { id: 'c1', page: page1, found: '2026-11-24T02:00:00Z', since: '2026-11-17T02:00:00Z', changed: ['title', 'headings', 'text', 'links'], status: 200, redirect: '', blocked: false, words: 940, words_before: 812, was, now }

test.beforeEach(({ api }) => {
  fill(api)
  api.pageChanges = [changed, { ...changed, id: 'c2', page: page2, changed: ['status'], status: 404, words: null, words_before: null, now: { ...was, status: 404 } }]
  api.pagesRecorded = 214
  api.rereading = { on: true, pages: 214, paid: 3, ready: true, reading: false, last: '2026-11-24T02:00:00Z', next: '2026-12-01T02:00:00Z' }
})

for (const width of [1440, 390]) {
  test(`each change says when, and shows what was and is, at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/changes')
    await page.getByRole('button', { name: 'Page changes' }).click()
    await expect(page.getByText('Reads 214 pages again every week, free.')).toBeVisible()
    await expect(page.getByText('3 pages need a paid read and are left out.')).toBeVisible()
    await expect(page.getByText('Status now 404')).toBeVisible()
    await page.getByRole('button', { name: /Title · Headings · Text, 812 to 940 words · Links/ }).click()
    await expect(page.locator('ins', { hasText: 'Best' })).toBeVisible()
    await expect(page.locator('del', { hasText: 'ten' })).toBeVisible()
    await expect(page.locator('ins', { hasText: 'twelve' })).toBeVisible()
    await expect(page.locator('ins', { hasText: 'quote → https://example.com/quote' })).toBeVisible()
    await expectNoPageOverflow(page)
    await expect(page.getByRole('link', { name: 'See the page’s figures' })).toHaveAttribute('href', /\/pages\?q=.*&open=/)
  })
}

test('changes can be narrowed to one kind', async ({ page }) => {
  await page.goto('/sites/s1/changes?kind=page')
  await page.getByLabel('What changed').selectOption('status')
  await expect(page.getByText('Status now 404')).toBeVisible()
  await expect(page.getByText(/Text, 812/)).toHaveCount(0)
  await page.getByLabel('What changed').selectOption('robots')
  await expect(page.getByText('No changes like this')).toBeVisible()
})

test('reading them again can be turned off, by those who manage sites', async ({ page, api }) => {
  await page.goto('/sites/s1/changes?kind=page')
  await page.getByRole('button', { name: 'Turn off' }).click()
  await expect(page.getByText('Not reading the pages again. Turned on, it reads 214 pages every week, free.')).toBeVisible()
  expect(api.rereading.on).toBe(false)
  api.role = 'member'
  await page.reload()
  await expect(page.getByText('Not reading the pages again.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Turn on' })).toHaveCount(0)
})

test('a change leads to its page’s figures', async ({ page, api }) => {
  api.sitePages = { ...api.sitePages, rows: [own(1)], total: 1 }
  await page.goto('/sites/s1/changes?kind=page&open=c1')
  await page.getByRole('link', { name: 'See the page’s figures' }).click()
  await expect(page.getByRole('region', { name: 'What changed' })).toBeVisible()
})

test('page changes are off on charts until they are turned on', async ({ page, api }) => {
  api.marks = [{ kind: 'page', id: '2026-11-20', start: '2026-11-20', end: '2026-11-20', title: '12 pages changed', whole_site: false, pages: [], at: null, by: '', brief: null, revision: null, score: null }]
  await page.goto('/sites/s1/search-console')
  const chart = page.getByRole('region', { name: 'Performance' })
  await expect(chart.locator('path').first()).toBeVisible()
  await expect(chart.locator('[data-mark="page"]')).toHaveCount(0)
  await page.getByRole('button', { name: 'Marks' }).click()
  await page.getByRole('switch', { name: /Page changes/ }).or(page.getByRole('checkbox', { name: /Page changes/ })).or(page.getByRole('button', { name: /Page changes/ })).first().click()
  await expect(chart.locator('[data-mark="page"]')).toHaveCount(1)
})

test('a page’s panel lists its own last changes', async ({ page }) => {
  await page.goto(`/sites/s1/search-console?by=pages&open=${encodeURIComponent(page1.address)}`)
  await page.getByRole('region', { name: 'What changed' }).getByRole('link').first().click()
  await expect(page).toHaveURL(/changes\?kind=page&of=.*&open=c1/)
  await expect(page.getByRole('button', { name: 'Show every page' })).toBeVisible()
})
