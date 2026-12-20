import type { Site } from '../src/lib/types.ts'
import { expect, test } from './fixtures.ts'

function site(id: string, name: string, isDefault: boolean): Site {
  return {
    id, name, home: `https://example.com/${id}/`, is_default: isDefault,
    scopes: [
      { host: 'example.com', path: `/${id}/`, kind: 'include' },
      { host: 'example.com', path: `/${id}/careers/`, kind: 'exclude' },
    ],
    markets: [{ country: 'AU', language: 'en', is_primary: true }],
    sitemaps: [`https://example.com/${id}/sitemap.xml`], pages: [`https://example.com/${id}/about`], respect_robots: true, rate: 2,
    include: [], exclude: ['/tag/'], briefs: 0, created: '2026-12-01T00:00:00Z',
    page_count: 0, read_cost_max: 0, find_status: 'idle', find_error: '', find_problems: [], found_at: null,
    index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false,
  }
}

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
  await expect(section.getByTitle('example.com/au/')).toBeVisible()
  expect(api.sites[0].markets).toEqual([{ country: 'AU', language: 'en', is_primary: true }])
  // The first site is the default whatever is sent, so it never sends true: if another
  // admin's first site landed meanwhile, true would take the default from theirs unasked.
  expect(api.siteCreates.map((b) => b.is_default)).toEqual([false])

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
    page_count: 0, read_cost_max: 0, find_status: 'idle', find_error: '', find_problems: [], found_at: null,
    index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false,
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

test('a viewer opens a site\'s details and sees its home page, sitemap and reading settings', async ({ page, api }) => {
  api.role = 'viewer'
  api.sites = [site('au', 'Example AU', true)]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/briefs')
  await page.locator('aside').getByRole('link', { name: 'Settings', exact: true }).click()
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await section.getByText('Details').click()
  await expect(section.getByText('https://example.com/au/', { exact: true })).toBeVisible()
  await expect(section.getByText('https://example.com/au/sitemap.xml')).toBeVisible()
  await expect(section.getByText('2 pages a second · follows robots.txt')).toBeVisible()
  await expect(section.getByText('/tag/', { exact: true })).toBeVisible()
  await expect(section.getByText('example.com/au/careers/', { exact: true })).toBeVisible()
  await expect(section.getByText('https://example.com/au/about', { exact: true })).toBeVisible()
  expect(api.writes).toEqual([])
})

test('renaming the default site never takes the default back from another site', async ({ page, api }) => {
  api.sites = [site('au', 'Example AU', true), site('us', 'Example US', false)]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await section.getByRole('button', { name: 'Edit Example AU' }).click()
  // Meanwhile another admin makes the US site the default.
  api.sites.forEach((s) => { s.is_default = s.id === 'us' })
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Name').fill('Example Australia')
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.siteEdits.map((b) => b.is_default)).toEqual([false])
  expect(api.sites.find((s) => s.is_default)?.id).toBe('us')
})

test('a site read at a rate between the tenths is still saved when only its name changes', async ({ page, api }) => {
  api.sites = [{ ...site('au', 'Example AU', true), rate: 0.15 }]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await section.getByRole('button', { name: 'Edit Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Name').fill('Example Australia')
  await dialog.getByRole('button', { name: 'Save changes' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.siteEdits.map((b) => b.rate)).toEqual([0.15])
  // The ending found from the page titles is kept: saving sends nothing for it.
  expect(api.siteEdits.map((b) => 'title_suffix' in b)).toEqual([false])
})

test('an owner finds a site\'s pages and sees how many and the most reading them could cost', async ({ page, api }) => {
  api.sites = [site('au', 'Example AU', true)]
  api.pagesFound = 1240
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await expect(section.getByText('Pages not found yet')).toBeVisible()
  await section.getByRole('button', { name: 'Find pages for Example AU' }).click()
  await expect(section.getByText(/1,240 pages found/)).toBeVisible()
  await expect(section.getByText(/costs at most US\$6\.20/)).toBeVisible()
})

test('a viewer sees how many pages a site has but cannot find them', async ({ page, api }) => {
  api.role = 'viewer'
  api.sites = [{ ...site('au', 'Example AU', true), find_status: 'done', page_count: 12, read_cost_max: 0.06, found_at: '2026-12-01T00:00:00Z' }]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await expect(section.getByText(/12 pages found/)).toBeVisible()
  await expect(section.getByRole('button', { name: /Find pages/ })).toHaveCount(0)
})

test('an owner reads a site\'s pages and sees them being read, then what was read and what it cost', async ({ page, api }) => {
  api.sites = [{ ...site('au', 'Example AU', true), find_status: 'done', page_count: 1240, read_cost_max: 6.2, found_at: '2026-12-01T00:00:00Z' }]
  api.readingAs = { index_read: 598, index_failed: 2 }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await section.getByRole('button', { name: 'Read pages of Example AU' }).click()
  await expect(section.getByText('Reading pages… 600 of 1,240')).toBeVisible()
  await expect(section.getByRole('button', { name: 'Read pages of Example AU' })).toBeDisabled()
  await expect(section.getByRole('button', { name: 'Find pages for Example AU' })).toBeDisabled()
  // Kept for the pull request's screenshots.
  await section.screenshot({ path: 'test-results/site-index/reading.png' })
  Object.assign(api.sites[0], {
    index_status: 'done', index_read: 1200, index_failed: 28, index_excluded: 12, index_refused: 3, index_cost: 0.031,
    indexed_at: '2026-12-02T00:00:00Z', title_suffix: ' | Example', index_total: 1240,
  })
  await expect(section.getByText(/1,200 pages read · 28 couldn't be read · 12 left out · cost US\$0\.031 on 2 Dec 2026/)).toBeVisible({ timeout: 8000 })
  const help = section.getByRole('link', { name: 'Let OpenOptimize read your site' })
  await expect(help).toHaveAttribute('href', 'https://docs.openoptimize.io/read-your-site/')
  await expect(section.getByText('The site turned away 3 pages.')).toBeVisible()
  await section.screenshot({ path: 'test-results/site-index/read.png' })
  expect(api.siteReads).toEqual(['/sites/au/read-pages'])
})

test('reading a site\'s pages asks first when it could go over the monthly budget', async ({ page, api }) => {
  api.sites = [{ ...site('au', 'Example AU', true), find_status: 'done', page_count: 1240, read_cost_max: 6.2, found_at: '2026-12-01T00:00:00Z' }]
  api.readOverBudget = true
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await section.getByRole('button', { name: 'Read pages of Example AU' }).click()
  const ask = page.getByRole('dialog')
  await expect(ask.getByText('This could go over the monthly budget')).toBeVisible()
  await ask.getByRole('button', { name: 'Go ahead' }).click()
  await expect(section.getByText(/Reading pages…/)).toBeVisible()
  // The go-ahead names the most it was shown, so a site grown since is asked about again.
  expect(api.siteReads).toEqual(['/sites/au/read-pages', '/sites/au/read-pages?over_budget=true&agreed=6.2'])
})

test('a site with no pages found yet cannot be read, and a viewer cannot read one', async ({ page, api }) => {
  api.sites = [site('au', 'Example AU', true)]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await expect(section.getByRole('button', { name: 'Read pages of Example AU' })).toBeDisabled()
  api.role = 'viewer'
  await page.reload()
  await expect(section.getByRole('heading', { name: 'Sites' })).toBeVisible()
  await expect(section.getByRole('button', { name: /Read pages/ })).toHaveCount(0)
})

test('the title ending is found from the page titles unless an owner sets one', async ({ page, api }) => {
  api.sites = [{ ...site('au', 'Example AU', true), title_suffix: ' | Example' }]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await section.getByRole('button', { name: 'Edit Example AU' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByText('Reading the site').click()
  const ending = dialog.getByLabel('Title ending', { exact: true })
  await expect(ending).toBeDisabled()
  await expect(ending).toHaveValue(' | Example')
  await dialog.getByLabel('Find the title ending from the page titles').uncheck()
  await ending.fill(' – Example Travel')
  await dialog.getByRole('button', { name: 'Save changes' }).click()
  await expect(dialog).toHaveCount(0)
  expect(api.siteEdits.map((b) => b.title_suffix)).toEqual([' – Example Travel'])
})
