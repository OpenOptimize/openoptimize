import { chooseDates } from './dates.ts'
import { CRAWLED, FILE, fill, HISTORY } from './crawlers-data.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { day, own } from './search-console-data.ts'

// The Crawlers screen (decision 0187). Every figure is made up.

test.beforeEach(({ api }) => fill(api))

for (const width of [390, 768, 1100, 1440]) {
  test(`every list fits at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/crawlers')
    await expect(page.getByRole('region', { name: 'Requests by kind' }).getByRole('img')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Googlebot', exact: true })).toBeVisible()
    await expectNoPageOverflow(page)
    for (const [list, shown] of [['Pages', 'How to look after your gutters, part 1'], ['Status codes', '404 Not found'], ['Not visited', 'How to look after your gutters, part 8'], ['Read by AI', 'How to look after your gutters, part 9'], ['Not found', '/gutter-care-part-1/']]) {
      await page.getByRole('group', { name: 'List' }).getByRole('button', { name: list }).click()
      await expect(page.getByRole('button', { name: shown, exact: true })).toBeVisible()
      await expectNoPageOverflow(page)
    }
  })
}

test('each tile turns its line on or off, and one always stays', async ({ page }) => {
  await page.goto('/sites/s1/crawlers')
  const chart = page.getByRole('region', { name: 'Requests by kind' })
  await expect(chart.locator('[data-line]')).toHaveCount(3)
  await chart.getByRole('button', { name: 'SEO tools' }).click()
  await expect(chart.locator('[data-line]')).toHaveCount(4)
  for (const name of ['Search', 'AI answers', 'AI training', 'SEO tools']) await chart.getByRole('button', { name }).click()
  await expect(chart.locator('[data-line="seo"]')).toHaveCount(1)
})

test('a day with nothing in the log is a gap and is said to be one', async ({ page }) => {
  await page.goto('/sites/s1/crawlers')
  const chart = page.getByRole('region', { name: 'Requests by kind' })
  await expect(chart.locator('[data-line="search"] polyline')).toHaveCount(2)
  await chart.getByRole('img').focus()
  await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('3 Nov 2026: Search 20. AI answers 8. AI training 5')
  for (let n = 0; n < 9; n++) await page.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toHaveText('12 Nov 2026: nothing came in')
})

test('a share is never rounded up to all of them, and what can’t be checked is not a fake', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers')
  await expect(page.getByRole('row', { name: /^Googlebot/ })).toContainText('99% verified1 not from it')
  await expect(page.getByRole('row', { name: /^GPTBot/ })).toContainText('100% verified')
  await expect(page.getByRole('row', { name: /^Facebook previews/ })).toContainText('Can’t be checked')
})

test('a crawler, its errors and a status code each lead to the pages behind them', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers')
  await page.getByRole('button', { name: 'Googlebot', exact: true }).click()
  await expect.poll(() => api.crawledAsked.pages.at(-1)).toEqual({ crawler: 'googlebot' })
  await page.goto('/sites/s1/crawlers')
  await page.getByRole('row', { name: /^Googlebot/ }).getByRole('button', { name: '12' }).click()
  await expect.poll(() => api.crawledAsked.pages.at(-1)).toEqual({ crawler: 'googlebot', status: 'errors' })
  await page.goto('/sites/s1/crawlers?list=statuses')
  await page.getByRole('button', { name: '404 Not found' }).click()
  await expect.poll(() => api.crawledAsked.pages.at(-1)).toEqual({ status: '404' })
  await expect(page.getByLabel('Status code')).toHaveValue('404')
})

test('filters and dates are asked of everything, and the export', async ({ page, api }) => {
  await page.goto('/sites/s1/crawlers?list=pages')
  await chooseDates(page, { range: 'Last 16 months', compare: 'none' })
  await page.getByLabel('Kind', { exact: true }).selectOption('AI training')
  await page.getByLabel('Check').selectOption('Fakes only')
  await page.getByLabel('Files').selectOption('Pages and files')
  await page.getByLabel('Search URLs').fill('guides')
  const all = { range: '487', compare: 'none', kind: 'ai-training', check: 'failed', files: 'true' }
  await expect.poll(() => api.crawledAsked.top.at(-1)).toEqual(all)
  await expect.poll(() => api.crawledAsked.pages.at(-1)).toEqual({ ...all, q: 'guides' })
  const file = new URL((await page.getByRole('link', { name: 'Export' }).getAttribute('href'))!, 'http://x')
  expect(Object.fromEntries(file.searchParams)).toEqual({ by: 'pages', ...all, q: 'guides' })
})

test('a page’s panel has its crawlers beside its clicks, and asks for them once', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers?list=pages')
  const name = page.getByRole('button', { name: 'How to look after your gutters, part 1' })
  await name.click()
  const panel = page.getByRole('complementary', { name: /^Details for/ })
  await expect(panel.getByRole('region', { name: 'Crawlers' })).toContainText('42 requests')
  await expect(panel.getByText('Left out: 3 requests that failed the check on who sent them.')).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Optimize' })).toBeVisible()
  await panel.getByRole('button', { name: 'Show 2 more' }).click()
  expect(api.crawledAsked.one.filter((a) => a.only_history)).toEqual([])
  await page.keyboard.press('Escape')
  await expect(panel).toHaveCount(0)
  await expect(name).toBeFocused()
})

test('an address that is no page of the site says so', async ({ page, api }) => {
  api.oneCrawled = { address: 'https://www.example.com/old-guide/', row: null, search: null, cost: 0, cost_paid: 0, history: HISTORY }
  await page.goto('/sites/s1/crawlers?list=pages')
  await page.getByRole('button', { name: '/old-guide/' }).click()
  const panel = page.getByRole('complementary', { name: 'Details for /old-guide/' })
  await expect(panel.getByText('This isn’t one of the site’s pages.')).toBeVisible()
  await expect(panel.getByRole('region', { name: 'Crawlers' })).toBeVisible()
  await expect.poll(() => api.crawledAsked.one.at(-1)).toEqual({ at: 'a2' })
})

test('the same history is in the panel on the Search Console screen', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/search-console?by=pages')
  await page.getByRole('button', { name: 'How to look after your gutters, part 1', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Crawlers' })).toContainText('Googlebot')
  expect(api.crawledAsked.one.at(-1)).toMatchObject({ page: 'page-1', only_history: 'true' })
})

test('nearly every check failing is put down to the log', async ({ page, api }) => {
  api.crawled = { ...CRAWLED, suspect: true }
  await page.goto('/sites/s1/crawlers')
  await page.getByRole('button', { name: 'Show every request' }).click()
  await expect(page.getByLabel('Check')).toHaveValue('all')
  await expect.poll(() => api.crawledAsked.top.at(-1)).toEqual({ check: 'all' })
})

test('a log file is added, and what was left out of it is said', async ({ page, api }) => {
  api.crawled = { ...CRAWLED, state: 'none', dates: null, chart: null, crawlers: [], statuses: [] }
  api.nextLogFile = FILE
  await page.goto('/sites/s1/crawlers')
  await expect(page.getByText('most crawlers never run a script on the page')).toBeVisible()
  await page.getByRole('button', { name: 'Add data' }).click()
  await page.getByLabel('Log file', { exact: true }).setInputFiles({ name: 'access.log.gz', mimeType: 'application/gzip', buffer: Buffer.from('made up') })
  const file = page.getByRole('list', { name: 'Log files' }).getByRole('listitem')
  await expect(file).toContainText('420 crawler requests in 5,000 lines. 20 counted before. Left out: 4,500 from people, 80 for addresses outside this site.')
  expect(api.logFilesSent).toEqual([{ name: 'access.log.gz', body: 'made up' }])
  api.crawled = CRAWLED
  await page.getByRole('button', { name: 'Close' }).click()
  await expect(page.getByRole('button', { name: 'Googlebot', exact: true })).toBeVisible()
})

test('an address is made, its secret replaced after asking, and taken away', async ({ page, api }) => {
  await page.goto('/sites/s1/crawlers')
  await page.getByRole('button', { name: 'Add data' }).click()
  await page.getByRole('button', { name: 'Create an address' }).click()
  await page.getByRole('button', { name: 'Anything else' }).click()
  await expect(page.getByRole('textbox', { name: 'Address' })).toHaveValue(/^http.*\/api\/crawler-logs\/log1$/)
  await expect(page.getByRole('textbox', { name: 'Secret' })).toHaveValue('made-up-secret-1')
  await expect(page.getByText('Waiting for the first data.')).toBeVisible()
  await page.getByRole('button', { name: 'New secret' }).click()
  expect(api.crawlerLog.secret).toBe('made-up-secret-1')
  await page.getByRole('button', { name: 'Make a new secret' }).click()
  await expect(page.getByRole('textbox', { name: 'Secret' })).toHaveValue('made-up-secret-2')
  await page.getByRole('button', { name: 'Stop taking data' }).click()
  await page.getByRole('button', { name: 'Stop taking data' }).click()
  await expect(page.getByRole('button', { name: 'Create an address' })).toBeVisible()
})

test('each way to send has its own file and steps, and the first data is said when it comes', async ({ page, api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  Object.assign(api.crawlerLog, { on: true, path: '/api/crawler-logs/log1', address: 'https://seo.example.com/api/crawler-logs/log1', secret: 'made-up-secret-1' })
  await page.goto('/sites/s1/crawlers')
  await page.getByRole('button', { name: 'Add data' }).click()
  for (const [way, link, what] of [['Cloudflare', 'Download the Worker', 'worker'], ['WordPress', 'Download the plugin', 'wordpress'], ['Nginx or Apache', 'Download the script', 'script']]) {
    await page.getByRole('button', { name: way, exact: true }).click()
    if (what === 'worker') await page.getByText('Or add it by hand').click()
    await expect(page.getByRole('link', { name: link })).toHaveAttribute('href', `/api/sites/s1/crawler-log/senders/${what}`)
    await expect(page.getByRole('dialog').getByRole('listitem').first()).toBeVisible()
    // A dialog scrolls inside itself, so the page's own width wouldn't show it.
    expect(await page.getByRole('dialog').evaluate((d) => d.scrollWidth - d.clientWidth)).toBe(0)
  }
  await expect(page.getByText('can’t be reached from outside your network')).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: 'Waiting' })).toBeVisible()
  Object.assign(api.crawlerLog, { public: false, received_at: '2026-12-01T03:00:00Z', received: { lines: 12, kept: 12, people: 0, inner: 0, outside: 0, dates: 0, unreadable: 0 } })
  await expect(page.getByRole('status').filter({ hasText: 'Last arrived 1 Dec 2026, 03:00 UTC, with 12 crawler requests in 12 lines.' })).toBeVisible({ timeout: 10_000 })
  await expect(page.getByText('can’t be reached from outside your network')).toBeVisible()
})

test('a change of filter, list or dates starts from the first page, and opening a row stays', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers?list=pages&page=2')
  await expect.poll(() => api.crawledAsked.pages.at(-1)).toEqual({ page: '2' })
  await page.getByRole('button', { name: own(1).title, exact: true }).click()
  await expect(page).toHaveURL(/page=2.*open=|open=.*page=2/)
  await page.getByRole('combobox', { name: 'Kind' }).selectOption('ai')
  await expect.poll(() => api.crawledAsked.pages.at(-1)).toEqual({ kind: 'ai' })
  await expect(page).not.toHaveURL(/page=2/)
})

test('only the kinds asked for are drawn', async ({ page }) => {
  await page.goto('/sites/s1/crawlers?kind=seo')
  const chart = page.getByRole('region', { name: 'Requests by kind' })
  await expect(chart.locator('[data-line]')).toHaveCount(1)
  await expect(chart.locator('[data-line="seo"]')).toHaveCount(1)
  await expect(chart.getByRole('button')).toHaveCount(1)
  await page.goto('/sites/s1/crawlers?kind=ai')
  await expect(chart.locator('[data-line]')).toHaveCount(2)
  await page.goto('/sites/s1/crawlers?crawler=googlebot')
  await expect(chart.locator('[data-line="search"]')).toHaveCount(1)
  await expect(chart.getByRole('button')).toHaveCount(1)
})

test('a crawler or an answer leads only to pages that are there', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const [google, gpt] = api.crawled!.crawlers
  Object.assign(google!, { now: 0, errors: 0, pages: 0, last: null, checks: { verified: 0, failed: 0, none: 0 } })
  Object.assign(gpt!, { now: 0, errors: 0, pages: 0, last: null, checks: { verified: 0, failed: 5, none: 0 } })
  api.crawled!.statuses[1]!.pages = 0
  await page.goto('/sites/s1/crawlers?list=statuses')
  await expect(page.getByRole('cell', { name: '404 Not found' })).toBeVisible()
  await expect(page.getByRole('button', { name: '404 Not found' })).toHaveCount(0)
  await page.goto('/sites/s1/crawlers')
  const row = page.getByRole('row', { name: /^Googlebot/ })
  await expect(row).not.toContainText('Can’t be checked')
  await expect(row.getByRole('button')).toHaveCount(0)
  await page.getByRole('button', { name: '5 not from it' }).click()
  await expect.poll(() => api.crawledAsked.pages.at(-1)).toEqual({ crawler: 'gptbot', check: 'failed' })
})

test('dates with no log are not shown as zeros, and a log that stopped says when', async ({ page, api }) => {
  const dates = api.crawled!.dates!
  dates.empty = ['2026-11-12', day(28), day(29), day(30)]
  dates.newest = day(27)
  await page.goto('/sites/s1/crawlers')
  await expect(page.getByText('The last to come in was for 27 Nov 2026.')).toBeVisible()
  await expect(page.getByText(/^Nothing came in on 4 days of these dates\./)).toBeVisible()
  api.crawled!.chart = { now: null, before: null, points: api.crawled!.chart!.points.map((p) => ({ ...p, now: null })) }
  api.crawled!.crawlers = []
  await page.goto('/sites/s1/crawlers?list=missed')
  await expect(page.getByText('Nothing came in on these dates', { exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Requests by kind' }).getByText('–')).toHaveCount(6)
})

test('the figures keep up while a file is being counted', async ({ page, api }) => {
  api.crawled!.counting = true
  await page.clock.install()
  await page.goto('/sites/s1/crawlers')
  await expect(page.getByText('Still counting a log file.')).toBeVisible()
  api.crawled!.counting = false
  api.crawled!.crawlers[0]!.now = 4321
  await page.clock.runFor(11_000)
  await expect(page.getByRole('cell', { name: /^4,321/ })).toBeVisible()
  await expect(page.getByText('Still counting a log file.')).toHaveCount(0)
})

test('how far each page got with AI is a list of its own, about AI crawlers alone', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers?crawler=googlebot')
  await page.getByRole('button', { name: 'Read by AI' }).click()
  await expect.poll(() => api.crawledAsked.ai.at(-1)).toEqual({ kind: 'ai' })
  await expect(page.getByRole('region', { name: 'Requests by kind' }).locator('[data-line]')).toHaveCount(2)
  await expect(page.getByText('AI crawlers were given 80 of 120 pages on these dates.')).toBeVisible()
  await expect(page.getByRole('row', { name: /part 1 / })).toContainText('12asked 14 times')
  await expect(page.getByRole('row', { name: /part 2 / })).toContainText('Asked for, not givenasked 4 times')
  await expect(page.getByRole('row', { name: /part 9 / })).toContainText('Not asked for')
  await page.getByRole('combobox', { name: 'Step' }).selectOption({ label: 'Not asked for, 37' })
  await expect.poll(() => api.crawledAsked.ai.at(-1)).toEqual({ kind: 'ai', step: 'never' })
  await expect(page.getByRole('link', { name: 'Export' })).toHaveAttribute('href', '/api/sites/s1/crawlers/ai.csv?kind=ai&step=never')
  await expect(page.getByRole('combobox', { name: 'Kind' }).getByRole('option')).toHaveText(['AI, both kinds', 'AI answers', 'AI training'])
})

test('visits from AI tools are beside each page, and say so when they aren’t known', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers?list=ai')
  await expect(page.getByText('Links in AI tools brought 34 visits to 6 pages, by Google Analytics.')).toContainText('2 days of its figures are missing.')
  await expect(page.getByRole('link', { name: 'Links in AI tools' })).toHaveAttribute('href', '/sites/s1/analytics?cut=ai')
  await expect(page.getByRole('row', { name: /part 1 / }).getByRole('cell').nth(2)).toHaveText('21')
  await expect(page.getByRole('row', { name: /part 2 / }).getByRole('cell').nth(2)).toHaveText('–')
  await page.getByRole('button', { name: 'Visits from AI' }).click()
  await expect.poll(() => api.crawledAsked.ai.at(-1)).toEqual({ kind: 'ai', sort: 'visits' })
  await page.getByRole('combobox', { name: 'Visits' }).selectOption({ label: 'None found, not certain' })
  await expect.poll(() => api.crawledAsked.ai.at(-1)).toEqual({ kind: 'ai', sort: 'visits', visited: 'unsure' })
  const lacks = { missing: 0, unfinished: 0, sampled: 0, held_back: 0, rolled_up: 0 }
  api.aiReads.visits = { state: 'absent', complete: false, ...lacks, sessions: 0, pages: 0 }
  for (const row of api.aiReads.rows) row.visits = null
  await page.goto('/sites/s1/crawlers?list=ai')
  await expect(page.getByText('no figures for visits from AI tools on these dates')).toBeVisible()
  await expect(page.getByRole('row', { name: /part 1 / }).getByRole('cell').nth(2)).toHaveText('–')
  api.aiReads.visits.state = 'none'
  await page.goto('/sites/s1/crawlers?list=ai')
  await expect(page.getByRole('link', { name: 'Connect Google Analytics' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'Visits from AI' })).toHaveCount(0)
})

test('visits are still shown on dates with no log', async ({ page, api }) => {
  api.crawled!.chart = { now: null, before: null, points: api.crawled!.chart!.points.map((p) => ({ ...p, now: null })) }
  api.aiReads.steps = null
  for (const row of api.aiReads.rows) Object.assign(row, { step: 'unknown', reads: null, asks: null, crawlers: [], of: 0, last: null, status: null })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers?list=ai')
  await expect(page.getByText('No log came in on these dates, so what AI crawlers read isn’t known.')).toBeVisible()
  const cells = page.getByRole('row', { name: /part 1 / }).getByRole('cell')
  await expect(cells.nth(1)).toHaveText('–')
  await expect(cells.nth(2)).toHaveText('21')
  api.aiReads.rows = []
  api.aiReads.total = 0
  Object.assign(api.aiReads.visits, { state: 'absent' })
  await page.reload()
  await expect(page.getByText('Nothing came in on these dates')).toBeVisible()
})

test('an address that was never there is shown with the closest page, which opens', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers?list=unknown')
  await expect(page.getByRole('row', { name: /nothing-like-it/ })).toContainText('None is close')
  await page.getByRole('row', { name: /gutter-care/ }).getByRole('button', { name: own(1).title }).click()
  await expect.poll(() => api.crawledAsked.one.at(-1)).toEqual({ page: 'page-1' })
  await page.getByRole('button', { name: 'Close' }).click()
  await expect(page.getByRole('row', { name: /gutter-care/ }).getByRole('button', { name: own(1).title })).toBeFocused()
  await expect(page.getByRole('link', { name: 'Export' })).toHaveAttribute('href', '/api/sites/s1/crawlers/unknown.csv?')
})

test('on a phone a long closest page is cut and the list stays as wide as the screen', async ({ page }) => {
  await page.route('**/crawlers/unknown?*', async (route) => {
    const row = { at: 'example.com/x', address: 'https://example.com/x', now: 3, before: null, crawlers: [], of: 0, last: '2026-12-01T00:00:00Z', status: 404, closest: { page: 'page-1', address: 'https://example.com/y', title: 'A very long title of a page '.repeat(10) } }
    await route.fulfill({ json: { rows: [row], total: 1, page: 1, page_size: 50 } })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/sites/s1/crawlers?list=unknown')
  const near = page.getByRole('button', { name: /A very long title/ })
  await expect(near).toBeVisible()
  expect(await near.evaluate((e) => { const box = e.closest('ul')!; return box.scrollWidth - box.clientWidth })).toBeLessThanOrEqual(0)
})

test('the AI list is about AI however it is linked to, and says whose requests it counts', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/crawlers?list=ai')
  await expect(page.getByText('AI crawlers were given', { exact: false })).toBeVisible()
  await expect.poll(() => api.crawledAsked.ai.at(-1)).toEqual({ kind: 'ai' })
  await expect(page.getByRole('combobox', { name: 'Crawler' }).getByRole('option', { name: 'Googlebot' })).toHaveCount(0)
  await page.getByRole('combobox', { name: 'Check' }).selectOption('failed')
  await expect(page.getByText('Requests that weren’t from the AI crawler they named were given', { exact: false })).toBeVisible()
  await page.getByRole('combobox', { name: 'Check' }).selectOption('')
  await page.getByRole('combobox', { name: 'Kind' }).selectOption('ai-answers')
  await expect(page.getByText('The crawlers chosen were given', { exact: false })).toBeVisible()
  await page.goto('/sites/s1/crawlers?list=ai&kind=ai-answers&check=all')
  await expect(page.getByText('The crawlers chosen, and others using their names, were given', { exact: false })).toBeVisible()
  // One that can't be checked isn't counted then, so it can't be said of AI crawlers as a whole.
  await page.goto('/sites/s1/crawlers?list=ai&kind=ai&check=verified')
  await expect(page.getByText('AI crawlers, in requests known to be theirs, were given', { exact: false })).toBeVisible()
})

test('on a phone the chosen list is in sight, whether it is picked or linked to', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/sites/s1/crawlers?list=ai&kind=ai')
  await expect(page.getByRole('button', { name: 'Read by AI' })).toBeInViewport({ ratio: 1 })
})

// Connecting Cloudflare with a token (decision 0240). No token here is real.
for (const width of [390, 1440]) {
  test(`Cloudflare is connected with a token, used once, at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/sites/s1/crawlers')
    await page.getByRole('button', { name: 'Add data' }).click()
    const dialog = page.getByRole('dialog')
    const fits = async () => expect(await dialog.evaluate((d) => d.scrollWidth - d.clientWidth)).toBe(0)
    await dialog.getByRole('button', { name: 'Connect Cloudflare' }).click()
    const token = dialog.getByLabel('Cloudflare API token')
    await expect(token).toBeFocused()
    await expect(token).toHaveAttribute('type', 'password')
    await expect(token).toHaveAttribute('autocomplete', 'off')
    await expect(dialog.getByRole('list', { name: 'Permissions' }).getByRole('listitem')).toHaveCount(4)
    const at = new URL((await dialog.getByRole('link', { name: 'Make a token in Cloudflare' }).getAttribute('href'))!)
    expect(at.origin + at.pathname).toBe('https://dash.cloudflare.com/profile/api-tokens')
    expect(JSON.parse(at.searchParams.get('permissionGroupKeys')!)).toEqual([
      { key: 'workers_scripts', type: 'edit' }, { key: 'workers_routes', type: 'edit' }, { key: 'zone', type: 'read' }, { key: 'dns', type: 'read' },
    ])
    await fits()

    api.cloudflareFails = 'The Worker their-worker already uses the route www.example.com/*, and only one Worker can run for a request.'
    await token.fill('made-up-token-1')
    await dialog.getByRole('button', { name: 'Connect', exact: true }).click()
    await expect(dialog.getByRole('alert')).toContainText('their-worker already uses the route')
    await expect(token).toHaveValue('')
    await fits()

    api.cloudflareFails = ''
    api.cloudflareNote = 'OpenOptimize couldn’t check that www.example.com goes through Cloudflare.'
    api.nextCloudflare = { ...api.nextCloudflare, fail_open: false }
    await token.fill('made-up-token-2')
    await token.press('Enter')
    await expect(dialog.getByText('Connected to Cloudflare')).toBeVisible()
    await expect(dialog.getByText('couldn’t check that')).toBeVisible()
    await expect(dialog.getByText('set the Worker’s route to fail open')).toBeVisible()
    await expect(dialog.getByText(api.nextCloudflare.worker)).toBeVisible()
    await expect(dialog.getByRole('alert')).toHaveCount(0)
    await fits()

    await dialog.getByRole('button', { name: 'Remove from Cloudflare' }).click()
    await expect(token).toBeFocused()
    await token.fill('made-up-token-3')
    await dialog.getByRole('button', { name: 'Remove', exact: true }).click()
    await expect(dialog.getByText('Connected to Cloudflare')).toHaveCount(0)
    expect(api.cloudflareTokens).toEqual(['made-up-token-1', 'made-up-token-2', 'made-up-token-3'])
    await fits()
    // The other way is still there.
    await dialog.getByText('Or add it by hand').click()
    await expect(dialog.getByRole('link', { name: 'Download the Worker' })).toBeVisible()
  })
}

test('a Worker deleted in Cloudflare by hand is let go of with no token', async ({ page, api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  Object.assign(api.crawlerLog, { on: true, address: 'https://seo.example.com/api/crawler-logs/log1', secret: 'made-up-secret-1', cloudflare: api.nextCloudflare })
  await page.goto('/sites/s1/crawlers')
  await page.getByRole('button', { name: 'Add data' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Remove from Cloudflare' }).click()
  await dialog.getByRole('button', { name: 'I’ve deleted it myself' }).click()
  await expect(dialog.getByText('it goes on running')).toBeVisible()
  expect(await dialog.evaluate((d) => d.scrollWidth - d.clientWidth)).toBe(0)
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog.getByText('Connected to Cloudflare')).toBeVisible()
  await dialog.getByRole('button', { name: 'I’ve deleted it myself' }).click()
  await dialog.getByRole('button', { name: 'Forget it' }).click()
  await expect(dialog.getByText('Connected to Cloudflare')).toHaveCount(0)
  expect(api.cloudflareTokens).toEqual([])
  expect(await dialog.evaluate((d) => d.scrollWidth - d.clientWidth)).toBe(0)
})

test('an install Cloudflare can’t reach is said before a token is asked for', async ({ page, api }) => {
  Object.assign(api.crawlerLog, { install: 'http://localhost:8000', install_public: false })
  await page.goto('/sites/s1/crawlers')
  await page.getByRole('button', { name: 'Add data' }).click()
  await page.getByRole('button', { name: 'Connect Cloudflare' }).click()
  await expect(page.getByText('OpenOptimize is at http://localhost:8000')).toBeVisible()
  await expect(page.getByLabel('Cloudflare API token')).toHaveCount(0)
})
