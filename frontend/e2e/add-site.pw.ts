import type { MockApi } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Adding a site from Search Console or by its address (decision 0096).

const DOMAIN = 'sc-domain:example.com'
const FOLDERS = [
  { home: 'https://www.example.com/au/', name: 'Example AU', country: 'AU' },
  { home: 'https://www.example.com/nz/', name: 'Example NZ', country: 'NZ' },
]

function connect(api: MockApi) {
  api.google.configured = true
  api.google.accounts = [{ id: 'g1', product: 'search_console', level: 'workspace', email: 'sam@agency.example', connected: '2026-12-20T02:00:00Z', connected_by: 'Sam Owner', problem: '', checked: null, revision: 'r1' }]
  api.workspaceProperties.properties = [
    { site_url: DOMAIN, readable: true, sites: [{ id: 'x', name: 'Example' }] },
    { site_url: 'https://shop.example.com/', readable: true, sites: [] },
  ]
}

for (const width of [390, 1440]) {
  test.describe(`at ${width} px`, () => {
    test.beforeEach(async ({ page }) => page.setViewportSize({ width, height: 844 }))

    test('a property fills in the rest, and can be used by another site', async ({ page, api }) => {
      connect(api)
      await page.goto('/settings/sites')
      await page.getByRole('button', { name: 'Add site' }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByText('Already a site')).toHaveCount(1)
      await dialog.getByRole('radio', { name: /^example.com/ }).check()
      await expect(dialog.getByLabel('Address')).toHaveValue('https://www.example.com/')
      await expect(dialog.getByLabel('Main country')).toHaveValue('AU')
      await expectNoPageOverflow(page)
      await dialog.getByLabel('Name').fill('Example shop')
      await dialog.getByRole('button', { name: 'Add site' }).click()
      await expect(dialog).toHaveCount(0)
      await expect(page.getByRole('region', { name: 'Sites' }).getByText('Example shop')).toBeVisible()
      expect(api.siteCreates).toEqual([{ sites: [{ name: 'Example shop', home: 'https://www.example.com/', country: 'AU' }], property: { site_url: DOMAIN } }])
    })

    test('country folders become a site each, and all or none are added', async ({ page, api }) => {
      connect(api)
      api.aboutProperty = { ...api.aboutProperty, folders: FOLDERS }
      await page.goto(`/settings/sites?add=${encodeURIComponent(DOMAIN)}`)
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('button', { name: 'Add 2 sites' }).click()
      await expect(page.getByRole('button', { name: 'Edit Example NZ' })).toBeVisible()
      expect(api.siteCreates).toEqual([{ sites: FOLDERS, property: { site_url: DOMAIN } }])

      await page.goto(`/settings/sites?add=${encodeURIComponent(DOMAIN)}`)
      await dialog.getByRole('checkbox', { name: /Example NZ/ }).uncheck()
      await expectNoPageOverflow(page)
      await dialog.getByRole('button', { name: 'Add site' }).click()
      await expect(dialog.getByRole('alert')).toHaveText('There is already a site called Example AU')
    })

    test('with every folder cleared it is one site again', async ({ page, api }) => {
      connect(api)
      api.aboutProperty = { ...api.aboutProperty, folders: FOLDERS }
      await page.goto(`/settings/sites?add=${encodeURIComponent(DOMAIN)}`)
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('checkbox', { name: /Example AU/ }).uncheck()
      await dialog.getByRole('checkbox', { name: /Example NZ/ }).uncheck()
      await dialog.getByRole('button', { name: 'Add site' }).click()
      await expect(page.getByRole('button', { name: 'Edit Example' })).toBeVisible()
    })
  })
}

test('a typed address offers the narrowest property that holds it, which can be left out', async ({ page, api }) => {
  connect(api)
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Add site' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Or any website').fill('shop.example.com/sale')
  await expect(dialog.getByRole('checkbox', { name: 'Use its Search Console figures, from https://shop.example.com/' })).toBeChecked()
  await dialog.getByLabel('Or any website').fill('blog.example.com')
  const use = dialog.getByRole('checkbox', { name: 'Use its Search Console figures, from example.com' })
  await expect(use).toBeChecked()
  await use.uncheck()
  await dialog.getByLabel('Main country').selectOption('AU')
  await dialog.getByRole('button', { name: 'Add site' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.siteCreates).toEqual([{ sites: [{ name: 'Blog', home: 'blog.example.com', country: 'AU' }], property: null }])
})

test('any website can be added when Google cannot be asked', async ({ page, api }) => {
  connect(api)
  await page.route('**/api/search-console/properties', (route) => route.fulfill({ status: 502, json: { detail: 'Google didn’t answer.' } }))
  await page.goto('/settings/sites')
  await page.getByRole('button', { name: 'Add site' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('alert')).toBeVisible()
  await dialog.getByLabel('Website').fill('example.org')
  await dialog.getByLabel('Main country').selectOption('AU')
  await dialog.getByRole('button', { name: 'Add site' }).click()
  await expect(page.getByRole('button', { name: 'Edit Example' })).toBeVisible()
})
