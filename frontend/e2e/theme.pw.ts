import { DESKTOPS, expect, test } from './fixtures.ts'

const theme = (page: import('@playwright/test').Page) => page.locator('html').getAttribute('data-theme')

async function openMenu(page: import('@playwright/test').Page) {
  await page.getByRole('button', { name: 'Account' }).click()
  return page.getByRole('button', { name: 'System', exact: true })
}

test.beforeEach(async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
})

test('System is the first choice and follows the device, live', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.goto('/briefs')
  const system = await openMenu(page)
  await expect(page.locator('[data-slot="popover-content"] .seg button')).toHaveText(['System', 'Dark', 'Light'])
  await expect(system).toHaveAttribute('aria-pressed', 'true')
  expect(await theme(page)).toBe('dark')

  await page.emulateMedia({ colorScheme: 'light' })
  await expect.poll(() => theme(page)).toBe('light')
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect.poll(() => theme(page)).toBe('dark')
})

test('Dark and Light ignore the device, and are kept over a reload', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.goto('/briefs')
  await openMenu(page)
  await page.getByRole('button', { name: 'Light', exact: true }).click()
  await expect.poll(() => theme(page)).toBe('light')
  await page.emulateMedia({ colorScheme: 'light' })
  await page.emulateMedia({ colorScheme: 'dark' })
  expect(await theme(page)).toBe('light')
  await page.reload()
  expect(await theme(page)).toBe('light')

  await openMenu(page)
  await page.getByRole('button', { name: 'Dark', exact: true }).click()
  await page.emulateMedia({ colorScheme: 'light' })
  expect(await theme(page)).toBe('dark')
  await page.reload()
  expect(await theme(page)).toBe('dark')
  await expect(await openMenu(page)).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByRole('button', { name: 'Dark', exact: true })).toHaveAttribute('aria-pressed', 'true')
})

test('the theme is set before the app loads, and a saved choice is kept', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' })
  // Stop the app's own script, so only the first-paint script can have set the theme.
  await page.route(/\/src\/main\.tsx/, (route) => route.abort())
  await page.goto('/briefs')
  expect(await theme(page)).toBe('light')
  await page.evaluate(() => localStorage.setItem('openoptimize.look', JSON.stringify({ theme: 'dark', page: 'white', terms: false })))
  await page.reload()
  expect(await theme(page)).toBe('dark')
})

test('the writing page keeps its own setting when the theme changes', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.goto('/briefs')
  await page.evaluate(() => localStorage.setItem('openoptimize.look', JSON.stringify({ theme: 'system', page: 'dark', terms: false })))
  await page.reload()
  await page.emulateMedia({ colorScheme: 'light' })
  await expect.poll(() => theme(page)).toBe('light')
  expect(await page.locator('html').getAttribute('data-page')).toBe('dark')
})
