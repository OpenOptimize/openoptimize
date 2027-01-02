import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill, siteLink } from './view-data.ts'

// Links to a site's figures (decision 0232): making one, changing one, and what a visitor sees.

test.beforeEach(({ api }) => fill(api))

test('a link starts from what is on screen, and is made with what is chosen', async ({ page, api }) => {
  await page.goto(`/sites/s1/search-console?country=aus&device=mobile&filters=${encodeURIComponent(JSON.stringify([{ on: 'query', operator: 'not_contains', value: 'example' }, { on: 'clicks', operator: 'at_least', value: '2' }]))}`)
  await page.getByRole('button', { name: 'Share', exact: true }).click()
  await page.getByRole('button', { name: 'Send a link' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Who is it for?').fill('Kim')
  await dialog.getByLabel('Countries').check()
  await dialog.getByLabel('CTR').uncheck()
  await dialog.getByLabel('Needs a password').check()
  await dialog.getByRole('button', { name: 'Create link' }).click()
  await expect(dialog.getByRole('alert')).toHaveText([/^Not every filter on your screen can be kept here.*Left out: .*Clicks.*2/, 'Set a password, or turn it off.'])
  await dialog.getByLabel('Password', { exact: true }).fill('correct horse')
  await dialog.getByRole('button', { name: 'Create link' }).click()
  await expect(dialog.getByLabel('Link', { exact: true })).toHaveValue(/\/view\/view-token$/)
  expect(api.siteLinksSent).toEqual([['POST', '/sites/s1/links', {
    name: 'Kim', ends: null, password: 'correct horse',
    shows: { screens: ['chart', 'queries', 'pages', 'countries'], measures: ['clicks', 'impressions', 'position'], type: 'web', range: '28', compare: 'previous', country: 'aus', device: 'mobile', only: [{ on: 'query', operator: 'not_contains', value: 'example' }], choose_dates: false, mark: true },
  }]])
})

test('one list has both kinds of link, and a site’s can be changed and ended', async ({ page, api }) => {
  api.siteLinks.links.push(siteLink({ id: 'v2', name: 'Old', ends: '2026-01-01T00:00:00Z' }))
  await page.goto('/links')
  const list = page.getByRole('region', { name: 'Shared links' })
  await expect(list.getByText('Kim at Example')).toBeVisible()
  await expect(list.getByText('how to clean gutters 1', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Ended', exact: true }).click()
  await expect(list.getByText('Old', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Active', exact: true }).click()
  await list.getByRole('button', { name: 'Change' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Queries', { exact: true }).uncheck()
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(dialog).toBeHidden()
  const { shows } = siteLink()
  expect(api.siteLinksSent).toEqual([['PUT', '/site-links/v1', { name: 'Kim at Example', ends: null, shows: { ...shows, screens: ['chart'] } }]])
  await list.locator('div', { hasText: 'Kim at Example' }).last().getByRole('button', { name: 'End' }).click()
  await expect(list.getByText('Kim at Example')).toBeHidden()
  expect(api.siteLinksSent.at(-1)).toEqual(['DELETE', '/site-links/v1', null])
})

test('a visitor sees the figures, sorts and searches them, and reaches the public pages', async ({ page, api }) => {
  await page.goto('/view/view-token')
  await expect(page.getByRole('heading', { name: 'Example' })).toBeVisible()
  await expect(page.getByText('compared with 6 Oct to 2 Nov 2026')).toBeVisible()
  await expect(page.getByRole('button', { name: /^Total clicks/ })).toContainText('100')
  await expect(page.getByText('12 Nov 2026 is missing')).toBeVisible()
  await page.getByRole('button', { name: 'Impressions', exact: true }).click()
  await page.getByLabel('Search queries').fill('guard')
  await expect.poll(() => api.viewAsked.at(-1)).toEqual(['queries', { q: 'guard', sort: 'impressions', direction: 'desc' }])
  await page.getByRole('button', { name: 'Pages', exact: true }).click()
  await expect(page.getByRole('link', { name: /How to look after your gutters/ })).toHaveAttribute('href', 'https://www.example.com/guides/gutters/')
  await expect(page.getByRole('link', { name: /Made with/ })).toBeVisible()
  // Nothing of the app is asked for, and none of it is on the page.
  await expect(page.getByRole('navigation')).toHaveCount(0)
})

test('only the figures chosen are drawn, and the dates only move where they may', async ({ page, api }) => {
  api.view = { ...api.view!, measures: ['position'], mark: false }
  api.viewScreens.queries = { rows: [{ name: 'gutter guard', title: '', now: { position: 3.2 }, before: { position: 4 } }], total: 1, page: 1, page_size: 50, absent: false, notes: [] }
  await page.goto('/view/view-token')
  await expect(page.getByRole('columnheader')).toHaveText(['Query', 'Position'])
  await expect(page.getByText('Clicks')).toHaveCount(0)
  await expect(page.getByRole('link', { name: /Made with/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Dates/ })).toHaveCount(0)
  const { range, compare, spans, first, last } = api.performance!.search
  api.view = { ...api.view, dates: { range, compare, spans, first: first!, last: last!, empty: [] } }
  await page.reload()
  await page.getByRole('button', { name: /^Dates/ }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Last 7 days' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Apply' }).click()
  await expect.poll(() => api.viewAsked.at(-1)![1].range).toBe('7')
})

test('the app’s usual dates can be chosen on a link that starts from others', async ({ page, api }) => {
  const { spans, first, last } = api.performance!.search
  api.view = { ...api.view!, before: null, dates: { range: '7', compare: '', spans, first: first!, last: last!, empty: [] } }
  await page.goto('/view/view-token')
  await page.getByRole('button', { name: /^Dates/ }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('button', { name: 'Last 7 days' })).toHaveAttribute('aria-pressed', 'true')
  await dialog.getByRole('button', { name: 'Last 28 days' }).click()
  await dialog.getByRole('button', { name: 'Apply' }).click()
  await expect.poll(() => api.viewAsked.at(-1)![1]).toMatchObject({ range: '28', compare: 'none' })
})

test('rows for other dates never stay under new ones, and what is left out isn’t named', async ({ page, api }) => {
  api.view = { ...api.view!, only: [{ on: 'query', operator: 'not_contains', value: '' }] }
  await page.goto('/view/view-token')
  await expect(page.getByText('Some queries left out')).toBeVisible()
  await expect(page.getByText('gutter guard')).toBeVisible()
  delete api.viewScreens.queries
  await page.getByRole('button', { name: 'Impressions', exact: true }).click()
  await expect(page.getByText('This link doesn’t show that.')).toBeVisible()
  await expect(page.getByText('gutter guard')).toHaveCount(0)
})

test('a link this version can’t read is listed, and can only be ended', async ({ page, api }) => {
  api.siteLinks.links = [siteLink({ shows: null })]
  await page.goto('/links')
  const list = page.getByRole('region', { name: 'Shared links' })
  await expect(list.getByText('Kim at Example')).toBeVisible()
  await expect(list.getByRole('button', { name: 'Change' })).toHaveCount(0)
})

test('a password comes first, and a dead link says so', async ({ page, api }) => {
  api.viewPassword = 'correct horse'
  await page.goto('/view/view-token')
  await expect(page.getByText('Example')).toHaveCount(0)
  await page.getByLabel('Password').fill('wrong')
  await page.getByRole('button', { name: 'Open' }).click()
  await expect(page.getByRole('alert')).toHaveText('That isn’t the password.')
  await page.getByLabel('Password').fill('correct horse')
  await page.getByRole('button', { name: 'Open' }).click()
  await expect(page.getByRole('heading', { name: 'Example' })).toBeVisible()
  api.view = null
  await page.reload()
  await expect(page.getByText('This link is no longer active.')).toBeVisible()
})

for (const width of [360, 390, 768, 1440]) {
  test(`the page and the dialog fit at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/view/view-token')
    await expect(page.getByText('gutter guard')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.goto('/sites/s1/overview')
    await page.getByRole('button', { name: 'Share', exact: true }).click()
  await page.getByRole('button', { name: 'Send a link' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('button', { name: 'Create link' })).toBeVisible()
    await expectNoPageOverflow(page)
    expect(await dialog.evaluate((d) => d.scrollWidth - d.clientWidth)).toBe(0)
  })
}
