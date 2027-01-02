import { fill, fillMove } from './all-sites-data.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// A site that moved, and what hasn't come across (decision 0224).

test('a move is said from a site\'s own options, and leads to how it went', async ({ page, api }) => {
  fill(api)
  await page.goto('/sites')
  await page.getByRole('button', { name: 'Options for Old Mill Bakery' }).click()
  await page.getByRole('button', { name: 'This site moved' }).click()
  const dialog = page.getByRole('dialog', { name: 'Old Mill Bakery moved' })
  await expect(dialog.getByLabel('New site').getByRole('option', { name: 'Old Mill Bakery' })).toHaveCount(0)
  await dialog.getByLabel('New site').selectOption({ label: 'Harbor Gutters' })
  await dialog.getByLabel('Day it moved').fill('2026-10-05')
  fillMove(api)
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(page).toHaveURL('/moves/m1')
  await expect(page.getByRole('heading', { name: 'Old Mill Bakery to Harbor Gutters' })).toBeVisible()
  expect(api.movesSent).toEqual([['POST', { old: 's5', new: 's1', moved_on: '2026-10-05' }]])
})

for (const width of [390, 1440]) {
  test(`both sites, their total, and the pages left behind at ${width} px`, async ({ page, api }) => {
    fill(api)
    fillMove(api)
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites')
    await page.getByRole('link', { name: /^Moved to Harbor Gutters/ }).click()
    const clicks = page.getByRole('region', { name: 'Clicks', exact: true })
    await expect(clicks).toContainText('2,016')
    await expect(clicks).toContainText('1,256')
    await expect(clicks).toContainText('38% fewer')
    await expect(clicks).toContainText('a year before, clicks fell 6%')
    const chart = page.getByRole('img', { name: /^Clicks of both sites/ })
    await chart.focus()
    await page.keyboard.press('ArrowRight')
    await expect(page.getByText('Harbor Gutters Unknown')).toBeAttached()
    await expect(page.getByText('38 of 44 old pages are across, with 80% of the clicks before the move.')).toBeVisible()
    const rows = page.getByRole('table').getByRole('row')
    await expect(rows).toHaveCount(4)
    await expect(rows.nth(1)).toContainText('No new page found')
    await expect(rows.nth(2)).toContainText('Sent to the new home page')
    await expect(rows.nth(3)).toContainText('Not shown by Google yet')
    await page.getByRole('button', { name: 'All', exact: true }).click()
    await expect(rows).toHaveCount(6)
    await expect(rows.nth(5)).toContainText('and 2 more')
    await expect(rows.nth(3).getByRole('link', { name: '/catering' }).first()).toHaveAttribute('href', /\/sites\/s5\/search-console\?by=pages&open=/)
    await expectNoPageOverflow(page)
  })
}

test('the day is changed, and the move deleted', async ({ page, api }) => {
  fill(api)
  fillMove(api)
  await page.goto('/moves/m1')
  await page.getByRole('button', { name: 'Options for this move' }).click()
  await page.getByLabel('Day it moved').fill('2026-10-01')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Moved 1 Oct 2026')).toBeVisible()
  await page.getByRole('button', { name: 'Options for this move' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await page.getByRole('button', { name: 'Delete the move, keep both sites' }).click()
  await expect(page).toHaveURL('/sites')
  expect(api.movesSent).toEqual([['PUT', { moved_on: '2026-10-01' }], ['DELETE', null]])
})

test('a move that is gone leads back to all sites', async ({ page, api }) => {
  fill(api)
  await page.goto('/moves/old')
  await expect(page.getByRole('heading', { name: 'That move is gone' })).toBeVisible()
  await page.getByRole('link', { name: 'See all sites' }).click()
  await expect(page).toHaveURL('/sites')
})

test('what isn\'t known is not said to be nothing, or across', async ({ page, api }) => {
  fill(api)
  fillMove(api)
  const move = api.move!
  // The new site has no figures yet.
  api.move = { ...move, clicks_new: null, waiting: ['s1'], counts: { waiting: 1 }, clicks: { waiting: 48 }, total: 1, pages: [{ ...move.pages[2]!, state: 'waiting', now_new: null }] }
  await page.goto('/moves/m1')
  const clicks = page.getByRole('region', { name: 'Clicks', exact: true })
  await expect(clicks).toContainText('2,016')
  await expect(clicks).not.toContainText('fewer')
  await expect(page.getByText('1 old page has a new page, of 1.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'All', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'All', exact: true }).click()
  await expect(page.getByRole('table').getByRole('row').nth(1)).toContainText('New page found')
  // No figures of the old one from before it moved.
  api.move = { ...move, clicks_before: null, counts: {}, clicks: {}, total: 0, pages: [], also: ['s2'], split: ['s2'] }
  await page.goto('/moves/m1')
  await expect(page.getByText('No data from before the move')).toBeVisible()
  await expect(page.getByText('Google now shows the new URL for every old page.')).toHaveCount(0)
  await expect(clicks).toContainText('moved to Harbor Gutters too, so its clicks include theirs.')
  await expect(clicks).toContainText('whose clicks aren’t counted here.')
  // Sent to a third site, which isn't a page here to open.
  api.move = { ...move, total: 1, pages: [{ ...move.pages[2]!, state: 'elsewhere', by: 'redirect', to: 'https://third.example/catering', now_new: null }] }
  await page.reload()
  const row = page.getByRole('table').getByRole('row').nth(1)
  await expect(row).toContainText('Leads to another site')
  await expect(row.locator('td').last().getByRole('link')).toHaveCount(0)
})
