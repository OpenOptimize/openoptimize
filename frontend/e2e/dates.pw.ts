import type { Page } from '@playwright/test'
import { chooseDates } from './dates.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill, SCREEN } from './search-console-data.ts'

// The dates of a site's screens (decision 0118). Figures are held from 1 June 2025 to 30 November 2026, but for 12 November.

test.beforeEach(({ api }) => fill(api))

const box = (page: Page) => page.getByRole('dialog', { name: 'Dates' })
const day = (page: Page, name: string) => box(page).getByRole('button', { name: new RegExp(`${name} November 2026`) })
async function open(page: Page) {
  await page.goto('/sites/s1/search-console')
  await page.getByRole('button', { name: /^Dates: Last 28 days vs previous period/ }).click()
  await expect(box(page)).toBeVisible()
}

for (const width of [320, 390, 768, 1440]) {
  test(`the calendar fits at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    await expect(box(page).getByRole('table')).toHaveCount(width < 760 ? 1 : 2)
    await expectNoPageOverflow(page)
    expect(await box(page).evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0)
    await expect(box(page).getByRole('button', { name: 'Apply' })).toBeInViewport()
  })
}

test('two days are picked from the calendar, either way round', async ({ page, api }) => {
  await open(page)
  await day(page, 'Friday,? 20').click()
  await expect(box(page).getByRole('button', { name: 'Apply' })).toBeDisabled()
  await day(page, 'Tuesday,? 10').click()
  const dates = box(page).getByRole('group', { name: 'Dates', exact: true })
  await expect(dates.getByLabel('From')).toHaveValue('2026-11-10')
  await expect(dates).toContainText('11 days')
  // The period before moves with them.
  await expect(box(page)).toContainText('30 Oct to 9 Nov 2026')
  await box(page).getByRole('button', { name: 'Apply' }).click()
  await expect(box(page)).toHaveCount(0)
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual({ range: '2026-11-10_2026-11-20' })
  await expect(page).toHaveURL(/range=2026-11-10_2026-11-20/)
})

test('days without figures say so, and those before or after them can’t be picked', async ({ page }) => {
  await open(page)
  await expect(day(page, 'Thursday,? 12')).toHaveAccessibleName(/no figures$/)
  await expect(day(page, 'Wednesday,? 11')).not.toHaveAccessibleName(/no figures/)
  await expect(box(page).getByRole('button', { name: 'Later' })).toBeDisabled()
  await box(page).getByRole('button', { name: 'All dates' }).click()
  for (let n = 0; n < 20 && await box(page).getByRole('button', { name: 'Earlier' }).isEnabled(); n++) await box(page).getByRole('button', { name: 'Earlier' }).click()
  await expect(box(page).getByRole('table', { name: 'June 2025' })).toBeVisible()
})

test('any dates can be compared with', async ({ page, api }) => {
  await open(page)
  await box(page).getByLabel('Compare with').selectOption('custom')
  const other = box(page).getByRole('group', { name: 'Compared dates' })
  // From the dates it was comparing with.
  await expect(other.getByLabel('From')).toHaveValue('2026-10-06')
  await other.getByLabel('From').fill('2025-11-03')
  await other.getByLabel('To').fill('2025-11-30')
  await expect(box(page).getByRole('table', { name: 'November 2025' })).toBeVisible()
  await box(page).getByRole('button', { name: 'Apply' }).click()
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual({ compare: '2025-11-03_2025-11-30' })
})

test('a comparison without all its days isn’t offered', async ({ page }) => {
  await open(page)
  await box(page).getByRole('button', { name: 'All dates' }).click()
  await expect(box(page).getByLabel('Compare with').getByRole('option')).toHaveText(['Custom dates', 'No comparison'])
  await box(page).getByRole('button', { name: 'Last 7 days' }).click()
  await expect(box(page).getByLabel('Compare with')).toHaveValue('previous')
})

test('the calendar is moved through with the arrow keys', async ({ page, browserName }) => {
  test.skip(browserName === 'webkit', 'Safari moves focus to buttons its own way')
  await open(page)
  await day(page, 'Tuesday,? 3').focus()
  await page.keyboard.press('ArrowLeft')
  await page.keyboard.press('ArrowUp')
  await expect(box(page).getByRole('button', { name: /26 October 2026/ })).toBeFocused()
  await page.keyboard.press('PageUp')
  await expect(box(page).getByRole('button', { name: /26 September 2026/ })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(box(page)).toHaveCount(0)
})

test('the pages list has the same dates', async ({ page, api }) => {
  Object.assign(api.sitePages, { all: 1, search: SCREEN.search })
  await page.goto('/sites/s1/pages')
  await chooseDates(page, { range: 'Last month' })
  // Only what was changed is in the address.
  await expect(page).toHaveURL('/sites/s1/pages?range=last_month')
})

test('a site with only a few days of figures can still compare and apply', async ({ page, api }) => {
  Object.assign(api.performance!.search, { first: '2026-11-21', compare: '', before: null, spans: { 7: { start: '2026-11-24', end: '2026-11-30' }, 28: { start: '2026-11-03', end: '2026-11-30' } } })
  await page.goto('/sites/s1/search-console')
  await page.getByRole('button', { name: /^Dates: / }).click()
  await box(page).getByLabel('Compare with').selectOption('custom')
  const other = box(page).getByRole('group', { name: 'Compared dates' })
  await other.getByLabel('From').fill('2026-11-21')
  await other.getByLabel('To').fill('2026-11-23')
  await box(page).getByRole('button', { name: 'Apply' }).click()
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual({ compare: '2026-11-21_2026-11-23' })
})

test('what is applied is what was shown, whatever the address asked for before', async ({ page, api }) => {
  // Too few days are held to compare with last year, so it falls back, here as on the server.
  api.performance!.search.first = '2026-06-01'
  await page.goto('/sites/s1/search-console?compare=last_year')
  await page.getByRole('button', { name: /^Dates: / }).click()
  await expect(box(page).getByLabel('Compare with')).toHaveValue('previous')
  await box(page).getByRole('button', { name: 'Last 7 days' }).click()
  await box(page).getByRole('button', { name: 'Apply' }).click()
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual({ range: '7', compare: 'last_year' })
  // Opened again before new figures are in, it starts from what was asked for.
  await page.getByRole('button', { name: /^Dates: / }).click()
  await expect(box(page).getByRole('button', { name: 'Last 7 days' })).toHaveAttribute('aria-pressed', 'true')
})

test('dates of another length don’t say what gained or lost clicks', async ({ page, api }) => {
  fillOpportunities(api)
  await page.goto('/sites/s1/search-console')
  await expect(page.getByLabel('Show', { exact: true })).toBeVisible()
  Object.assign(api.performance!.search, { compare: '2026-10-06_2026-10-12', before: { start: '2026-10-06', end: '2026-10-12' } })
  await page.goto(`/sites/s1/search-console?filters=${encodeURIComponent(JSON.stringify([{ on: 'clicks_change', operator: 'at_most', value: '-1' }]))}`)
  await expect(page.getByText('was 80', { exact: true })).toBeVisible()
  await expect(page.getByLabel('Show', { exact: true })).toHaveCount(0)
  await expect(page.getByText(/^Change in clicks/)).toHaveCount(0)
  await page.goto('/sites/s1/overview')
  await expect(page.getByText('was 80', { exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'See all: Losing clicks' })).toHaveCount(0)
})
