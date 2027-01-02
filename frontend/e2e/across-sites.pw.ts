import { fill, fillAcross } from './all-sites-data.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Searches and pages across several sites (decision 0225).

for (const width of [390, 1440]) {
  test(`what fell in all the sites together, and in each, at ${width} px`, async ({ page, api }) => {
    fill(api)
    fillAcross(api)
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites')
    await page.getByRole('link', { name: 'Searches and pages across all sites' }).click()
    await expect(page.getByRole('heading', { name: 'Across sites' })).toBeVisible()
    const row = page.getByRole('row').nth(1)
    await expect(row).toContainText('Fell in 2 of 3 sites')
    await expect(row).toContainText('−350')
    await row.getByRole('button', { name: 'gutter cleaning near me' }).click()
    const link = page.getByRole('row').nth(2).getByRole('link', { name: /^Summit Roofing/ })
    const to = new URL((await link.getAttribute('href'))!, 'http://x')
    expect([to.pathname, to.searchParams.get('by'), to.searchParams.get('q'), to.searchParams.get('open')]).toEqual(['/sites/s2/search-console', 'queries', 'gutter cleaning near me', 'gutter cleaning near me'])
    expect(to.searchParams.get('range')).toMatch(/^\d{4}-\d\d-\d\d_/)
    // One site alone has nothing to open first.
    await expect(page.getByRole('link', { name: /^emergency roof repair/ })).toHaveAttribute('href', /^\/sites\/s2\//)
    await page.getByRole('button', { name: 'Which are left out?' }).click()
    await expect(page.getByText('Brightside Tutors: its data starts after these dates do')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Competing' }).click()
    await expect(page.getByRole('rowheader', { name: /^roof inspection/ })).toContainText('United States')
    await expect(page.getByText('3 more are left out, as every site there averages position 3 or better.')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Growing' })).toHaveCount(0)
    await expect(page.getByRole('row').nth(2).getByRole('link')).toHaveAttribute('href', /country=usa/)
    await expectNoPageOverflow(page)
  })
}

test('what is asked for is in the URL', async ({ page, api }) => {
  fill(api)
  fillAcross(api)
  await page.goto('/across?page=2')
  await page.getByRole('button', { name: 'Growing' }).click()
  await page.getByRole('button', { name: 'Pages' }).click()
  await page.getByRole('button', { name: 'Group: All sites' }).click()
  await page.getByRole('button', { name: /^Home services/ }).click()
  await page.getByRole('textbox', { name: 'Search pages' }).fill('roof')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/q=roof/)
  await expect.poll(() => api.acrossAsked.at(-1)).toEqual({ what: 'pages', way: 'rose', group: 'g1', q: 'roof' })
  await expect(page.getByRole('button', { name: 'New group' })).toHaveCount(0)
})

test('it says why there is nothing, and when it took too long', async ({ page, api }) => {
  fill(api)
  fillAcross(api)
  api.across = { ...api.across!, moved: [], shared: [], counted: [], left: [], even: false }
  await page.goto('/across')
  await expect(page.getByRole('heading', { name: 'Choose two periods of the same length' })).toBeVisible()
  api.across = { ...api.across, counted: ['s1', 's2'] }
  await page.getByRole('button', { name: 'Competing' }).click()
  await expect(page.getByRole('heading', { name: 'Your sites only share searches where they all rank in the top 3' })).toBeVisible()
  api.across = null
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('That took too long')
})

test('nothing is said of a list while its own answer is on the way', async ({ page, api }) => {
  fill(api)
  fillAcross(api)
  await page.goto('/across')
  await expect(page.getByRole('table')).toBeVisible()
  let go = () => {}
  const held = new Promise<void>((done) => { go = done })
  await page.route(/\/all-sites\/across/, async (route) => { await held; await route.fallback() })
  await page.getByRole('button', { name: 'Competing' }).click()
  await expect(page.getByText('Calculating…')).toBeVisible()
  await expect(page.getByRole('heading', { name: /compete|near the top/ })).toHaveCount(0)
  await expect(page.getByRole('table')).toHaveCount(0)
  go()
  await expect(page.getByRole('table')).toBeVisible()
})
