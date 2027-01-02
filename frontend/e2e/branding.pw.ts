import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fillReports } from './view-data.ts'

// The workspace's own name, logo and color on what it shares (decision 0235).

const LOGO = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="80"><rect width="80" height="80" rx="16" fill="#1b2a5a"/><rect x="100" y="25" width="200" height="30" fill="#1b2a5a"/></svg>')}`
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64')

test.beforeEach(({ api }) => fillReports(api))

test('it is set in Settings, and a faint color is said to be changed', async ({ page, api }) => {
  await page.goto('/settings/branding')
  await expect(page.getByRole('button', { name: 'Save' })).toBeDisabled()
  await page.getByLabel('Name', { exact: true }).fill('Example Agency')
  await page.getByLabel('Color', { exact: true }).fill('#ffcc')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('alert')).toContainText('like #0a66c2')
  await page.getByLabel('Color', { exact: true }).fill('#ffcc00')
  await expect(page.getByText('Too faint to read on white, so a darker one is used there.')).toBeVisible()
  await page.getByLabel('Logo', { exact: true }).setInputFiles({ name: 'logo.png', mimeType: 'image/png', buffer: PIXEL })
  await expect(page.getByRole('group', { name: 'On light' }).getByRole('img', { name: 'Example Agency' })).toBeVisible()
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Saved', { exact: true })).toBeVisible()
  expect(api.brand).toMatchObject({ name: 'Example Agency', accent: '#ffcc00' })
  expect(api.brand.logo).toMatch(/^data:image\/png;base64,/)
  // The buttons go once pressed, and the keyboard is left on what they emptied.
  await page.getByRole('button', { name: 'Remove logo' }).click()
  await expect(page.getByLabel('Logo', { exact: true })).toBeFocused()
  await page.getByRole('button', { name: 'Use the usual one' }).click()
  await expect(page.getByLabel('Color', { exact: true })).toBeFocused()
})

for (const theme of ['light', 'dark'] as const) {
  test(`links and reports show it, readable on ${theme}`, async ({ page, api }) => {
    const brand = { name: 'Example Agency', accent: '#ffcc00', logo: LOGO, logo_light: false }
    await page.emulateMedia({ colorScheme: theme })
    api.view = { ...api.view!, brand }
    api.reportSeen = { ...api.reportSeen!, brand }
    for (const report of [false, true]) {
      api.view = { ...api.view, report }
      await page.goto('/view/view-token')
      await expect(page.getByRole('img', { name: 'Example Agency' })).toBeVisible()
      const line = page.locator('[data-line="clicks"] polyline').first()
      // The chart's line is in their color, or the nearest that can be read here.
      const stroke = await line.evaluate((el) => getComputedStyle(el).stroke)
      expect(stroke).toBe(theme === 'dark' ? 'rgb(255, 204, 0)' : 'rgb(143, 114, 0)')
    }
  })
}

for (const width of [390, 1440]) {
  test(`it fits at ${width} px`, async ({ page, api }) => {
    const brand = { name: 'A rather long name for an agency that does a lot of things', accent: '#0a66c2', logo: LOGO, logo_light: false }
    api.brand = brand
    api.view = { ...api.view!, brand }
    await page.setViewportSize({ width, height: 844 })
    for (const at of ['/settings/branding', '/view/view-token']) {
      await page.goto(at)
      await expect(page.getByRole('img', { name: brand.name }).first()).toBeVisible()
      await expectNoPageOverflow(page)
      // Nor cut off inside its own panel.
      if (at.startsWith('/settings')) expect(await page.getByRole('group', { name: 'On dark' }).evaluate((el) => el.getBoundingClientRect().right)).toBeLessThan(width)
      if (process.env.LOOK) await page.screenshot({ path: `${process.env.LOOK}/brand-${at.startsWith('/view') ? 'link' : 'set'}-${width}.png` })
    }
  })
}
