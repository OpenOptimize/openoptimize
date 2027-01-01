import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fillVitals, NONE } from './vitals-data.ts'

// The Core Web Vitals screen (decision 0199). Every figure is made up.

test.beforeEach(({ api }) => fillVitals(api))
const open = (page: import('@playwright/test').Page, tail = '') => page.goto(`/sites/s1/web-vitals${tail}`)

for (const width of [390, 768, 1100, 1440]) {
  test(`the site, the share of clicks and each page at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    const site = page.getByRole('region', { name: 'Whole site' })
    await expect(site.getByText('Passes', { exact: true })).toBeVisible()
    await expect(site.getByRole('button', { name: /^LCP/ })).toContainText('2.2 s')
    const share = page.getByRole('region', { name: 'Pages that pass' })
    await expect(share.getByText('61%').first()).toBeVisible()
    await expect(share.getByRole('button', { name: /^No data/ })).toContainText('90 pages')
    await expect(page.getByRole('button', { name: /part 2/ }).first()).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('the chart is read with the arrow keys, by figure, and a week left out is a gap', async ({ page }) => {
  await open(page)
  const site = page.getByRole('region', { name: 'Whole site' })
  await expect(site.locator('svg polyline')).toHaveCount(2)
  await site.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(site.locator('[aria-live]')).toHaveText('10 May to 6 June 2026: 3.4 s')
  for (let n = 0; n < 9; n++) await page.keyboard.press('ArrowRight')
  await expect(site.locator('[aria-live]')).toContainText('No data')
  await site.getByRole('button', { name: /^CLS/ }).click()
  await expect(site.getByText('Good up to 0.1')).toBeVisible()
})

test('the device, the result and the order are in the address and in what is asked', async ({ page, api }) => {
  await open(page)
  await page.getByRole('button', { name: 'Desktop' }).click()
  await expect(page.getByRole('region', { name: 'Whole site' }).getByText('Doesn’t pass')).toBeVisible()
  await page.getByRole('region', { name: 'Pages that pass' }).getByRole('button', { name: /^No data/ }).click()
  await page.getByRole('columnheader', { name: 'LCP' }).getByRole('button').click()
  await expect.poll(() => api.vitalsAsked.at(-1)).toEqual({ form: 'desktop', state: 'none', sort: 'lcp', direction: 'desc' })
  await expect(page).toHaveURL(/form=desktop&state=none&sort=lcp/)
})

test('a page shows both devices, and keeps the past of one with no figures now', async ({ page }) => {
  await open(page)
  await page.getByRole('button', { name: /part 2/ }).first().click()
  const panel = page.getByRole('complementary', { name: /part 2/ })
  await expect(panel.getByRole('region', { name: 'Phone' }).getByText('4.6 s')).toBeVisible()
  const desktop = panel.getByRole('region', { name: 'Desktop' })
  await expect(desktop.getByText('No data', { exact: true })).toBeVisible()
  await expect(desktop.getByRole('img')).toBeVisible()
  await expect(panel.getByRole('link', { name: /slows it down/ })).toHaveAttribute('href', /pagespeed\.web\.dev\/analysis\?url=https%3A%2F%2Fwww\.example\.com/)
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
})

test('without a key it says who has to add one', async ({ page, api }) => {
  const { standing } = api.vitals!
  Object.assign(standing, { ready: false, on: false, site: { phone: { ...NONE, state: 'unknown', checked: null }, desktop: { ...NONE, state: 'unknown', checked: null } } })
  standing.shares.phone.pages = { passes: 0, fails: 0, unsure: 0, none: 0, unknown: 120 }
  await open(page)
  await expect(page.getByText('Whoever runs this install has to add a Google key')).toBeVisible()
  await expect(page.getByRole('link', { name: 'How to add the key' })).toBeVisible()
  standing.ready = true
  await page.reload()
  await page.getByRole('button', { name: 'Start checking' }).click()
  await expect(page.getByRole('button', { name: 'Stop checking' })).toBeVisible()
  await expect(page.getByText('120 pages to go')).toBeVisible()
})

test('a refused key is said, and can be tried again', async ({ page, api }) => {
  api.vitals!.standing.problem = 'key'
  await open(page)
  await expect(page.getByText('Google refused this install’s key')).toBeVisible()
  await page.getByRole('button', { name: 'Try again now' }).click()
  await expect(page.getByText('Google refused this install’s key')).toBeHidden()
})

test('without Search Console it is the share of pages', async ({ page, api }) => {
  for (const form of ['phone', 'desktop'] as const) api.vitals!.standing.shares[form].clicks = null
  for (const row of api.vitals!.list.rows) row.clicks = null
  await open(page)
  const share = page.getByRole('region', { name: 'Pages that pass' })
  await expect(share.getByText('12%')).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'Clicks' })).toHaveCount(0)
})
