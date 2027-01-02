import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { chooseDates } from './dates.ts'
import { fill, visitTable, VISITS_SCREEN } from './analytics-screen-data.ts'

// The Analytics screen (decision 0143). Every figure is made up.

test.beforeEach(({ api }) => fill(api))

for (const width of [390, 768, 1100, 1440]) {
  test(`one chart over one table at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/analytics')
    const chart = page.getByRole('region', { name: 'Visits' })
    await expect(chart.getByRole('button', { name: 'Sessions' })).toContainText('2,480')
    await expect(chart.getByRole('button', { name: 'Revenue' })).toContainText('$7,441')
    await expect(page.getByRole('button', { name: 'Organic Search', exact: true })).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('each tile turns its line on or off, says what it counts, and one always stays', async ({ page }) => {
  await page.goto('/sites/s1/analytics')
  const chart = page.getByRole('region', { name: 'Visits' })
  await expect(chart.locator('[data-line]')).toHaveCount(2)
  await expect(chart.getByRole('button', { name: 'New people' })).toHaveAttribute('title', /first visit/)
  await chart.getByRole('button', { name: 'Engagement' }).click()
  await expect(chart.locator('[data-line]')).toHaveCount(3)
  for (const name of ['Sessions', 'Key events', 'Engagement']) await chart.getByRole('button', { name }).click()
  await expect(chart.locator('[data-line="engagement"]')).toHaveCount(1)
})

test('the chart is read with the arrow keys, and days that may change are dotted', async ({ page }) => {
  await page.goto('/sites/s1/analytics')
  const chart = page.getByRole('region', { name: 'Visits' })
  await expect(chart.locator('[data-line="sessions"] [data-changing]')).toHaveCount(2)
  await chart.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('3 Nov 2026: Sessions 70, was 60. Key events 5, was 4')
  for (let n = 0; n < 9; n++) await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('12 Nov 2026: missing')
})

test('a row narrows the whole screen, one way at a time', async ({ page, api }) => {
  await page.goto('/sites/s1/analytics')
  await page.getByRole('button', { name: 'Organic Search', exact: true }).click()
  await expect(page.getByRole('group', { name: 'List' }).getByRole('button')).toHaveText(['Landing pages', 'Dates'])
  await expect.poll(() => api.visitsAsked.at(-1)).toEqual({ cut: 'channel', value: 'Organic Search' })
  await expect.poll(() => api.visitTablesAsked.at(-1)).toMatchObject({ cut: 'channel', value: 'Organic Search', by: 'pages' })
  await page.getByRole('button', { name: 'Stop showing only Organic Search' }).click()
  await expect(page.getByRole('group', { name: 'List' }).getByRole('button')).toHaveCount(8)
  // One Google couldn't place can be looked at as well.
  await page.getByRole('button', { name: 'Countries' }).click()
  await page.getByRole('button', { name: 'Unknown' }).click()
  await expect.poll(() => api.visitsAsked.at(-1)).toEqual({ cut: 'country' })
})

test('a key event has nothing but how many there were', async ({ page }) => {
  await page.goto('/sites/s1/analytics?by=events&sort=revenue')
  await expect(page.getByRole('columnheader')).toHaveText(['Key event', 'Key events', 'Share'])
  await page.getByRole('button', { name: 'request_quote' }).click()
  await expect(page.getByRole('region', { name: 'Visits' }).getByRole('button')).toHaveCount(1)
  await expect(page.getByRole('columnheader', { name: 'Sessions' })).toHaveCount(0)
})

test('a landing page opens beside the list, and leads to its brief', async ({ page }) => {
  await page.goto('/sites/s1/analytics?by=pages')
  const title = page.getByRole('button', { name: 'How to look after your gutters, part 1', exact: true })
  await title.click()
  const panel = page.getByRole('complementary', { name: 'Details for How to look after your gutters, part 1' })
  await expect(panel.getByRole('button', { name: 'Sessions' })).toContainText('480')
  await expect(panel.getByText('1m 24s')).toBeVisible()
  await expect(panel.getByRole('cell', { name: 'source-11.example / referral' })).toHaveCount(0)
  await panel.getByRole('button', { name: 'Show all 12' }).click()
  await expect(panel.getByRole('cell', { name: 'source-11.example / referral' })).toBeVisible()
  await expect(panel.getByRole('button', { name: /^Optimize/ })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(title).toBeFocused()
  // One the site doesn't know has its visits all the same.
  await page.getByRole('button', { name: '/shop/', exact: true }).click()
  await expect(page.getByRole('complementary', { name: 'Details for /shop/' }).getByRole('heading', { name: 'Channels' })).toBeVisible()
})

test('dates, search and order are asked of the table, and the download has them too', async ({ page, api }) => {
  await page.goto('/sites/s1/analytics?by=pages')
  await chooseDates(page, { range: 'Last 16 months', compare: 'none' })
  await page.getByLabel('Search landing pages').fill('guide')
  await page.getByRole('columnheader', { name: 'Revenue' }).getByRole('button').click()
  const wanted = { range: '487', compare: 'none', by: 'pages', q: 'guide', sort: 'revenue', direction: 'desc' }
  await expect.poll(() => api.visitTablesAsked.at(-1)).toEqual(wanted)
  const link = new URL((await page.getByRole('link', { name: 'Export' }).getAttribute('href'))!, 'http://x')
  expect(link.pathname).toBe('/api/sites/s1/visits.csv')
  expect(Object.fromEntries(link.searchParams)).toEqual(wanted)
})

test('what is unknown or left out is said, and never drawn as nought', async ({ page, api }) => {
  api.visits = { ...structuredClone(VISITS_SCREEN), revenue_unknown: 'currencies', left_out: { short: 2, sampled: 0, held_back: 3, rolled_up: 1, nowhere: 12 } }
  api.visits!.chart!.now.revenue = null
  await page.goto('/sites/s1/analytics')
  await expect(page.getByRole('region', { name: 'Visits' }).getByRole('button', { name: 'Revenue' })).toContainText('–')
  await expect(page.getByText('in more than one currency')).toBeVisible()
  await expect(page.getByText('On 2 days, counting the dates these are compared with, data was imported for only some')).toBeVisible()
  await page.getByText('Why totals can differ from Google Analytics').click()
  await expect(page.getByText('Google didn’t record a landing page for 12 visits began on')).toBeVisible()
})

test('a newest day that isn’t in breaks the dotted line', async ({ page, api }) => {
  const none = { sessions: null, new_people: null, engagement: null, time: null, key_events: null, revenue: null }
  api.visits!.chart!.changing[0] = { day: '2026-12-01', missing: true, ...none }
  await page.goto('/sites/s1/analytics')
  const chart = page.getByRole('region', { name: 'Visits' })
  // A dot on its own, joined to nothing.
  await expect(chart.locator('[data-line="sessions"] circle[data-changing]')).toHaveCount(1)
  await expect(chart.locator('[data-line="sessions"] polyline[data-changing]')).toHaveCount(0)
})

test('beside a page, a list that isn’t in is never shown as nought', async ({ page, api }) => {
  Object.assign(api.pageVisits!, { sources: [], lacks: [{ by: 'sources', absent: true, missing: 28 }, { by: 'channels', absent: false, missing: 2 }, { by: 'events', absent: false, missing: 3 }], events: [] })
  await page.goto('/sites/s1/analytics?by=pages')
  await page.getByRole('button', { name: /^How to look after your gutters, part 1/ }).first().click()
  const panel = page.getByRole('complementary')
  await expect(panel.getByText('Google hasn’t given these for these dates.')).toBeVisible()
  await expect(panel.getByText('2 days are missing, so totals may be low.')).toBeVisible()
  await expect(panel.getByText('None on imported days. 3 days are missing.')).toBeVisible()
})

test('a list Google won’t give says so', async ({ page, api }) => {
  api.visitTables.countries = visitTable('countries', [], { absent: true, refused: true })
  await page.goto('/sites/s1/analytics?by=countries')
  await expect(page.getByRole('heading', { name: 'Google has no breakdown for this site by country' })).toBeVisible()
})

test('a site without Google Analytics is asked to connect it', async ({ page, api }) => {
  api.visits = null
  await page.goto('/sites/s1/search-console')
  await page.getByRole('link', { name: 'Analytics', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Connect Google Analytics' })).toHaveAttribute('href', '/settings/sites')
})

test('AI tools say what they miss, and lead to all of them over time or to one', async ({ page, api }) => {
  await page.goto('/sites/s1/analytics?by=ai')
  await expect(page.getByText('Many are missing: apps and copied links')).toBeVisible()
  await page.getByRole('button', { name: 'See all AI tools over time' }).click()
  await expect.poll(() => api.visitsAsked.at(-1)).toEqual({ cut: 'ai' })
  await expect(page.getByRole('button', { name: 'Stop showing only All AI tools' })).toBeVisible()
  await page.getByRole('button', { name: 'ChatGPT', exact: true }).click()
  await expect.poll(() => api.visitsAsked.at(-1)).toEqual({ cut: 'ai', value: 'ChatGPT' })
  await expect(page.getByRole('group', { name: 'List' }).getByRole('button')).toHaveText(['Landing pages', 'Dates'])
})
