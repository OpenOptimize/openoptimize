import type { Page } from '@playwright/test'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { alert, CHECKS, day, fill } from './alerts-data.ts'

// Alerts for one site and for all of them (decision 0212). Every figure is made up.

test.beforeEach(({ api }) => fill(api))
const open = (page: Page, tail = '') => page.goto(`/sites/s1/alerts${tail}`)
const row = (page: Page, name: string) => page.getByRole('button', { name: new RegExp(`^${name}`) })
const panel = (page: Page) => page.getByRole('complementary', { name: /^Details for/ })

for (const width of [390, 768, 1100, 1440]) {
  test(`the list and an alert fit at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await open(page)
    await expect(row(page, 'Clicks fell 34%')).toContainText('Needs a look')
    await expect(row(page, 'Clicks fell 34%')).toContainText('812, was 1,230')
    await expectNoPageOverflow(page)
    await row(page, 'Clicks fell 34%').click()
    await expect(panel(page).getByRole('img', { name: /^Clicks each day/ })).toBeVisible()
    await expect(panel(page).getByRole('button', { name: /^Optimize/ }).first()).toBeVisible()
    await expectNoPageOverflow(page)
    await page.goto('/sites/s1/alerts?tab=settings')
    await expect(page.getByRole('switch', { name: 'Clicks fell' })).toBeChecked()
    await expectNoPageOverflow(page)
  })
}

test('an alert shows the pages behind it, and each leads somewhere', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  await row(page, '3 pages losing clicks').click()
  const pages = panel(page).getByRole('listitem')
  await expect(pages).toHaveCount(10)
  await expect(pages.first().getByRole('link')).toHaveAttribute('href', /\/sites\/s1\/pages\?.*open=page-1/)
  await panel(page).getByRole('button', { name: 'Show all 14' }).click()
  await expect(pages).toHaveCount(14)
  await pages.first().getByRole('button', { name: /^Optimize/ }).click()
  await expect(page.getByRole('dialog')).toContainText('$0.03')
})

test('a lost search leads to Search Console, and one no longer shown has no position', async ({ page }) => {
  await open(page)
  await expect(row(page, '3 pages losing clicks')).toContainText('/guides/gutter-guide-3/ and 11 more')
  await expect(row(page, '3 pages losing clicks')).toContainText('Since 21 Nov 2026')
  // This check can't say when it began.
  await expect(row(page, '2 searches left the top 10')).toContainText('Found 27 Nov 2026')
  await row(page, '2 searches left the top 10').click()
  const searches = panel(page).getByRole('listitem')
  await expect(searches.first().getByRole('link')).toHaveAttribute('href', /search-console\?q=gutter\+guard\+cost/)
  await expect(searches.nth(1)).toContainText('Position –, was 6.1')
})

test('the chart is read with the arrow keys, and an unknown day is not 0', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  await row(page, 'Clicks fell 34%').click()
  const chart = panel(page).getByRole('img', { name: /It began on 21 Nov 2026/ })
  await chart.focus()
  await page.keyboard.press('ArrowLeft')
  await expect(panel(page).locator('[aria-live]')).toHaveText(/^30 Nov 2026: /)
  for (let n = 0; n < 49; n++) await page.keyboard.press('ArrowLeft')
  await expect(panel(page).locator('[aria-live]')).toHaveText(/no figures$/)
})

test('Escape closes an alert and goes back to its row', async ({ page }) => {
  await open(page)
  await row(page, 'Clicks fell 34%').click()
  await expect(panel(page)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(panel(page)).toHaveCount(0)
  await expect(row(page, 'Clicks fell 34%')).toBeFocused()
})

test('Resolve, Dismiss and Snooze take an alert off the list and the count', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  const menu = page.getByRole('link', { name: /^Alerts/ })
  await expect(menu).toHaveAccessibleName('Alerts, 3 open')
  await row(page, 'Clicks fell 34%').click()
  await panel(page).getByRole('button', { name: 'Resolve' }).click()
  await expect(menu).toHaveAccessibleName('Alerts, 2 open')
  await expect(panel(page).getByRole('button', { name: 'Open again' })).toBeVisible()
  await expect(row(page, 'Clicks fell 34%')).toHaveCount(0)
  await page.keyboard.press('Escape')
  await page.getByRole('checkbox', { name: 'Select 3 pages losing clicks' }).check()
  await page.getByRole('checkbox', { name: 'Select 2 searches left the top 10' }).check()
  await expect(page.getByText('2 selected')).toBeVisible()
  await page.getByRole('button', { name: 'Snooze' }).click()
  await page.getByRole('button', { name: '2 weeks' }).click()
  await expect(menu).toHaveAccessibleName('Alerts')
  expect(api.alertsMarked.map((m) => [m.alerts.length, m.status, !!m.until])).toEqual([[1, 'resolved', false], [2, 'snoozed', true]])
  await page.getByLabel('Status').selectOption('snoozed')
  await expect(row(page, '3 pages losing clicks')).toContainText(/Until \d/)
})

test('the list is narrowed on the server, and says when nothing matches', async ({ page, api }) => {
  await open(page)
  await page.getByLabel('Level').selectOption('good')
  await expect(row(page, '1 page rising fast')).toBeVisible()
  await expect(row(page, 'Clicks fell 34%')).toHaveCount(0)
  expect(api.alertsAsked.at(-1)).toMatchObject({ severity: 'good', site: 's1', status: 'open' })
  await page.getByLabel('Status').selectOption('snoozed')
  await expect(page.getByRole('heading', { name: 'No alerts match' })).toBeVisible()
  await page.getByRole('button', { name: 'Clear' }).click()
  await expect(page.getByRole('heading', { name: 'Nothing is snoozed' })).toBeVisible()
})

test('nothing open says up to when it was checked, and what can’t answer', async ({ page, api }) => {
  api.alerts = []
  await open(page)
  await expect(page.getByRole('heading', { name: 'Nothing needs a look' })).toBeVisible()
  await expect(page.getByText('Checked with the figures up to 30 Nov 2026.')).toBeVisible()
  await expect(page.getByText('1 check can’t answer yet. It needs two months of figures without gaps.')).toBeVisible()
  api.alertChecks = []
  await page.reload()
  await expect(page.getByRole('heading', { name: 'No alerts yet' })).toBeVisible()
})

test('a check is turned off, and its limits changed and put back', async ({ page, api }) => {
  await open(page, '?tab=settings')
  const fell = page.getByRole('switch', { name: 'Clicks fell' })
  await fell.click()
  await expect(fell).not.toBeChecked()
  await page.getByLabel('Fewest clicks lost in 28 days').fill('45')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: 'Save' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Use the usual limits' }).click()
  await expect(page.getByLabel('Fewest clicks lost in 28 days')).toHaveValue('30')
  expect(api.alertChecksSent).toEqual([
    { name: 'search.clicks-fell', on: false, limits: { percent: 25, least: 20 } },
    { name: 'search.pages-losing', on: true, limits: { percent: 50, least: 45 } },
    { name: 'search.pages-losing', on: true, limits: { percent: 40, least: 30 } },
  ])
})

test('all sites are one list, named and narrowed by site', async ({ page, api }) => {
  fill(api, 's2')
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  await page.getByRole('link', { name: 'All sites' }).click()
  await expect(page.getByRole('heading', { name: 'Alerts for all sites' })).toBeVisible()
  await expect(row(page, '7 pages losing clicks')).toContainText('Site s2')
  await page.getByLabel('Site', { exact: true }).selectOption('s2')
  await expect(row(page, 'Clicks fell 34%')).toHaveCount(0)
  await row(page, '7 pages losing clicks').click()
  await expect(panel(page)).toContainText('Site s2')
})

test('one site has no list of all sites', async ({ page }) => {
  await page.goto('/alerts')
  await expect(page).toHaveURL(/\/sites\/s1\/alerts$/)
})

test('a member has no Alerts', async ({ page, api }) => {
  api.role = 'member'
  await open(page)
  await expect(page.getByRole('heading', { name: 'Only owners and admins can see Alerts' })).toBeVisible()
  await expect(page.getByRole('link', { name: /^Alerts/ })).toHaveCount(0)
})

test('a search is named whole, and what stopped is explained in the list', async ({ page, api }) => {
  api.alerts[3] = { ...api.alerts[3]!, title: 'Figures stopped coming in', severity: 'look', kind: 'other', names: ['https://www.example.com/'], what: 'Sign in to Google again.' }
  await open(page)
  await expect(row(page, '2 searches left')).toContainText('gutter: guard cost')
  await expect(row(page, 'Figures stopped')).toContainText('Sign in to Google again.')
})

test('another page of the list starts with nothing selected', async ({ page, api }) => {
  api.alertsPage = 2
  await open(page)
  await page.getByRole('checkbox', { name: 'Select Clicks fell 34%' }).check()
  await expect(page.getByText('1 selected')).toBeVisible()
  await page.getByRole('button', { name: /next/i }).click()
  await expect(row(page, '1 page rising fast')).toBeVisible()
  await expect(page.getByText('1 selected')).toHaveCount(0)
})

test('the keyboard still has somewhere to be after an alert is dealt with', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  await row(page, 'Clicks fell 34%').click()
  await panel(page).getByRole('button', { name: 'Dismiss' }).click()
  await expect(panel(page).getByRole('button', { name: 'Close' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('region', { name: 'Alerts' })).toBeFocused()
})

test('on a phone, a refusal is shown where the button is', async ({ page, api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  api.alertsRefused = 'The server is busy.'
  await open(page)
  await row(page, 'Clicks fell 34%').click()
  await panel(page).getByRole('button', { name: 'Resolve' }).click()
  await expect(panel(page).getByText('The server is busy.')).toBeVisible()
  // It says nothing of the next one.
  await panel(page).getByRole('button', { name: 'Close' }).click()
  await row(page, '3 pages losing clicks').click()
  await expect(panel(page).getByRole('button', { name: 'Resolve' })).toBeVisible()
  await expect(page.getByText('The server is busy.')).toHaveCount(0)
})

test('turning a check off keeps what was typed and not saved', async ({ page }) => {
  await open(page, '?tab=settings')
  await page.getByLabel('Fewest clicks lost in a week').fill('33')
  const fell = page.getByRole('switch', { name: 'Clicks fell' })
  await fell.click()
  await expect(fell).not.toBeChecked()
  await fell.click()
  await expect(page.getByLabel('Fewest clicks lost in a week')).toHaveValue('33')
})

test('a link to an alert still opens it when there is one site, and a bad filter is left out', async ({ page }) => {
  await page.goto(`/alerts?open=a0000000-0000-4000-8000-000000000001&severity=nonsense&site=gone`)
  await expect(page).toHaveURL(/\/sites\/s1\/alerts\?/)
  await expect(panel(page)).toContainText('Clicks fell 34%')
  await expect(row(page, 'Clicks fell 34%')).toBeVisible()
})

test('a filter that did not load can be tried again', async ({ page }) => {
  await open(page)
  await expect(row(page, 'Clicks fell 34%')).toBeVisible()
  await page.route(/\/api\/alerts\?.*dismissed/, (route) => route.abort(), { times: 1 })
  await page.getByLabel('Status').selectOption('dismissed')
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(row(page, '1 page losing clicks')).toBeVisible()
})

test('the chart of an alert shows what else changed, and takes a note', async ({ page, api }) => {
  api.marks = [{ kind: 'send', id: 'm1', start: day(9), end: day(9), title: 'Updated', whole_site: true, pages: [], at: null, by: 'Sam', brief: null, revision: null, score: null }]
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  await row(page, 'Clicks fell 34%').click()
  const chart = panel(page).getByRole('img', { name: /^Clicks each day/ })
  await expect(panel(page).locator('[data-mark="send"]')).toHaveCount(1)
  expect(api.marksAsked.at(-1)).toEqual({ start: day(90), end: day(0) })
  await chart.focus()
  for (let n = 0; n < 10; n++) await page.keyboard.press('ArrowLeft')
  await expect(panel(page).locator('[aria-live]')).toContainText('Sent')
  await page.keyboard.press('Enter')
  const note = page.getByRole('dialog')
  await expect(note).toBeVisible()
  // Leaving the note leaves the alert open.
  await page.keyboard.press('Escape')
  await expect(note).toBeHidden()
  await expect(chart).toBeVisible()
})

test('an alert for a site added since still has its chart', async ({ page, api }) => {
  api.alerts = [alert(7, { site: 'added-since', title: 'Clicks fell 50%' })]
  await open(page, `?open=${api.alerts[0]!.id}`)
  await expect(panel(page).getByRole('img', { name: /^Clicks each day/ })).toBeVisible()
  await expect(panel(page).getByRole('button', { name: 'Marks' })).toBeHidden()
})

test('a check from another area is shown by what it says of itself', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const other = alert(8, { check: 'made-up.errors', severity: 'look', title: 'Errors rose', what: 'More errors than the week before.', kind: 'other', names: ['Some reader'], items_total: 1, figure: { name: 'Errors', now: 90, before: 20, unit: '', better: 'less' } })
  api.alerts = [other]
  api.alertSays = {
    check_title: 'Errors rose', items_total: 1, items: [{ kind: 'other', name: 'Some reader', page: null, figures: [] }],
    figures: [other.figure!, { name: 'Answered', now: 53, before: 40, unit: '%', better: 'more' }, { name: 'Asked', now: 300, before: 200, unit: '', better: '' }],
    series: { name: 'Share', unit: '%', points: [{ day: day(1), value: 20 }, { day: day(0), value: 90 }] },
  }
  api.alertChecks = [...CHECKS, { ...CHECKS[0]!, name: 'made-up.errors', title: 'Errors rose', source: 'Made-up source', limits: [{ name: 'share', title: 'Share (%)', value: 2.5, usual: 2.5, least: 0, most: 100, whole: false }] }]
  await open(page)
  await expect(page.getByText('More errors than the week before.')).toBeVisible()
  await row(page, 'Errors rose').click()
  const at = panel(page)
  await expect(at.getByRole('img', { name: /^Share each day/ })).toBeVisible()
  await expect(at.getByRole('heading', { name: 'Behind it' })).toBeVisible()
  await expect(at.getByText('Some reader')).toBeVisible()
  // More errors are bad, more answers are good, and nothing is made of a figure nobody spoke for.
  await expect(at.getByText('90', { exact: true })).toHaveClass(/text-over/)
  await expect(at.getByText('53%', { exact: true })).toHaveClass(/text-good/)
  await expect(at.getByText('300', { exact: true })).toHaveClass(/text-foreground/)
  await at.getByRole('link', { name: 'Change this check' }).click()
  await expect(page.getByRole('heading', { name: 'Made-up source' })).toBeVisible()
  await expect(page.getByLabel('Share (%)')).toHaveValue('2.5')
})
