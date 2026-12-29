import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { DESKTOPS, expect, expectNoPageOverflow, test, wheelUntilVisible } from './fixtures.ts'
import type { Locator, Page } from '@playwright/test'

const SITE = (n: number) => `site${n}.example`
const panel = (page: Page) => page.getByRole('complementary', { name: 'Brief' })

/** Where the name's own letters are drawn: the link around them would stay put if an icon pushed them along. */
const nameAt = (link: Locator) => link.evaluate((a) => {
  const words = document.createTreeWalker(a, NodeFilter.SHOW_TEXT, (n) => (n.parentElement!.closest('[aria-hidden]') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT))
  const range = document.createRange()
  range.selectNodeContents(words.nextNode()!)
  const { x, y } = range.getBoundingClientRect()
  return { x, y }
})

async function openPages(page: Page) {
  if (page.viewportSize()!.width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  const row = panel(page).getByRole('button', { name: /^Pages/ })
  await wheelUntilVisible(page, panel(page).locator('.brief-panel'), row)
  await row.click()
}

for (const size of [{ width: 375, height: 700 }, ...DESKTOPS]) {
  test(`ranking pages show icons, and letters where there is none, at ${size.width} × ${size.height}`, async ({ page, api }) => {
    api.icons = [SITE(1)]
    // Still being looked up until this test says otherwise.
    api.iconsLater = Infinity
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await openPages(page)
    const rows = panel(page).getByRole('listitem')
    const link = rows.first().getByRole('link')
    await expect(link).toBeVisible()
    const icon = rows.first().locator('img')
    await expect(rows.first().locator('span[aria-hidden]').filter({ hasText: /^[A-Z0-9]{2}$/ })).toBeVisible()
    await expect(icon).toHaveCount(0)
    const before = await nameAt(link)

    api.iconsLater = 0
    await expect(icon).toBeVisible()
    expect(await icon.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0)
    // The name has not moved to make room for it.
    expect(await nameAt(link)).toEqual(before)
    await expect(rows.nth(1).locator('img')).toHaveCount(0)
    await expect(rows.nth(1).locator('span[aria-hidden]').filter({ hasText: /^[A-Z0-9]{2}$/ })).toBeVisible()
    // Screen readers hear the name alone.
    await expect(link).toHaveAccessibleName(SITE(1))
    await expectNoPageOverflow(page)
  })
}

test('an icon that takes a while still appears on the open screen', async ({ page, api }) => {
  api.icons = [SITE(1)]
  api.iconsLater = Infinity
  await page.clock.install()
  await page.goto(`/briefs/${BRIEF_ID}`)
  await openPages(page)
  const icon = panel(page).getByRole('listitem').first().locator('img')
  const asked = { count: 0 }
  page.on('request', (r) => { if (r.url().endsWith('/site-icons')) asked.count += 1 })
  // Well past the few seconds a short list takes.
  for (let s = 0; s < 30; s += 2) {
    const answered = page.waitForResponse('**/site-icons', { timeout: 700 }).catch(() => null)
    await page.clock.runFor(2000)
    await answered
  }
  await expect(icon).toHaveCount(0)
  const before = asked.count
  api.iconsLater = 0
  await page.clock.runFor(6000)
  await expect(icon).toBeVisible()
  // And no more is asked once the server says that was all.
  await expect.poll(() => asked.count).toBeGreaterThan(before)
  const last = asked.count
  await page.clock.runFor(30_000)
  expect(asked.count).toBe(last)
})

test('an icon that will not load leaves the letters', async ({ page, api }) => {
  api.icons = [SITE(1)]
  await page.route('**/api/site-icons/*', (route) => route.fulfill({ status: 404, json: { detail: 'Icon not found' } }))
  await page.goto(`/briefs/${BRIEF_ID}`)
  await openPages(page)
  const first = panel(page).getByRole('listitem').first()
  await expect(first.locator('span[aria-hidden]').filter({ hasText: /^[A-Z0-9]{2}$/ })).toBeVisible()
  await expect(first.locator('img')).toHaveCount(0)
})

test('a shared brief asks for icons through its link, and no page asks anyone else', async ({ page, api, baseURL }) => {
  api.icons = [SITE(1)]
  const asked: string[] = []
  // The app's own tab icon, which some browsers ask for and others do not.
  const tab = new URL('/favicon.svg', baseURL).href
  page.on('request', (r) => { if (/icon/i.test(r.url()) && r.url() !== tab && !r.url().includes('/src/')) asked.push(new URL(r.url()).pathname) })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await panel(page).locator('[data-opens="score"]').click()
  await expect(panel(page).getByRole('listitem').filter({ hasText: SITE(1) }).locator('img')).toBeVisible()
  expect(asked).toContain(`/api/shared/${VIEW_TOKEN}/site-icons`)
  expect(asked.filter((p) => !p.startsWith('/api/shared/') && !p.startsWith('/api/site-icons/'))).toEqual([])
})
