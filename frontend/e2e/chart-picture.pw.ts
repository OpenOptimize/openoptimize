import { readFile } from 'node:fs/promises'
import type { Page } from '@playwright/test'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill } from './search-console-data.ts'

// Pictures of charts (decision 0230). Every figure is made up.

test.beforeEach(({ api }) => {
  fill(api)
  fillOpportunities(api)
})

const open = async (page: Page, name: string, from = '/sites/s1/search-console') => {
  await page.goto(from)
  await page.getByRole('button', { name: `Make a picture of ${name}` }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('canvas')).toHaveAttribute('data-ready', 'true')
  return dialog
}
/** The width and height a PNG says it has. */
const sizeOf = (png: Buffer) => [png.readUInt32BE(16), png.readUInt32BE(20)]
const drawnAs = (dialog: import('@playwright/test').Locator) => dialog.locator('canvas').evaluate((c: HTMLCanvasElement) => c.toDataURL())

for (const [shape, size] of [['Slide', [1920, 1080]], ['Square', [1600, 1600]], ['Tall', [1280, 1600]], ['Wide', [2000, 840]]] as const) {
  test(`${shape} downloads as a PNG of its size, named for what it shows`, async ({ page }) => {
    const dialog = await open(page, 'Google Search performance')
    await dialog.getByRole('button', { name: shape, exact: true }).click()
    await expect(dialog.locator('canvas')).toHaveAttribute('data-ready', 'true')
    const [file] = await Promise.all([page.waitForEvent('download'), dialog.getByRole('button', { name: 'Download' }).click()])
    expect(file.suggestedFilename()).toBe('example-google-search-performance-2026-11-03-to-2026-11-30.png')
    const png = await readFile((await file.path())!)
    expect(png.subarray(1, 4).toString()).toBe('PNG')
    expect(sizeOf(png)).toEqual([...size])
  })
}

test('it asks for nothing while it is made, and copies as a picture', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto('/sites/s1/search-console')
  await expect(page.getByRole('button', { name: 'gutter cleaning', exact: true })).toBeVisible()
  await page.waitForLoadState('networkidle')
  const asked: string[] = []
  page.on('request', (r) => { if (!/^(blob|data):/.test(r.url()) && !r.url().endsWith('.woff2') && !r.url().includes('/site-icons')) asked.push(r.url()) })
  await page.getByRole('button', { name: 'Make a picture of Google Search performance' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Copy' }).click()
  await expect(page.getByText('Copied. Paste it into')).toBeVisible()
  expect(await page.evaluate(async () => (await navigator.clipboard.read()).flatMap((item) => item.types))).toEqual(['image/png'])
  expect(asked).toEqual([])
})

test('hiding the site takes its name and the query out of the picture', async ({ page }) => {
  await page.goto('/sites/s1/search-console?open=gutter%20cleaning')
  await page.getByRole('button', { name: 'Make a picture of gutter cleaning' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('img')).toHaveAttribute('aria-label', /^Example\. gutter cleaning\./)
  await dialog.getByRole('switch', { name: 'Hide the site' }).click()
  await expect(dialog.getByRole('img')).toHaveAttribute('aria-label', /^One query\. 3 Nov to 30 Nov 2026, compared with 6 Oct to 2 Nov 2026\. Clicks 30, was 20/)
  await expect(dialog.getByLabel('Title')).toHaveValue('One query')
  await dialog.getByLabel('Title').fill('Our best query')
  await expect(dialog.getByRole('img')).toHaveAttribute('aria-label', /^Our best query\./)
})

test('a picture names the filters its figures follow, and none that could name a hidden site', async ({ page }) => {
  const filters = JSON.stringify([{ on: 'address', operator: 'contains', value: 'example-page' }, { on: 'clicks', operator: 'at_least', value: '1' }])
  await page.goto(`/sites/s1/search-console?country=aus&open=gutter%20cleaning&filters=${encodeURIComponent(filters)}`)
  for (const [name, from] of [['gutter cleaning', 'gutter cleaning'], ['Google Search performance', 'Google Search performance']] as const) {
    await page.getByRole('button', { name: `Make a picture of ${name}` }).click()
    const picture = page.getByRole('dialog').getByRole('img')
    await expect(picture).toHaveAttribute('aria-label', new RegExp(`^Example\\. ${from}\\. Australia\\. URL contains example-page\\. 3 Nov`))
    await page.getByRole('switch', { name: 'Hide the site' }).click()
    await expect(picture).toHaveAttribute('aria-label', /Australia\. Filtered\. 3 Nov/)
    await expect(picture).not.toHaveAttribute('aria-label', /example/i)
    await page.getByRole('switch', { name: 'Hide the site' }).click()
    await page.keyboard.press('Escape')
  }
})

test('the mark is on until it is turned off, and the choice is kept', async ({ page }) => {
  const dialog = await open(page, 'Google Search performance')
  const mark = dialog.getByRole('switch', { name: 'Made with OpenOptimize' })
  await expect(mark).toHaveAttribute('aria-checked', 'true')
  const marked = await drawnAs(dialog)
  await mark.click()
  await dialog.getByRole('button', { name: 'Dark' }).click()
  await expect(dialog.locator('canvas')).toHaveAttribute('data-ready', 'true')
  expect(await drawnAs(dialog)).not.toBe(marked)
  const again = await open(page, 'Google Search performance')
  await expect(again.getByRole('switch', { name: 'Made with OpenOptimize' })).toHaveAttribute('aria-checked', 'false')
  await expect(again.getByRole('button', { name: 'Dark' })).toHaveAttribute('aria-pressed', 'true')
})

test('it draws the lines that are on, narrowed as the screen is', async ({ page }) => {
  await page.goto('/sites/s1/search-console?country=aus&device=mobile&type=web-ai')
  await page.getByRole('button', { name: 'Total impressions' }).click()
  await page.getByRole('button', { name: 'Make a picture of Google Search performance' }).click()
  await expect(page.getByRole('dialog').getByRole('img')).toHaveAttribute('aria-label', 'Example. Google Search performance. Web: Generative AI. Australia. Mobile. 3 Nov to 30 Nov 2026, compared with 6 Oct to 2 Nov 2026. Clicks 100, was 80. The newest days may still change. Google Search Console. Gaps have no figures.')
})

test('it names no device where there are none to choose, and says which days are missing', async ({ page, api }) => {
  api.performance!.lists = ['pages', 'countries', 'dates']
  api.performance!.search.missing = { days: 2, first: '2026-11-12', last: '2026-11-14' }
  const dialog = await open(page, 'Google Search performance', '/sites/s1/search-console?device=mobile&type=discover')
  await expect(dialog.getByRole('img')).toHaveAttribute('aria-label', /^Example\. Google Search performance\. Discover\. 3 Nov.*2 days between 12 Nov and 14 Nov 2026 are missing, so figures can be too low\./)
})

test('a page is asked for over the very dates its picture says', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console?by=pages')
  await page.locator('tbody button[aria-expanded]').first().click()
  await expect.poll(() => api.pageAsked.at(-1)).toEqual({ range: '2026-11-03_2026-11-30', compare: '2026-10-06_2026-11-02' })
})

test('no picture is made while its figures are those of an earlier choice', async ({ page }) => {
  await page.goto('/sites/s1/search-console')
  const make = page.getByRole('button', { name: 'Make a picture of Google Search performance' })
  await expect(make).toBeEnabled()
  await page.route(/\/performance\?.*country=aus/, (route) => route.fulfill({ status: 500, json: { detail: 'Not now' } }))
  await page.getByLabel('Country').selectOption('aus')
  await expect(page.getByText('Not now')).toBeVisible()
  await expect(make).toBeDisabled()
})

for (const width of [360, 390, 768, 1440]) {
  test(`every chart on Overview can be a picture, and the dialog fits at ${width} px`, async ({ page, api }) => {
    // Ten pictures, each drawn full size.
    test.slow()
    api.overviewLayout = { boxes: [{ name: 'each-figure', shown: true }] }
    await page.setViewportSize({ width, height: 900 })
    for (const name of ['Google Search performance', 'Clicks from Google Search', 'Impressions in Google Search', 'Click-through rate in Google Search', 'Average position in Google Search']) {
      const dialog = await open(page, name, '/sites/s1/overview')
      for (const shape of ['Slide', 'Tall']) {
        await dialog.getByRole('button', { name: shape, exact: true }).click()
        const [outer, inner] = [await dialog.boundingBox(), await dialog.locator('canvas').boundingBox()]
        expect(inner!.x).toBeGreaterThanOrEqual(outer!.x)
        expect(inner!.x + inner!.width).toBeLessThanOrEqual(outer!.x + outer!.width)
      }
    }
    await expectNoPageOverflow(page)
  })
}
