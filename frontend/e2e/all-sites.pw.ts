import { fill } from './all-sites-data.ts'
import { chooseDates } from './dates.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Every site beside the others (decision 0220). Every site and figure is made up.

test.beforeEach(({ api }) => fill(api))
const names = (page: import('@playwright/test').Page) => page.getByRole('link', { name: /Harbor|Summit|Maple|Brightside|Old Mill|Lakeview|Corner|Pine/ })

for (const width of [390, 768, 1100, 1440]) {
  test(`the table and the cards fit at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites')
    await expect(names(page)).toHaveCount(8)
    for (const view of ['Table', 'Cards']) {
      await page.getByRole('button', { name: view }).click()
      await expect(names(page)).toHaveCount(8)
      await expect(page.getByText('12,480')).toBeVisible()
      await expectNoPageOverflow(page)
    }
    // The way of showing them is kept in this browser.
    await page.reload()
    await expect(page.getByRole('button', { name: 'Cards' })).toHaveAttribute('aria-pressed', 'true')
  })
}

test('they sort by clicks, by the biggest fall and by name', async ({ page }) => {
  await page.goto('/sites')
  const order = () => names(page).allTextContents().then((all) => all.map((n) => n.split(' ')[0]))
  await expect.poll(order).toEqual(['Maple', 'Harbor', 'Summit', 'Brightside', 'Old', 'Pine', 'Corner', 'Lakeview'])
  await page.getByLabel('Sort by').selectOption('Biggest fall')
  // One whose figures stopped or began late has not fallen.
  await expect.poll(order).toEqual(['Summit', 'Pine', 'Maple', 'Harbor', 'Brightside', 'Old', 'Corner', 'Lakeview'])
  await expect(page).toHaveURL('/sites?sort=fall')
  await page.getByLabel('Sort by').selectOption('Name')
  await expect.poll(order).toEqual(['Brightside', 'Corner', 'Harbor', 'Lakeview', 'Maple', 'Old', 'Pine', 'Summit'])
})

test('each says what is known of it and no more', async ({ page }) => {
  await page.goto('/sites')
  const row = (name: string) => page.getByRole('row', { name: new RegExp(name) })
  await expect(row('Summit')).toContainText('worse by 1,130')
  await expect(row('Brightside')).toContainText('640+')
  await expect(row('Brightside')).toContainText('Figures start 9 Nov 2026')
  await expect(row('Old Mill').getByRole('link', { name: 'Needs attention' })).toHaveAttribute('href', '/settings/sites')
  await expect(row('Lakeview')).toContainText('Importing 120 of 480 days')
  await expect(row('Corner').getByRole('link', { name: 'Connect Search Console' })).toBeVisible()
  await expect(row('Corner')).not.toContainText('0')
})

test('the dates are asked of the server and go along to a site', async ({ page, api }) => {
  await page.goto('/sites')
  await expect(names(page).first()).toHaveAttribute('href', '/sites/s3/overview')
  api.allSites.dates!.compare = 'last_year'
  await chooseDates(page, { compare: 'last_year' })
  await expect.poll(() => api.allSitesAsked.at(-1)).toEqual({ compare: 'last_year' })
  await expect(names(page).first()).toHaveAttribute('href', '/sites/s3/overview?compare=last_year')
})

test('a site can be pinned to the top, hidden and found again', async ({ page }) => {
  await page.goto('/sites')
  const options = async (site: string, choice: string) => {
    await page.getByRole('button', { name: `Options for ${site}` }).click()
    await page.getByRole('button', { name: choice, exact: true }).click()
  }
  await options('Pine Street Yoga', 'Pin to top')
  await expect(names(page).first()).toHaveText('Pine Street Yoga')
  await options('Maple Dental', 'Hide')
  await expect(names(page)).toHaveCount(7)
  await page.getByLabel('Search sites').fill('maple')
  await expect(names(page)).toHaveText(['Maple Dental'])
  await page.getByLabel('Search sites').fill('')
  await page.getByRole('button', { name: 'Show 1 hidden site' }).click()
  await options('Maple Dental', 'Stop hiding')
  await expect(page.getByRole('button', { name: /hidden/ })).toHaveCount(0)
  await expect(names(page)).toHaveCount(8)
})

test('a choice that did not save says so', async ({ page }) => {
  await page.route('**/api/all-sites/*/choice', (route) => route.fulfill({ status: 500, json: { detail: 'Something went wrong' } }))
  await page.goto('/sites')
  await page.getByRole('button', { name: 'Options for Maple Dental' }).click()
  await page.getByRole('button', { name: 'Hide', exact: true }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(names(page)).toHaveCount(8)
})

test('figures still being added up arrive by themselves', async ({ page, api }) => {
  const ready = structuredClone(api.allSites)
  api.allSites = { ...ready, counting: true, sites: ready.sites.map((s) => ({ ...s, state: 'counting' as const, now: null, before: null, clicks: [], clicks_before: [] })) }
  await page.goto('/sites')
  await expect(page.getByText('Adding up…').first()).toBeVisible()
  api.allSites = ready
  await expect(page.getByText('12,480')).toBeVisible({ timeout: 8000 })
})

test('a week beside a month is not offered as a fall', async ({ page, api }) => {
  api.allSites.dates!.before = { start: '2026-06-01', end: '2026-10-31' }
  await page.goto('/sites?sort=fall')
  await expect(names(page).first()).toHaveText('Maple Dental')
  await expect(page.getByLabel('Sort by')).toHaveValue('clicks')
  await expect(page.getByRole('option', { name: 'Biggest fall' })).toHaveCount(0)
})
