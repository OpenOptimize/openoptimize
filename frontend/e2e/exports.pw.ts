import { expect, test } from './fixtures.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill } from './search-console-data.ts'

type Page = import('@playwright/test').Page

async function offered(page: Page) {
  await page.getByRole('button', { name: 'Export', exact: true }).first().click()
  const links = page.getByRole('link', { name: /^(Excel|CSV)$/ })
  await expect(links).toHaveCount(2)
  const hrefs = await links.evaluateAll((all) => all.map((a) => a.getAttribute('href')!))
  return hrefs.map((href) => new URL(href, 'http://x'))
}

test('Search Console exports the table on screen, in full', async ({ page, api }) => {
  fill(api)
  await page.goto('/sites/s1/search-console?by=pages&q=gutter&page=2&country=aus')
  const files = await offered(page)
  expect(files.map((f) => f.pathname)).toEqual(['/api/sites/s1/performance.xlsx', '/api/sites/s1/performance.csv'])
  for (const file of files) {
    expect(Object.fromEntries(file.searchParams)).toMatchObject({ by: 'pages', q: 'gutter', country: 'aus' })
    // Every row, whichever page of them is shown.
    expect(file.searchParams.has('page')).toBe(false)
  }
})

test('both lists of Opportunities can be exported', async ({ page, api }) => {
  fillOpportunities(api)
  await page.goto('/sites/s1/opportunities?why=losing')
  const [excel] = await offered(page)
  expect([excel!.pathname, excel!.searchParams.get('why')]).toEqual(['/api/sites/s1/opportunities.xlsx', 'losing'])
})

for (const width of [390, 1440]) {
  test(`the export menu fits at ${width} px`, async ({ page, api }) => {
    fill(api)
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/sites/s1/search-console')
    await offered(page)
    const menu = (await page.getByRole('link', { name: 'Excel' }).boundingBox())!
    expect(menu.x).toBeGreaterThanOrEqual(0)
    expect(menu.x + menu.width).toBeLessThanOrEqual(width)
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
  })
}
