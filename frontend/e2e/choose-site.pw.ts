import { BRIEF_ID } from './mock-api.ts'
import type { MockApi } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { draft, GUARDS, HOME, inDraft, LADDERS, open, page_, panel, paragraph, row, set } from './links-site.ts'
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
  api.setOnBrief.site = { id: 's1', name: 'Gutter People', host: 'gutters.example.com.au' }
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
    await expect(panel(page).getByRole('button', { name: 'Change site' })).toBeFocused()
    await expect(panel(page).getByRole('status').first()).toHaveText('This brief is for Roof People.')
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

test('a site chosen again after another tab changed it is loaded again', async ({ page, api }) => {
  sites(api)
  await open(page, 1440)
  await expect(row(page, GUARDS)).toBeVisible()
  // Elsewhere, the brief is given the other site, and then none.
  for (const now of [{ ...none, state: 'unread', site: { id: 's2', name: 'Roof People', home: 'https://roofs.example.com.au' } }, none] as const) {
    api.linkPages = { ...now, targets: [], own: [], skipped: [] }
    await panel(page).getByRole('button', { name: 'Back', exact: true }).click()
    await panel(page).getByRole('button', { name: /^Links: / }).click()
    await expect(row(page, GUARDS)).toHaveCount(0)
    if (now.site) await panel(page).getByRole('button', { name: 'Change site' }).click()
    await page.getByRole('button', change('Gutter People')).click()
    await expect(row(page, GUARDS)).toBeVisible()
  }
  await panel(page).getByRole('button', { name: 'Change site' }).click()
  await page.getByRole('button', change('No site')).press('Enter')
  await expect(panel(page).getByRole('heading', { name: 'Which site is this for?' })).toBeFocused()
})

test('a list that can’t be loaded after the page is set says so', async ({ page, api }) => {
  sites(api)
  await open(page, 1440)
  await row(page, GUARDS).getByRole('button', { name: GUARDS, exact: true }).click()
  api.linkPagesFail = 'Down'
  await row(page, GUARDS).getByRole('button', { name: /^This draft is for this page/ }).click()
  await expect(panel(page).getByRole('alert')).toContainText('That was saved, but this list could not be loaded again.')
  await expect(panel(page).getByRole('status').first()).not.toContainText('no longer suggested')
  api.linkPagesFail = ''
  await panel(page).getByRole('button', { name: 'Try again' }).click()
  await expect(row(page, GUARDS)).toHaveCount(0)
  await expect(panel(page).getByRole('alert')).toHaveCount(0)
  await expect(panel(page).getByRole('status').first()).toHaveText('The list is up to date.')
  await expect(panel(page).locator('.seg [aria-pressed="true"]')).toBeFocused()
})

test('going back to writing while a site’s links load is not undone later', async ({ page, api }) => {
  sites(api)
  set(api, Array.from({ length: 20 }, (_, i) => page_(`/more-${i}`, `Roof ladder ${i}`)))
  api.linkPagesOf.s2 = { ...api.linkPages, site: { id: 's2', name: 'Roof People', home: 'https://roofs.example.com.au' } }
  await open(page, 1440)
  await panel(page).getByRole('button', { name: 'Change site' }).click()
  api.linkPagesDelay = 800
  await page.getByRole('button', change('Roof People')).click()
  await expect(panel(page).getByText('Loading…')).toBeVisible()
  await draft(page).click()
  await expect(panel(page).getByRole('button', { name: 'Change site' })).toBeEnabled()
  const more = panel(page).getByRole('button', { name: /^Show more/ })
  await expect(more.last()).toBeVisible()
  while (await more.count()) {
    await more.last().focus()
    await page.keyboard.press('Enter')
    await page.waitForTimeout(100)
    await expect(panel(page).getByRole('button', { name: 'Change site' })).not.toBeFocused()
  }
})

for (const press of ['This draft is for this page', 'Clear', 'Try again'] as const) {
  test(`going back to writing after ${press} is not undone later`, async ({ page, api }) => {
    sites(api)
    set(api, Array.from({ length: 20 }, (_, i) => page_(`/more-${i}`, `Roof ladder ${i}`)))
    await open(page, 1440)
    const own = async () => {
      await row(page, GUARDS).getByRole('button', { name: GUARDS, exact: true }).click()
      await row(page, GUARDS).getByRole('button', { name: /^This draft is for this page/ }).click()
    }
    if (press === 'This draft is for this page') {
      api.linkPagesDelay = 600
      await own()
    } else {
      if (press === 'Try again') api.linkPagesFail = 'Down'
      await own()
      const button = panel(page).getByRole('button', { name: press === 'Clear' ? /^Clear/ : press })
      await expect(button).toBeVisible()
      Object.assign(api, { linkPagesFail: '', linkPagesDelay: 600 })
      await button.click()
    }
    await draft(page).click()
    await expect(panel(page).getByRole('status').first()).toHaveText(press === 'Clear' ? /^Cleared/ : press === 'Try again' ? /up to date/ : /no longer suggested/)
    const more = panel(page).getByRole('button', { name: /^Show more/ })
    await expect(more.last()).toBeVisible()
    while (await more.count()) {
      const before = await more.count()
      await more.last().focus()
      await page.keyboard.press('Enter')
      await page.waitForTimeout(100)
      // Where the last press took the button away, nothing has focus.
      if ((await more.count()) < before) expect(await page.evaluate(() => document.activeElement === document.body)).toBe(true)
    }
  })
}

for (const press of ['Undo by keyboard', 'Remove', 'Clear in Safari'] as const) {
  test(`a button that stays after ${press} does not bring the writer back later`, async ({ page, api }) => {
    sites(api)
    set(api, Array.from({ length: 20 }, (_, i) => page_(`/more-${i}`, `Roof ladder ${i}`)))
    if (press === 'Remove') api.blocks.splice(1, 0, paragraph('First', `${HOME}/guards`), paragraph('Second', `${HOME}/guards`))
    await open(page, 1440)
    const suggested = panel(page).getByRole('button', { name: /^Suggested/ })
    if (press === 'Undo by keyboard') {
      await suggested.focus()
      await page.keyboard.press('ControlOrMeta+z')
    } else if (press === 'Remove') {
      await panel(page).getByRole('button', { name: /^In draft/ }).click()
      await panel(page).getByRole('button', { name: /^Remove link/ }).first().click()
      await expect(inDraft(page, '/guards')).toHaveCount(1)
      await suggested.click()
    } else {
      await row(page, GUARDS).getByRole('button', { name: GUARDS, exact: true }).click()
      await row(page, GUARDS).getByRole('button', { name: /^This draft is for this page/ }).click()
      const clear = panel(page).getByRole('button', { name: /^Clear/ })
      await expect(clear).toBeVisible()
      // Safari does not focus a button that is clicked: what can have focus around it gets it.
      await clear.evaluate((b) => { document.querySelector<HTMLElement>('main')!.focus(); (b as HTMLElement).click() })
      await expect(clear).toHaveCount(0)
    }
    const more = panel(page).getByRole('button', { name: /^Show more/ })
    await expect(more.last()).toBeVisible()
    while (await more.count()) {
      const before = await more.count()
      await more.last().focus()
      await page.keyboard.press('Enter')
      await page.waitForTimeout(100)
      if ((await more.count()) < before) expect(await page.evaluate(() => document.activeElement === document.body)).toBe(true)
    }
  })
}

test('a read turned down for one site is not said of another', async ({ page, api }) => {
  sites(api)
  Object.assign(api.sites[0]!, { page_count: 40 })
  const unread = (id: string, name: string, home: string) => ({ ...none, state: 'unread' as const, site: { id, name, home }, targets: [], own: [], skipped: [] })
  api.linkPagesOf = { s1: unread('s1', 'Gutter People', HOME) }
  api.linkPages = unread('s2', 'Roof People', 'https://roofs.example.com.au')
  api.readRefused = 'Another site is being read.'
  await open(page, 1440)
  await panel(page).getByRole('button', { name: 'Read 1,200 pages' }).click()
  await panel(page).getByRole('button', { name: 'Change site' }).click()
  await page.getByRole('button', change('Gutter People')).click()
  await expect(panel(page).getByRole('button', { name: 'Read 40 pages' })).toBeEnabled()
  await page.waitForTimeout(1000)
  await expect(panel(page).getByRole('alert')).toHaveCount(0)
})

for (const width of [390, 1440]) {
  test(`at ${width} px a long site name stays in its box on New brief`, async ({ page, api }) => {
    sites(api)
    api.sites[0]!.name = 'The Very Long Name of a Gutter and Roofing Company of Greater Western Australia'
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/briefs/new')
    const field = (await page.getByRole('combobox', { name: 'Site' }).boundingBox())!
    const box = (await page.locator('.box').first().boundingBox())!
    expect(field.x + field.width).toBeLessThan(box.x + box.width)
    await expectNoPageOverflow(page)
  })
}

test('a change that is refused is said, and nothing moves', async ({ page, api }) => {
  sites(api)
  await open(page, 1440)
  api.siteRefused = 'That site no longer exists. Try again, or choose another.'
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
