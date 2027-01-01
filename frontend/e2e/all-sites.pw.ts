import { fill, fillAttention, fillGroup } from './all-sites-data.ts'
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

test('a group has its own total and says what is left out of it', async ({ page, api }) => {
  fillGroup(api)
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites')
    await page.getByRole('button', { name: 'Group: All sites' }).click()
    await page.getByRole('button', { name: /^Home services/ }).click()
    await expect(page).toHaveURL('/sites?group=g1')
    await expect(names(page)).toHaveCount(4)
    const total = page.getByRole('region', { name: 'Total' })
    await expect(total).toContainText('6,040')
    await expect(total).toContainText('2 of 4 sites added up')
    await total.getByRole('button', { name: 'Which are left out?' }).click()
    await expect(total).toContainText('Pine Street Yoga: already counted in Harbor Gutters')
    await expect(total).toContainText('Lakeview Vets: no figures yet')
    await expectNoPageOverflow(page)
  }
})

test('leaving a group says nothing of the other sites until their figures are in', async ({ page, api }) => {
  fillGroup(api)
  api.allSites.sites = api.allSites.sites.filter((s) => s.id !== 's3')
  await page.goto('/sites?group=g1')
  await expect(names(page)).toHaveCount(4)
  await page.route(/\/api\/all-sites(\?|$)/, (route) => route.fulfill({ status: 500, json: { detail: 'Try later' } }))
  await page.getByRole('button', { name: 'Group: Home services' }).click()
  await page.getByRole('button', { name: 'All sites', exact: true }).last().click()
  await expect(names(page)).toHaveCount(8)
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Connect Search Console' })).toHaveCount(0)
})

test('a group is made, changed and deleted', async ({ page, api }) => {
  await page.goto('/sites')
  await page.getByRole('button', { name: 'Group: All sites' }).click()
  await page.getByRole('button', { name: 'New group' }).click()
  await page.getByLabel('Name').fill('Two of them')
  await page.getByRole('checkbox', { name: 'Maple Dental' }).check()
  await page.getByRole('checkbox', { name: 'Corner Books' }).check()
  await page.getByRole('button', { name: 'Make group' }).click()
  await expect(page).toHaveURL('/sites?group=g1')
  await expect(names(page)).toHaveCount(2)
  await page.getByRole('button', { name: 'Edit', exact: true }).click()
  await page.getByRole('checkbox', { name: 'Corner Books' }).uncheck()
  await page.getByLabel('Share with everyone in this workspace').check()
  const asked = api.attentionAsked
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(names(page)).toHaveText(['Maple Dental'])
  // What needs attention is of the sites now in it.
  await expect.poll(() => api.attentionAsked).toBeGreaterThan(asked)
  expect(api.allSites.groups).toMatchObject([{ name: 'Two of them', shared: true, sites: ['s3'] }])
  await page.getByRole('button', { name: 'Edit', exact: true }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await page.getByRole('button', { name: 'Delete the group, keep its sites' }).click()
  await expect(page).toHaveURL('/sites')
  await expect(names(page)).toHaveCount(8)
})

test('a group that is gone leads back to all sites', async ({ page }) => {
  await page.goto('/sites?group=old')
  await expect(page.getByRole('alert')).toContainText('That group is gone.')
  await page.getByRole('button', { name: 'See all sites' }).click()
  await expect(page).toHaveURL('/sites')
  await expect(names(page)).toHaveCount(8)
})

test('what needs attention comes first, with why and how it is worked out', async ({ page, api }) => {
  fillAttention(api)
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites')
    const panel = page.getByRole('region', { name: 'Needs attention' })
    await expect(panel.getByRole('listitem')).toHaveCount(3)
    await expect(panel.getByRole('listitem').first()).toContainText('Old Mill Bakery and Lakeview Vets: no new figures')
    await expect(panel).toContainText('1,130 fewer clicks (38%)')
    await expect(panel).toContainText('Shown 42% less. Position went from 9.1 to 11.2.')
    await expect(panel.getByRole('link', { name: '/roof-repair-after-storms' })).toHaveAttribute('href', /search-console\?range=2026-11-03_2026-11-30&compare=2026-10-06_2026-11-02&by=pages&show=declining&open=https/)
    await expect(panel).toContainText('CTR went from 2.7% to 2.0%.')
    await expect(panel).toContainText('It fell 7% at this time last year.')
    await panel.getByRole('button', { name: 'Show all 4' }).click()
    await expect(panel.getByRole('listitem')).toHaveCount(4)
    await panel.getByRole('button', { name: 'How this is worked out' }).click()
    await expect(page.getByText('Left out, as they fell at this time last year too, and by little more now: Maple Dental.')).toBeVisible()
    await expectNoPageOverflow(page)
  }
})

test('what needs attention says so when it does not load', async ({ page, api }) => {
  const kept = api.attention
  api.attention = null
  await page.goto('/sites')
  await expect(page.getByRole('alert')).toContainText('What needs attention didn’t load.')
  api.attention = kept
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('nothing is said when nothing needs attention', async ({ page }) => {
  await page.goto('/sites')
  await expect(names(page)).toHaveCount(8)
  await expect(page.getByRole('region', { name: 'Needs attention' })).toHaveCount(0)
})
