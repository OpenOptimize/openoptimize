import { expect, test } from './fixtures.ts'

// Sites in Settings (decision 0053): owners and admins add and remove them; members and
// viewers see them and change nothing.

test('an owner adds a site, which becomes the default, and deletes it', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await expect(section.getByText('No sites yet.')).toBeVisible()

  await section.getByRole('button', { name: 'Add site' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Name').fill('Example AU')
  await dialog.getByLabel('Home page').fill('https://example.com/au/')
  await expect(dialog.getByRole('checkbox', { name: 'Default site for new briefs' })).toBeChecked()
  await dialog.getByRole('button', { name: 'Add site' }).click()

  await expect(dialog).toHaveCount(0)
  await expect(section.getByText('Example AU')).toBeVisible()
  await expect(section.getByText('Default', { exact: true })).toBeVisible()
  await expect(section.getByText('example.com/au/')).toBeVisible()
  expect(api.sites[0].markets).toEqual([{ country: 'AU', language: 'en', is_primary: true }])

  await section.getByRole('button', { name: 'Delete Example AU' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete site' }).click()
  await expect(section.getByText('No sites yet.')).toBeVisible()
  expect(api.writes).toEqual(['POST /sites', 'DELETE /sites/s1'])
})

test('a member sees the sites and is offered no change', async ({ page, api }) => {
  api.role = 'member'
  api.sites = [{
    id: 's1', name: 'Example AU', home: 'https://example.com/au/', is_default: true,
    scopes: [{ host: 'example.com', path: '/au/', kind: 'include' }, { host: 'example.com', path: '/au/careers/', kind: 'exclude' }],
    markets: [{ country: 'AU', language: 'en', is_primary: true }],
    sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 3, created: '2026-12-01T00:00:00Z',
  }]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await expect(section.getByText('Example AU')).toBeVisible()
  await expect(section.getByText(/leaves out example\.com\/au\/careers\//)).toBeVisible()
  await expect(section.getByText('Australia · 3 briefs')).toBeVisible()
  await expect(section.getByText('Only an owner or admin can change them.', { exact: false })).toBeVisible()
  await expect(section.getByRole('button')).toHaveCount(0)
  expect(api.writes).toEqual([])
})
