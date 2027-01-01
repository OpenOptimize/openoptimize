import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { chooseDates } from './dates.ts'
import { own, table, SCREEN, fill } from './search-console-data.ts'

// The Search Console screen (decision 0113). Every figure is made up.

test.beforeEach(({ api }) => fill(api))

for (const width of [390, 768, 1100, 1440]) {
  test(`one chart over one table at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    const chart = page.getByRole('region', { name: 'Performance' })
    await expect(chart.getByRole('button', { name: 'Total clicks' })).toHaveAttribute('aria-pressed', 'true')
    await expect(chart.getByRole('img')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'gutter cleaning', exact: true })).toBeVisible()
    await expect(page.getByText('Google anonymizes the queries behind 40 of 100 clicks.')).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

test('each tile turns its line on or off, and one always stays', async ({ page }) => {
  await page.goto('/sites/s1/search-console')
  const chart = page.getByRole('region', { name: 'Performance' })
  await expect(chart.locator('[data-line]')).toHaveCount(2)
  await chart.getByRole('button', { name: 'Average position' }).click()
  await expect(chart.locator('[data-line]')).toHaveCount(3)
  for (const name of ['Total clicks', 'Total impressions', 'Average position']) await chart.getByRole('button', { name }).click()
  await expect(chart.locator('[data-line="position"]')).toHaveCount(1)
})

test('the chart is read with the arrow keys, and days that may change are dotted', async ({ page }) => {
  await page.goto('/sites/s1/search-console')
  const chart = page.getByRole('region', { name: 'Performance' })
  await expect(chart.locator('[data-line="clicks"] [data-changing]')).toHaveCount(2)
  await chart.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('3 Nov 2026: Clicks 3, was 2. Impressions 100, was 90')
  for (let n = 0; n < 9; n++) await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('12 Nov 2026: missing')
  for (let n = 0; n < 30; n++) await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('2 Dec 2026: Clicks 1. Impressions 30. May still change')
})

test('the search type changes everything, in Google’s words', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console?country=aus')
  await page.getByRole('button', { name: 'Search type: Web: text-based' }).click()
  await expect(page.getByRole('group', { name: 'Search type' }).getByRole('button')).toHaveText(['Web: text-based', 'Generative AI', 'Web: multimodal', 'Image'])
  await page.getByRole('button', { name: 'Web: Generative AI' }).click()
  await expect(page.getByRole('group', { name: 'List' }).getByRole('button')).toHaveText(['Pages', 'Countries', 'Devices', 'Dates'])
  await expect(page.getByRole('button', { name: 'Average position' })).toHaveCount(0)
  await expect(page.getByRole('columnheader', { name: 'Position' })).toHaveCount(0)
  await expect.poll(() => api.performanceAsked.at(-1)).toMatchObject({ type: 'web-ai', country: 'aus' })
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ type: 'web-ai', country: 'aus', by: 'pages' })
})

test('dates, country and device are asked of the chart and the table', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console')
  await chooseDates(page, { range: 'Last 16 months', compare: 'none' })
  await page.getByLabel('Country').selectOption('New Zealand')
  await page.getByLabel('Device').selectOption('Mobile')
  const wanted = { range: '487', compare: 'none', country: 'nzl', device: 'mobile' }
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual(wanted)
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject(wanted)
})

test('filters changed faster than the screen can draw all stick', async ({ page, api, browserName }) => {
  test.skip(browserName !== 'chromium', 'only Chromium can be slowed down')
  await page.goto('/sites/s1/search-console')
  await expect(page.getByLabel('Country')).toBeVisible()
  const slow = await page.context().newCDPSession(page)
  await slow.send('Emulation.setCPUThrottlingRate', { rate: 20 })
  await chooseDates(page, { range: 'Last 16 months', compare: 'none' })
  await page.getByLabel('Country').selectOption('New Zealand')
  await page.getByLabel('Device').selectOption('Mobile')
  // Whether they stick is settled by now. How long so slow a browser takes to ask for them is not the point.
  await slow.send('Emulation.setCPUThrottlingRate', { rate: 1 })
  await expect.poll(() => api.performanceAsked.at(-1)).toEqual({ range: '487', compare: 'none', country: 'nzl', device: 'mobile' })
})

test('a country leads to its queries', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console?by=countries')
  await expect(page.getByRole('button', { name: 'Unknown' })).toBeVisible()
  await page.getByRole('button', { name: 'Australia' }).click()
  await expect(page.getByRole('button', { name: 'Queries' })).toHaveAttribute('aria-pressed', 'true')
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ by: 'queries', country: 'aus' })
})

test('the table is narrowed, and only the filters go along to another list', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console')
  await page.getByLabel('Position', { exact: true }).selectOption('4 to 10 (11)')
  await page.getByLabel('Show', { exact: true }).selectOption('Declining')
  await page.getByLabel('Search queries').fill('gutter')
  await page.getByRole('button', { name: 'Filters' }).click()
  await page.getByRole('button', { name: 'Add filter' }).click()
  await page.getByRole('textbox', { name: 'Value' }).fill('ladder')
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ band: '10', show: 'declining', q: 'gutter', filters: JSON.stringify([{ on: 'query', operator: 'contains', value: 'ladder', to: '' }]) })
  await page.keyboard.press('Escape')
  await expect(page.getByRole('list', { name: 'Filters in use' })).toHaveText('Query contains ladder')
  // Part of the list, so nothing can be said of what Google anonymizes.
  await expect(page.getByText('Google anonymizes')).toHaveCount(0)
  await page.getByRole('group', { name: 'List' }).getByRole('button', { name: 'Pages' }).click()
  await expect.poll(() => api.tablesAsked.at(-1)).toEqual({ type: 'web', by: 'pages', filters: JSON.stringify([{ on: 'query', operator: 'contains', value: 'ladder', to: '' }]) })
  await expect(page.getByLabel('Search URLs')).toHaveValue('')
})

for (const width of [390, 1440]) {
  test(`a query opens its own chart and pages at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    await page.getByRole('button', { name: 'gutter cleaning', exact: true }).click()
    const panel = page.getByRole('complementary', { name: 'Details for gutter cleaning' })
    await expect(panel.getByRole('region', { name: 'Performance' })).toBeVisible()
    await expect(panel.getByRole('listitem')).toHaveCount(2)
    await panel.getByRole('button', { name: /^Optimize/ }).click()
    await expect(page.getByRole('dialog')).toContainText('Optimize this page')
    await page.keyboard.press('Escape')
    await panel.getByRole('button', { name: 'Close' }).click()
    await expect(page.getByRole('button', { name: 'gutter cleaning', exact: true })).toBeFocused()
    await expectNoPageOverflow(page)
  })
}

test('a page opens the same panel as on Pages', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/search-console?by=pages')
  await page.getByRole('button', { name: own(1).title, exact: true }).click()
  await expect(page.getByRole('complementary', { name: /^Details/ })).toContainText('Target keyword')
  await expect(page.getByRole('link', { name: '/shop/', exact: true })).toBeVisible()
})

test('what isn’t in yet is said', async ({ page, api }) => {
  Object.assign(api.performance!.search, { importing: true, days_done: 3, days_total: 90 })
  api.performanceTables.queries = table('queries', [], { absent: true })
  await page.goto('/sites/s1/search-console?country=aus&device=mobile')
  await expect(page.getByRole('progressbar', { name: 'Import' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Queries by country and device are still importing' })).toBeVisible()
  api.performance = { ...SCREEN, chart: null, search: { ...SCREEN.search, state: 'connect' } }
  await page.reload()
  await expect(page.getByRole('link', { name: 'Connect Search Console' })).toBeVisible()
})

test('it is only in the menu for owners and admins', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/search-console')
  await expect(page.getByRole('navigation', { name: 'Example' }).getByRole('link')).toHaveText(['Overview', 'Opportunities', 'Pages', 'Groups', 'Reports', 'Changes', 'Alerts', 'Search Console', 'Analytics', 'Bing', 'Crawlers', 'Indexing', 'Core Web Vitals'])
  api.role = 'member'
  await page.reload()
  await expect(page.getByRole('navigation', { name: 'Example' }).getByRole('link')).toHaveText(['Overview', 'Pages', 'Groups', 'Changes'])
  await expect(page.getByRole('heading', { name: 'Only owners and admins can see Search Console' })).toBeVisible()
})
