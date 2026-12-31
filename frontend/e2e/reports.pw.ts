import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill, row } from './reports-data.ts'

// The Reports screen and one report (decision 0150). Every figure is made up.

test.beforeEach(({ api }) => fill(api))
const ONE = '/sites/s1/reports/close-to-the-top'

for (const width of [390, 768, 1100, 1440]) {
  test(`each report has a card that says what it found at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/reports')
    const card = page.getByRole('listitem').filter({ hasText: 'Close to the top' })
    await expect(card.getByText('1,240')).toBeVisible()
    await expect(card.getByText('If all 3 searches reached position 3. An estimate.')).toBeVisible()
    await expectNoPageOverflow(page)
    await card.click()
    await expect(page).toHaveURL(ONE)
  })

  test(`a report lists the searches behind it at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto(ONE)
    await expect(page.getByRole('heading', { name: 'Close to the top' })).toBeVisible()
    await expect(page.getByRole('button', { name: row(1).name, exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Optimize/ })).toHaveCount(2)
    await expectNoPageOverflow(page)
  })
}

test('the menu keeps Reports marked while one is open', async ({ page }) => {
  await page.goto(ONE)
  await expect(page.getByRole('navigation', { name: 'Example' }).getByRole('link', { name: 'Reports' })).toHaveAttribute('aria-current', 'page')
  await page.getByRole('link', { name: 'Back to Reports' }).click()
  await expect(page).toHaveURL('/sites/s1/reports')
})

test('a row says why it is there, and leads to Optimize', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(ONE)
  await page.getByRole('button', { name: row(1).name, exact: true }).click()
  await expect(page.getByText(row(1).why)).toBeVisible()
  await expectNoPageOverflow(page)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: row(1).name, exact: true })).toBeFocused()
  await page.getByRole('button', { name: `Optimize the page for ${row(1).name}` }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
})

test('settings are changed, and only what differs is kept in the address', async ({ page, api }) => {
  await page.goto(ONE)
  const settings = page.getByRole('main').getByRole('button', { name: 'Settings' })
  await settings.click()
  await page.getByLabel('To position').fill('10')
  await page.getByRole('button', { name: 'Apply' }).click()
  await expect.poll(() => api.reportsAsked.at(-1)).toEqual({ settings: '{"last":10}' })
  await expect(settings).toContainText('1 changed')
  // Someone using a keyboard is still where they were.
  await expect(settings).toBeFocused()
  await settings.click()
  await expect(page.getByLabel('To position')).toHaveValue('10')
  await page.getByRole('button', { name: 'Reset' }).click()
  await expect.poll(() => api.reportsAsked.at(-1)).toEqual({})
})

test('the list is searched and sorted on the server', async ({ page, api }) => {
  await page.goto(ONE)
  await page.getByLabel('Find a search').fill('ladder')
  await page.getByRole('button', { name: 'Position', exact: true }).click()
  await expect.poll(() => api.reportsAsked.at(-1)).toEqual({ q: 'ladder', sort: 'position', direction: 'asc' })
})

test('a report is saved under a name, renamed and deleted', async ({ page, api }) => {
  await page.goto(`${ONE}?settings=%7B%22last%22%3A10%7D`)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await page.getByLabel('Name').fill('First page')
  await page.getByRole('dialog').getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'First page' })).toBeVisible()
  expect(api.reports!.saved[0]).toMatchObject({ report: 'close-to-the-top', name: 'First page', settings: { first: 4, last: 10, impressions: 100, goal: 3 }, range: '28' })

  await page.goto('/sites/s1/reports')
  await page.getByRole('link', { name: 'First page' }).click()
  await expect.poll(() => JSON.parse(api.reportsAsked.at(-1)!.settings!).last).toBe(10)
  await page.getByRole('button', { name: 'Saved' }).click()
  await page.getByLabel('Name').fill('Nearly there')
  await page.getByRole('dialog').getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Nearly there' })).toBeVisible()
  await page.getByRole('button', { name: 'Saved' }).click()
  await page.getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByRole('heading', { name: 'Close to the top' })).toBeVisible()
  expect(api.reports!.saved).toEqual([])
})

test('nothing is saved while the figures are still for what was asked before', async ({ page }) => {
  await page.goto(ONE)
  await expect(page.getByRole('button', { name: row(1).name, exact: true })).toBeVisible()
  let go = () => {}
  const held = new Promise<void>((r) => { go = r })
  await page.route('**/reports/close-to-the-top?*', async (route) => { await held; await route.fallback() })
  await page.getByRole('main').getByRole('button', { name: 'Settings' }).click()
  await page.getByLabel('To position').fill('10')
  await page.getByRole('button', { name: 'Apply' }).click()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await page.getByLabel('Name').fill('First page')
  const save = page.getByRole('dialog').getByRole('button', { name: 'Save', exact: true })
  await expect(save).toBeDisabled()
  go()
  await expect(save).toBeEnabled()
})

test('it says how it was worked out and what it leaves out', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(ONE)
  await page.getByRole('button', { name: 'How it’s worked out' }).click()
  await expect(page.getByText('Searches with an average position from 4 to 20, shown at least 100 times.')).toBeVisible()
  await expect(page.getByText(/62 of 120 clicks/)).toBeVisible()
  await expectNoPageOverflow(page)
})

test('a small site is offered what it does have', async ({ page, api }) => {
  Object.assign(api.report!, { rows: [], total: 0, offer: { label: 'Show the 6 searches with at least 10 impressions', settings: { ...api.report!.settings, impressions: 10 } } })
  await page.goto(ONE)
  await expect(page.getByText('No searches at these positions with at least 100 impressions')).toBeVisible()
  await page.getByRole('button', { name: 'Show the 6 searches with at least 10 impressions' }).click()
  await expect.poll(() => api.reportsAsked.at(-1)).toEqual({ settings: '{"impressions":10}' })
})

test('without Search Console there is a way to connect it', async ({ page, api }) => {
  const search = { ...api.report!.search!, state: 'connect' as const, period: null, first: null, last: null }
  api.reports!.search = search
  Object.assign(api.report!, { search, card: null, rows: [], total: 0 })
  for (const path of ['/sites/s1/reports', ONE]) {
    await page.goto(path)
    await expect(page.getByRole('link', { name: 'Connect Search Console' })).toBeVisible()
  }
})

test('a report that looks at everything held has no dates to choose', async ({ page, api }) => {
  api.report!.report = { ...api.report!.report, dates: false }
  await page.goto(ONE)
  await expect(page.getByText('Last 28 days', { exact: true })).toBeVisible()
  await expect(page.getByRole('combobox', { name: 'Dates' })).toHaveCount(0)
})

test('a figure that can’t be known is left blank, and never 0', async ({ page, api }) => {
  api.report!.card = { value: null, kind: 'count', label: '', sentence: 'Too few searches were shown often enough to know your site’s usual CTR.' }
  await page.goto('/sites/s1/reports')
  const card = page.getByRole('listitem').filter({ hasText: 'Close to the top' })
  await expect(card.getByText('Too few searches')).toBeVisible()
  await expect(card).not.toContainText('0')
})

for (const theme of ['light', 'dark'] as const) {
  test(`a search with several pages shows which led each day, in ${theme}`, async ({ page, api }) => {
    await page.emulateMedia({ colorScheme: theme })
    await page.setViewportSize({ width: 390, height: 900 })
    const addresses = ['https://www.example.com/guides/a/', 'https://www.example.com/guides/b/']
    api.report!.rows[0].turns = { start: '2026-07-01', addresses, led: [0, 0, 1, null, 1, 2] }
    await page.goto(ONE)
    await page.getByRole('button', { name: row(1).name, exact: true }).click()
    const drawn = page.locator('section').filter({ hasText: 'Which page led each day' }).last()
    await expect(drawn.getByRole('listitem')).toHaveText([/2 of 5 days/, /2 of 5 days/, /Other pages1 of 5 days/])
    // Unbroken days are one bar.
    await expect(drawn.getByTitle(/^1 July? to 2 July? 2026$/)).toHaveCount(1)
    await expectNoPageOverflow(page)
  })
}

test('cards are asked for again as an import goes on', async ({ page, api }) => {
  await page.clock.install()
  api.reports!.search = { ...api.reports!.search!, importing: true, days_done: 0, days_total: 480 }
  await page.goto('/sites/s1/reports')
  const card = page.getByRole('listitem').filter({ hasText: 'Close to the top' })
  await expect(card.getByText('1,240')).toBeVisible()
  api.report!.card = { ...api.report!.card!, value: 1300 }
  api.reports!.search = { ...api.reports!.search!, days_done: 29 }
  await page.clock.runFor(11_000)
  await expect(card.getByText('1,300')).toBeVisible()
})

for (const [theme, width] of [['light', 1440], ['dark', 390]] as const) {
  test(`a report's columns can be read by pointing and by keyboard at ${width} px in ${theme}`, async ({ page, api }) => {
    await page.emulateMedia({ colorScheme: theme })
    await page.setViewportSize({ width, height: 900 })
    api.report!.report.chart = true
    api.reportChart = {
      kind: 'stack',
      title: 'Searches',
      parts: ['Position 1 to 3', 'Position 4 to 10', 'Position 11 to 20', 'Position 21 and lower'],
      steps: [
        { start: '2026-05-01', end: '2026-05-28', values: [3, 5, 8, 20], part: false },
        { start: '2026-05-29', end: '2026-06-25', values: null, part: true },
        { start: '2026-06-26', end: '2026-07-23', values: [4, 6, 0, 1200], part: true },
      ],
    }
    await page.goto(ONE)
    const chart = page.getByRole('img', { name: /^Searches, / })
    await expect(chart).toBeVisible()
    // Four, none for the one with too much missing, and three where a part has nothing.
    await expect(chart.locator('rect')).toHaveCount(7)
    await chart.focus()
    await page.keyboard.press('ArrowLeft')
    await expect(page.getByRole('figure').getByText('Some days are missing')).toBeVisible()
    await expect(page.getByRole('figure').getByText('1,210', { exact: true })).toBeVisible()
    await page.keyboard.press('ArrowLeft')
    await expect(page.getByRole('figure').getByText('Too many days are missing', { exact: true })).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

for (const [theme, width] of [['light', 1440], ['dark', 390]] as const) {
  test(`a report's calendar is read by day, and its rows are shaded, at ${width} px in ${theme}`, async ({ page, api }) => {
    await page.emulateMedia({ colorScheme: theme })
    await page.setViewportSize({ width, height: 900 })
    Object.assign(api.report!.report, { chart: true, dates: false })
    api.report!.over = 'Last 13 weeks'
    const { key, label } = Object.assign(api.report!.columns[0]!, { shaded: true })
    Object.assign(api.report!.rows[0]!, { shades: { [key]: 1 }, values: { ...api.report!.rows[0]!.values, [key]: 1234567 } })
    // From a Wednesday, and for longer than fits on a phone.
    api.reportChart = { kind: 'days', title: 'Clicks', start: '2025-12-31', values: Array.from({ length: 400 }, (_, n) => (n === 398 ? null : n)) }
    await page.goto(ONE)
    await expect(page.getByText('Last 13 weeks')).toBeVisible()
    const chart = page.getByRole('img', { name: /^Clicks a day, / })
    await expect(chart.locator('rect')).toHaveCount(400)
    await chart.focus()
    await page.keyboard.press('ArrowLeft')
    const said = page.getByRole('figure').locator('b')
    await expect(said).toHaveText('399 clicks')
    await expect(said).toBeInViewport()
    await page.keyboard.press('ArrowUp')
    await expect(said).toHaveText('Missing')
    await page.keyboard.press('ArrowLeft')
    await expect(said).toHaveText('391 clicks')
    const cell = page.locator('[style*="26%"]').first()
    await expect(cell).toBeVisible()
    expect(await cell.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
    await expect(page.getByText(label).locator('visible=true').first()).toBeVisible()
    await expectNoPageOverflow(page)
  })
}

const RANKS = '/sites/s1/reports/rank-tracking'
const ranked = (page: string | null, position: number | null) => row(1, {
  id: `${page ?? 'site'} gutter guards`, name: 'gutter guards', follows: { page }, values: { extra: 1, clicks: null, impressions: null, ctr: null, position },
})

for (const [theme, width] of [['light', 1440], ['dark', 390]] as const) {
  test(`a followed search shows each day, and can be stopped, at ${width} px in ${theme}`, async ({ page, api }) => {
    await page.emulateMedia({ colorScheme: theme })
    await page.setViewportSize({ width, height: 900 })
    // Two with one name are told apart.
    api.report!.rows = [ranked('p1', 4.2), ranked(null, 9)]
    const numbers = { clicks: 1, impressions: 10, ctr: 0.1, position: 4 }
    const none = { clicks: 0, impressions: 0, ctr: null, position: null }
    const point = { before: null, before_start: null, before_end: null, part: false }
    api.followedDays = [numbers, numbers, null, none, numbers].map((now, n) => ({ start: `2026-05-0${n + 1}`, end: `2026-05-0${n + 1}`, now, ...point }))
    await page.goto(RANKS)
    await page.getByRole('button', { name: 'gutter guards', exact: true }).first().click()
    const panel = page.getByRole('complementary', { name: 'Details for gutter guards' })
    await expect(panel.getByRole('heading', { name: 'Position each day, for this page' })).toBeVisible()
    const chart = panel.getByRole('img', { name: /^Position, / }).first()
    await chart.focus()
    await page.keyboard.press('ArrowLeft')
    await page.keyboard.press('ArrowLeft')
    await expect(panel.getByText('Not shown', { exact: true })).toBeVisible()
    await page.keyboard.press('ArrowLeft')
    await expect(panel.getByText('Missing', { exact: true })).toBeVisible()
    await expectNoPageOverflow(page)
    await panel.getByRole('button', { name: 'Make a picture of Position for “gutter guards”' }).click()
    await expect(page.getByRole('img', { name: /Position for “gutter guards”.*1 day hasn’t come in, so whether it was seen then isn’t known/ })).toHaveAttribute('data-ready', 'true')
    await page.keyboard.press('Escape')
    await panel.getByRole('button', { name: 'Stop following' }).click()
    await expect(panel).toBeHidden()
    expect(api.followedSent).toEqual([{ searches: ['gutter guards'], page: 'p1', followed: false }])
  })
}

test('searches are followed from a list, or from any search', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(RANKS)
  await page.getByRole('button', { name: 'Follow searches' }).click()
  await page.getByLabel('Searches, one on each line').fill('gutter guards\n\n gutter mesh ')
  await page.getByLabel('Only for this page (optional)').fill('https://www.example.com/guide')
  await page.getByRole('button', { name: 'Follow', exact: true }).click()
  await expect(page.getByLabel('Searches, one on each line')).toBeHidden()
  expect(api.followedSent).toEqual([{ searches: ['gutter guards', 'gutter mesh'], address: 'https://www.example.com/guide', followed: true }])
  await page.goto(ONE)
  await page.getByRole('button', { name: row(1).name, exact: true }).click()
  await page.getByRole('button', { name: 'Follow', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Following' })).toHaveAttribute('aria-pressed', 'true')
  expect(api.followedSent.at(-1)).toEqual({ searches: [row(1).name], followed: true })
})

test('a slow stop leaves the next search open', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const other = { ...ranked(null, 3), id: 'site gutter mesh', name: 'gutter mesh' }
  api.report!.rows = [ranked(null, 2), other]
  let go = () => {}
  const held = new Promise<void>((done) => { go = done })
  await page.route('**/api/sites/s1/followed', async (route) => { await held; await route.fulfill({ status: 204 }) })
  await page.goto(RANKS)
  await page.getByRole('button', { name: 'gutter guards', exact: true }).click()
  await page.getByRole('button', { name: 'Stop following' }).click()
  await page.getByRole('button', { name: 'gutter mesh', exact: true }).click()
  const next = page.getByRole('complementary', { name: 'Details for gutter mesh' })
  const stopped = page.waitForResponse('**/api/sites/s1/followed')
  go()
  await stopped
  await page.waitForLoadState('networkidle')
  await expect(next).toBeVisible()
})

test('when it can’t tell whether a search is followed, it says so and can try again', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  let broken = true
  await page.route('**/api/sites/s1/followed?*', (route) => (broken ? route.fulfill({ status: 500, json: { detail: 'It broke' } }) : route.fallback()))
  await page.goto('/sites/s1/reports/close-to-the-top')
  await page.getByRole('button', { name: row(1).name, exact: true }).click()
  const panel = page.getByRole('complementary', { name: `Details for ${row(1).name}` })
  await expect(panel.getByRole('button', { name: 'Try again' })).toBeVisible()
  broken = false
  await panel.getByRole('button', { name: 'Try again' }).click()
  await expect(panel.getByRole('button', { name: 'Follow' })).toBeVisible()
})

for (const [gone, said] of [[0, 'It wasn’t seen on any of these days.'], [1, 'It wasn’t seen on the 3 days that have come in. The other one may be different.'], [2, 'It wasn’t seen on the 2 days that have come in. The other 2 may be different.'], [4, 'There are no figures for these days.']] as const) {
  test(`a followed search with ${gone} of 4 days missing never says more than is known`, async ({ page, api }) => {
    api.report!.rows = [ranked(null, null)]
    const none = { clicks: 0, impressions: 0, ctr: null, position: null }
    api.followedDays = [0, 1, 2, 3].map((n) => ({ start: `2026-05-0${n + 1}`, end: `2026-05-0${n + 1}`, now: n < gone ? null : none, before: null, before_start: null, before_end: null, part: false }))
    await page.goto(RANKS)
    await page.getByRole('button', { name: 'gutter guards', exact: true }).click()
    await expect(page.getByText(said)).toBeVisible()
  })
}

for (const width of [390, 1440]) {
  test(`filters choose rows of the table, and say what they leave at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    api.report!.report = { ...api.report!.report, filters: ['query', 'query_is', 'query_words', 'clicks', 'position'] }
    await page.goto(ONE)
    await page.getByRole('button', { name: 'Filters', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Losing clicks' })).toHaveCount(0)
    await page.getByRole('button', { name: 'Top 3' }).click()
    await page.keyboard.press('Escape')
    await expect.poll(() => JSON.parse(api.reportsAsked.at(-1)!.filters ?? '[]')).toEqual([{ on: 'position', operator: 'at_most', value: '3', to: '' }])
    await expect(page.getByText('Filters choose rows of the table. The figure above is for every row.')).toBeVisible()
    await expectNoPageOverflow(page)
    api.report!.rows = []
    await page.getByLabel('Find a search').fill('zz')
    await page.getByRole('button', { name: 'Clear', exact: true }).click()
    await expect.poll(() => api.reportsAsked.at(-1)).toEqual({})
    await expect(page.getByRole('list', { name: 'Filters in use' })).toHaveCount(0)
  })
}
