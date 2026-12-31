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
  api.google.workspace = { connected: '2026-12-20T02:00:00Z', connected_by: 'Sam', problem: '', checked: null, revision: 'r1' }
  api.workspaceProperties.properties = [
    { level: 'workspace', site_url: DOMAIN, readable: true, sites: [{ id: 'x', name: 'Example' }] },
    { level: 'workspace', site_url: 'https://shop.example.com/', readable: true, sites: [] },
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
      expect(api.siteCreates).toEqual([{ sites: [{ name: 'Example shop', home: 'https://www.example.com/', country: 'AU' }], property: { level: 'workspace', site_url: DOMAIN } }])
    })

    test('country folders become a site each, and all or none are added', async ({ page, api }) => {
      connect(api)
      api.aboutProperty = { ...api.aboutProperty, folders: FOLDERS }
      await page.goto(`/settings/sites?add=${encodeURIComponent(DOMAIN)}`)
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('button', { name: 'Add 2 sites' }).click()
      await expect(page.getByRole('button', { name: 'Edit Example NZ' })).toBeVisible()
      expect(api.siteCreates).toEqual([{ sites: FOLDERS, property: { level: 'workspace', site_url: DOMAIN } }])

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

for (const width of [390, 1440]) test(`many are added at once at ${width} px`, async ({ page, api }) => {
  await page.setViewportSize({ width, height: 844 })
  connect(api)
  const own = (host: string, name: string, country: string | null) => ({ home: `https://${host}/`, name, country, folders: [] })
  for (const url of ['sc-domain:harbor.example', 'https://www.harbor.example/', 'https://maple.example/', 'https://taken.example/']) api.workspaceProperties.properties.push({ level: 'workspace', site_url: url, readable: true, sites: [] })
  api.aboutProperties = {
    'https://shop.example.com/': { ...own('shop.example.com', 'Shop', 'AU'), folders: FOLDERS },
    'sc-domain:harbor.example': own('www.harbor.example', 'Harbor', 'AU'),
    'https://www.harbor.example/': own('www.harbor.example', 'Harbor', 'AU'),
    'https://maple.example/': own('maple.example', 'Maple', null),
    'https://taken.example/': own('taken.example', 'Taken', 'AU'),
  }
  // Someone else adds one of that name meanwhile.
  await page.route('**/api/new-sites', async (route) => {
    const sent = route.request().postDataJSON() as { sites: { name: string }[] }
    if (sent.sites[0]!.name !== 'Taken') return route.fallback()
    api.siteCreates.push(sent)
    await route.fulfill({ status: 409, json: { detail: 'There is already a site called Taken' } })
  })
  await page.goto('/settings/sites?add=')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Add several at once' }).click()
  await dialog.getByRole('checkbox', { name: 'All 5' }).check()
  await dialog.getByRole('button', { name: 'Next' }).click()
  await expect(dialog).toContainText('Same address as harbor.example, so it is left out.')
  const add = dialog.getByRole('button', { name: /^Add \d/ })
  await expect(add).toHaveText('Add 4 sites')
  await dialog.getByRole('checkbox', { name: 'Make a site for each country: /au/, /nz/' }).check()
  await expect(add).toHaveText('Add 5 sites')
  // A country Google couldn't say, and whether to import, are both asked.
  await dialog.getByRole('radio', { name: /^Not yet/ }).check()
  await expect(add).toBeDisabled()
  await dialog.getByLabel('Main country for maple.example').selectOption('AU')
  await expectNoPageOverflow(page)
  await add.click()
  await expect(dialog).toContainText('There is already a site called Taken')
  expect(api.siteCreates).toHaveLength(4)
  expect(api.siteCreates[0]).toEqual({ sites: FOLDERS, property: { level: 'workspace', site_url: 'https://shop.example.com/' }, import_figures: false })
  // Only the one that failed is sent again.
  await dialog.getByLabel('Name for taken.example').fill('Another name')
  await dialog.getByRole('button', { name: 'Add 1 site', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.siteCreates).toHaveLength(5)
})

test('when none of several can be added, none is said to be in', async ({ page, api }) => {
  connect(api)
  api.workspaceProperties = { ...api.workspaceProperties, properties: ['https://one.example/', 'https://two.example/'].map((url) => ({ level: 'workspace', site_url: url, readable: true, sites: [] })) }
  api.aboutProperties = Object.fromEntries(['one', 'two'].map((name) => [`https://${name}.example/`, { home: `https://${name}.example/`, name, country: 'AU', folders: [] }]))
  await page.route('**/api/new-sites', (route) => route.fulfill({ status: 409, json: { detail: 'There is already a site called that' } }))
  await page.goto('/settings/sites?add=')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Add several at once' }).click()
  await dialog.getByRole('checkbox', { name: 'All 2' }).check()
  await dialog.getByRole('button', { name: 'Next' }).click()
  await dialog.getByRole('radio', { name: /^Not yet/ }).check()
  await dialog.getByRole('button', { name: 'Add 2 sites' }).click()
  await expect(dialog).toContainText('None could be added.')
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeEnabled()
})
