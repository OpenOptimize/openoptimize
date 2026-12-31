import type { NotFoundRow } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill } from './analytics-screen-data.ts'
import { SCREEN } from './search-console-data.ts'

// Addresses people land on that the site has no page at (decision 0146). All made up.

const row = (path: string, more: Partial<NotFoundRow> = {}): NotFoundRow => ({
  name: `www.example.com${path}`, address: `https://www.example.com${path}`, title: 'Page not found', views: 12, before: 20,
  came: [{ source: 'other.example/list', views: 9 }, { source: '', views: 3 }], more: 0, ai: [], made_up: false, was_page: false, nearest: null, ...more,
})

test.beforeEach(({ api }) => {
  fill(api)
  api.notFound = {
    search: structuredClone(SCREEN.search), titles: ['page not found', 'error 404'], usual: true, total: 2, views: 24, page: 1, page_size: 50, absent: false, refused: false, coming: false, missing: 0, compared: true, partial: false,
    rows: [
      row('/guides/a-very-long-address-that-nobody-ever-wrote-about-cleaning-gutters-in-winter', { ai: [{ source: 'ChatGPT', views: 9 }], came: [{ source: 'chatgpt.com', views: 12 }], made_up: true, nearest: { id: 'p1', address: 'https://www.example.com/guides/gutters/', title: 'Clean your gutters' } }),
      row('/old', { was_page: true, before: null }),
    ],
  }
})

for (const width of [390, 768, 1100, 1440]) {
  test(`each address says where people came from and where it could lead at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/analytics')
    await page.getByRole('link', { name: 'Pages not found' }).click()
    const first = page.getByRole('listitem').filter({ hasText: 'a-very-long-address' })
    await expect(first).toContainText('Likely made up by ChatGPT')
    await expect(first.getByRole('link', { name: 'Clean your gutters' })).toHaveAttribute('href', 'https://www.example.com/guides/gutters/')
    await expect(page.getByRole('listitem').filter({ hasText: '/old' })).toContainText('Has been a page here')
    await expectNoPageOverflow(page)
  })
}

test('the list is narrowed, and the wording can be changed', async ({ page, api }) => {
  await page.goto('/sites/s1/analytics/not-found')
  await page.getByLabel('Show').selectOption('ai')
  await expect.poll(() => api.notFoundAsked.at(-1)).toEqual({ show: 'ai' })
  await page.getByRole('button', { name: 'Change the wording' }).click()
  await page.getByLabel('One phrase on each line').fill('Nothing here\n\nOh dear')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(api.notFound!.titles).toEqual(['Nothing here', 'Oh dear'])
})

test('figures not in yet are never shown as nobody', async ({ page, api }) => {
  Object.assign(api.notFound!, { absent: true, coming: true, rows: [], total: 0 })
  await page.goto('/sites/s1/analytics/not-found')
  await expect(page.getByText('Pages not found are still coming in')).toBeVisible()
  await expect(page.getByText('Nobody landed')).toHaveCount(0)
})

test('with no import under way, it says how to start one', async ({ page, api }) => {
  Object.assign(api.notFound!, { absent: true, coming: false, rows: [], total: 0 })
  await page.goto('/sites/s1/analytics/not-found')
  await expect(page.getByText('Pages not found haven’t come in yet')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Import now in Settings' })).toHaveAttribute('href', '/settings/sites')
})

test('views are not compared while days are missing', async ({ page, api }) => {
  Object.assign(api.notFound!, { compared: false })
  for (const one of api.notFound!.rows) one.before = null
  await page.goto('/sites/s1/analytics/not-found')
  await expect(page.getByText('so views aren’t compared')).toBeVisible()
})
