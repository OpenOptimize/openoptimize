import { BRIEF_ID } from './mock-api.ts'
import type { MockApi } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { draft, GUARDS, HOME, inDraft, LADDERS, open, panel, row, set } from './links-site.ts'
import type { Site } from '../src/lib/types.ts'

// Issue #73: which site a brief is for, and which of its pages, chosen from the Links view.
const site = (id: string, name: string, home: string, more: Partial<Site> = {}): Site => ({
  id, name, home, is_default: id === 's1', scopes: [], markets: [], sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [], briefs: 0, created: '2026-12-01T00:00:00Z',
  page_count: 0, read_cost_max: 0, find_status: 'done', find_error: '', find_problems: [], found_at: null,
  index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null,
  title_suffix: '', title_suffix_set: false, limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 }, ...more,
})
/** Two sites. The first has the pages the Links tests use, and none of the second's have been read. */
function sites(api: MockApi) {
  set(api)
  api.sites = [site('s1', 'Gutter People', HOME), site('s2', 'Roof People', 'https://roofs.example.com.au', { page_count: 1200, read_cost_max: 6 })]
  api.linkPagesOf = { s1: api.linkPages }
}
const none = { state: 'no_site', site: null, read: 0, related: 0, targets: [], own: [], page: null, skipped: [] } as const
const change = (name: string) => ({ name, exact: true }) as const

for (const width of [390, 1440]) {
  test(`at ${width} px a brief with no site is given one, and changed to another`, async ({ page, api }) => {
    sites(api)
    api.linkPages = { ...none, targets: [], own: [], skipped: [] }
    await open(page, width)
    await expect(panel(page).getByRole('heading', { name: 'Which site is this for?' })).toBeVisible()
    await expectNoPageOverflow(page)
    await panel(page).getByRole('button', change('Gutter People')).click()
    await row(page, GUARDS).getByRole('button', { name: /^Add link/ }).click()
    await expect(inDraft(page, '/guards')).toHaveCount(1)
    await panel(page).getByRole('button', { name: 'Change site' }).click()
    await expect(page.getByRole('button', change('Gutter People'))).toHaveAttribute('aria-pressed', 'true')
    await page.getByRole('button', change('Roof People')).click()
    // The old suggestions go and the link in the draft stays.
    await expect(row(page, GUARDS)).toHaveCount(0)
    await expect(panel(page)).toContainText('Pages not read yet')
    await expect(inDraft(page, '/guards')).toHaveCount(1)
    expect(api.siteChoices).toEqual([{ site: 's1' }, { site: 's2' }])
    await expect(panel(page)).toContainText('Reading them is usually free, and US$6.00 at most.')
    await panel(page).getByRole('button', { name: 'Read 1,200 pages' }).click()
    await expect(panel(page)).toContainText('Reading pages… 0 of 1,200')
    await expectNoPageOverflow(page)
    // Read by the time it is looked at again.
    api.linkPages = { ...api.linkPagesOf.s1!, site: { id: 's2', name: 'Roof People', home: 'https://roofs.example.com.au' } }
    Object.assign(api.sites[1]!, { index_status: 'done', index_read: 1200 })
    await expect(row(page, LADDERS)).toBeVisible()
  })

  test(`at ${width} px the draft’s own page is left out, and can come back`, async ({ page, api }) => {
    sites(api)
    await open(page, width)
    await row(page, GUARDS).getByRole('button', { name: GUARDS, exact: true }).click()
    await row(page, GUARDS).getByRole('button', { name: /^This draft is for this page/ }).click()
    await expect(row(page, GUARDS)).toHaveCount(0)
    await expect(panel(page)).toContainText('This draft is for /guards · Clear')
    await expect(panel(page).locator('[data-row] button').first()).toBeFocused()
    await panel(page).getByRole('button', { name: 'Clear the page this draft is for' }).click()
    await expect(row(page, GUARDS)).toBeVisible()
    await expect(panel(page)).not.toContainText('This draft is for /guards')
    expect(api.siteChoices).toEqual([{ page: `${HOME}/guards` }, { page: null }])
  })

  test(`at ${width} px a new brief is for the default site, another or none`, async ({ page, api }) => {
    sites(api)
    await page.setViewportSize({ width, height: 844 })
    for (const [pick, sent] of [[null, 's1'], ['Roof People', 's2'], ['No site', null]] as const) {
      await page.goto('/briefs/new')
      const field = page.getByRole('combobox', { name: 'Site' })
      await expect(field).toContainText('Gutter People')
      await expectNoPageOverflow(page)
      if (pick) {
        await field.click()
        await page.getByRole('option', { name: pick }).click()
      }
      await page.getByRole('textbox', { name: 'Keyword', exact: true }).fill('gutter guards')
      await page.getByRole('button', { name: /^Build brief/ }).click()
      await expect(page).toHaveURL(new RegExp(BRIEF_ID))
      expect(api.briefsAsked.at(-1)).toMatchObject({ site: sent })
    }
  })
}

test('a change that is refused is said, and nothing moves', async ({ page, api }) => {
  sites(api)
  await open(page, 1440)
  api.siteRefused = 'That site no longer exists. Reload and try again.'
  await panel(page).getByRole('button', { name: 'Change site' }).click()
  await page.getByRole('button', change('Roof People')).click()
  await expect(panel(page).getByRole('alert')).toHaveText(api.siteRefused)
  await expect(row(page, GUARDS)).toBeVisible()
})

for (const role of ['member', 'viewer', 'guest'] as const) {
  test(`a ${role} is asked and offered only what they may do`, async ({ page, api }) => {
    sites(api)
    api.role = role
    const chooses = role === 'member'
    await open(page, 1440)
    await expect(row(page, GUARDS)).toBeVisible()
    await expect(panel(page).getByRole('button', { name: 'Change site' })).toHaveCount(chooses ? 1 : 0)
    await row(page, GUARDS).getByRole('button', { name: GUARDS, exact: true }).click()
    await expect(row(page, GUARDS).getByRole('button', { name: /^This draft is for/ })).toHaveCount(chooses ? 1 : 0)
    // Pages not read: none of these can read them.
    api.linkPages = { ...none, state: 'unread', site: { id: role === 'guest' ? null : 's2', name: 'Roof People', home: 'https://roofs.example.com.au' }, targets: [], own: [], skipped: [] }
    await page.reload()
    await panel(page).getByRole('button', { name: /^Links: / }).click()
    await expect(panel(page)).toContainText('Ask an owner or admin to read them.')
    await expect(panel(page).getByRole('button', { name: /^Read / })).toHaveCount(0)
    // No site: only someone who can choose one has the button.
    api.linkPages = { ...none, targets: [], own: [], skipped: [] }
    await page.reload()
    await expect(draft(page)).toBeVisible()
    await expect(panel(page).getByRole('button', { name: /^Outline: / })).toBeVisible()
    await expect(panel(page).getByRole('button', { name: /^Links: / })).toHaveCount(chooses ? 1 : 0)
  })
}
