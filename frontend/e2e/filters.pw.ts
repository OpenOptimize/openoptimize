import type { Page } from '@playwright/test'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill } from './search-console-data.ts'

// The filters every screen of a site shares (decision 0160).

test.beforeEach(({ api }) => fill(api))

const open = (page: Page) => page.getByRole('button', { name: /^Filters/ }).click()
const used = (page: Page) => page.getByRole('list', { name: 'Filters in use' })
const filtersOf = (asked: Record<string, string> | undefined) => JSON.parse(asked?.filters ?? '[]')

for (const width of [390, 1440]) {
  test(`any of a group, beside another filter, at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/search-console')
    await open(page)
    await page.getByRole('button', { name: 'Questions' }).click()
    await page.getByRole('button', { name: 'Add group' }).click()
    const group = page.getByRole('group', { name: 'Group 2' })
    await expect(group.getByLabel('Match in this group')).toHaveValue('any')
    const first = group.getByRole('group', { name: 'Condition 1' })
    await first.getByLabel('Filter by').selectOption('Country')
    await expect(first.getByLabel('Value')).toHaveValue('aus')
    const second = group.getByRole('group', { name: 'Condition 2' })
    await second.getByLabel('Condition').selectOption('matches regex')
    await second.getByRole('textbox', { name: 'Value' }).fill('^gutter')
    const wanted = [
      { on: 'query_is', operator: 'is', value: 'question', to: '' },
      { any: [{ on: 'country', operator: 'is', value: 'aus', to: '' }, { on: 'query', operator: 'matches', value: '^gutter', to: '' }] },
    ]
    // The chart and the table are asked the same.
    await expect.poll(() => filtersOf(api.performanceAsked.at(-1))).toEqual(wanted)
    await expect.poll(() => filtersOf(api.tablesAsked.at(-1))).toEqual(wanted)
    await expectNoPageOverflow(page)
    await page.keyboard.press('Escape')
    await expect(used(page).getByRole('listitem')).toHaveText(['Kind of query: Question', 'Country: Australia or Query matches regex ^gutter'])
    await expectNoPageOverflow(page)
    // The link opens the same view.
    await page.reload()
    await expect(used(page).getByRole('listitem')).toHaveCount(2)
    await page.getByRole('button', { name: 'Remove filter: Kind of query: Question' }).click()
    await expect(used(page).getByRole('listitem')).toHaveCount(1)
  })
}

test('a pasted list is one filter, and one too long for the address is kept', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console')
  await open(page)
  await page.getByRole('button', { name: 'Add filter' }).click()
  await page.getByRole('group', { name: 'Filter 1' }).getByLabel('Condition').selectOption('is in a list')
  const list = page.getByLabel('List, one on each line')
  await list.fill('gutter guard\n\n gutter cleaning \ngutter guard')
  await expect(page.getByText('2 in the list')).toBeVisible()
  await expect.poll(() => filtersOf(api.tablesAsked.at(-1))).toEqual([{ on: 'query', operator: 'in', values: ['gutter guard', 'gutter cleaning'] }])
  await list.fill(Array.from({ length: 900 }, (_, n) => `query ${n}`).join('\n'))
  await expect.poll(() => api.tablesAsked.at(-1)?.filters).toBe('kept:kept-1')
  expect(JSON.parse(api.keptFilters['kept-1']!)[0].values).toHaveLength(900)
  await page.reload()
  await expect(used(page)).toHaveText('Query is in a list of 900')
  await open(page)
  await page.getByRole('button', { name: 'Clear all' }).click()
  await expect.poll(() => api.tablesAsked.at(-1)).not.toHaveProperty('filters')
})

test('what filters leave out of the totals is said', async ({ page, api }) => {
  api.performance!.chart!.rare_left_out = true
  await page.goto('/sites/s1/search-console')
  await open(page)
  await page.getByRole('button', { name: 'Top 3' }).click()
  await page.keyboard.press('Escape')
  await expect(page.getByText(/^These totals leave out searches Google anonymizes/)).toBeVisible()
  await expect(page.getByText('Filters on figures change the list, not the chart.')).toBeVisible()
})

test('filters stay on every list, and a kind of search without queries has none on them', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console')
  await open(page)
  await page.getByRole('button', { name: 'Long searches' }).click()
  await page.keyboard.press('Escape')
  await page.getByRole('group', { name: 'List' }).getByRole('button', { name: 'Dates' }).click()
  await expect.poll(() => api.tablesAsked.at(-1)).toMatchObject({ by: 'dates', filters: JSON.stringify([{ on: 'query_words', operator: 'at_least', value: '5', to: '' }]) })
  await page.getByRole('button', { name: 'Search type: Web: text-based' }).click()
  await page.getByRole('button', { name: 'Web: Generative AI' }).click()
  await expect(used(page)).toHaveCount(0)
  await open(page)
  await expect(page.getByRole('button', { name: 'Questions' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Losing clicks' })).toBeVisible()
})

for (const width of [390, 1440]) {
  test(`filters are saved, shared, changed and used again at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    api.savedFilters = [{ id: 'theirs', name: 'Brand pages', filters: '[{"on":"address","operator":"contains","value":"/shop/"}]', shared: true, mine: false, can_change: false }, { id: 'pages', name: 'Only for pages', filters: '[{"on":"step","operator":"is","value":"optimise"}]', shared: true, mine: false, can_change: false }]
    await page.goto('/sites/s1/search-console')
    await open(page)
    const saved = page.getByRole('group', { name: 'Saved filters' })
    // One this screen can't use isn't offered.
    await expect(saved.getByRole('button')).toHaveText(['Brand pages'])
    await saved.getByRole('button', { name: 'Brand pages' }).click()
    await expect.poll(() => filtersOf(api.tablesAsked.at(-1))).toMatchObject([{ on: 'address', value: '/shop/' }])
    await expect(page.getByRole('button', { name: /^Delete / })).toHaveCount(0)
    await page.getByRole('button', { name: 'Questions' }).click()
    await page.getByRole('button', { name: 'Save these filters' }).click()
    await page.getByRole('textbox', { name: 'Name' }).fill('Shop questions')
    await page.getByLabel('Share with the workspace').check()
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(saved.getByRole('button', { name: 'Shop questions' })).toHaveAttribute('aria-pressed', 'true')
    expect(api.savedFilters.at(-1)).toMatchObject({ name: 'Shop questions', shared: true })
    await saved.getByRole('button', { name: 'Shop questions' }).click()
    await expect(used(page)).toHaveCount(0)
    await saved.getByRole('button', { name: 'Shop questions' }).click()
    await page.getByRole('button', { name: 'Top 3' }).click()
    await page.getByRole('button', { name: 'Update Shop questions' }).click()
    await expect.poll(() => JSON.parse(api.savedFilters.at(-1)!.filters)).toHaveLength(3)
    await page.getByRole('button', { name: 'Delete Shop questions' }).click()
    await expect(saved.getByRole('button')).toHaveText(['Brand pages'])
    await expect(used(page).getByRole('listitem')).toHaveCount(3)
  })
}

for (const [name, path] of [['Search Console', 'search-console'], ['Pages', 'pages'], ['Opportunities', 'opportunities']] as const) {
  test(`filters the server turns away can be cleared on ${name}`, async ({ page, api }) => {
    if (name === 'Opportunities') fillOpportunities(api)
    const filters = JSON.stringify([{ on: 'address', operator: 'matches', value: '(gutter' }])
    await page.route(/\/api\/sites\/s1\/(performance|pages|opportunities)\?.*filters=/, (route) => route.fulfill({ status: 400, json: { detail: 'That pattern can’t be read.' } }))
    await page.goto(`/sites/s1/${path}?filters=${encodeURIComponent(filters)}`)
    await expect(page.getByText('That pattern can’t be read.')).toBeVisible()
    await page.getByRole('button', { name: 'Clear filters' }).click()
    await expect(page.getByText('That pattern can’t be read.')).toHaveCount(0)
    await expect(page).not.toHaveURL(/filters=/)
  })
}

test('only what is shown is asked for, and a link followed later is too', async ({ page, api }) => {
  const country = { on: 'country', operator: 'in', values: ['aus', 'nzl'] }
  const old = { on: 'name', operator: 'contains', value: 'guard' }
  await page.goto(`/sites/s1/search-console?filters=${encodeURIComponent(JSON.stringify([country, old]))}`)
  await expect(used(page)).toHaveText('Query contains guard')
  expect(filtersOf(api.tablesAsked.at(-1))).toMatchObject([{ on: 'query', value: 'guard' }])
  await page.getByRole('link', { name: 'Search Console' }).first().click()
  await expect(used(page)).toHaveCount(0)
  await expect.poll(() => api.tablesAsked.at(-1)).not.toHaveProperty('filters')
})

test('filters changed at once don’t outlast a link', async ({ page }) => {
  await page.goto('/sites/s1/search-console')
  await open(page)
  await page.getByRole('button', { name: 'Questions' }).evaluate((button: HTMLElement) => { button.click(); button.click(); button.click() })
  await page.keyboard.press('Escape')
  await page.getByRole('link', { name: 'Search Console' }).first().click()
  await expect(page).not.toHaveURL(/filters=/)
  await expect(used(page)).toHaveCount(0)
})

test('the saved filter pressed is the one changed, and a change to it can be saved after closing the menu', async ({ page, api }) => {
  const same = '[{"on":"address","operator":"contains","value":"/shop/"}]'
  api.savedFilters = [{ id: 'theirs', name: 'A shop', filters: same, shared: true, mine: false, can_change: true }, { id: 'mine', name: 'B shop', filters: same, shared: false, mine: true, can_change: true }]
  await page.goto('/sites/s1/search-console')
  await open(page)
  const saved = page.getByRole('group', { name: 'Saved filters' })
  await saved.getByRole('button', { name: 'B shop' }).click()
  await expect(saved.getByRole('button', { name: 'B shop' })).toHaveAttribute('aria-pressed', 'true')
  await expect(saved.getByRole('button', { name: 'A shop' })).toHaveAttribute('aria-pressed', 'false')
  await page.getByRole('button', { name: 'Questions' }).click()
  await page.keyboard.press('Escape')
  await open(page)
  await page.getByRole('button', { name: 'Update B shop' }).click()
  await page.getByRole('button', { name: 'Delete B shop' }).click()
  await expect.poll(() => api.savedFilters.map((s) => s.id)).toEqual(['theirs'])
})

test('kept filters that don’t load are not used, and can be tried again', async ({ page, api }) => {
  api.keptFilters = { one: '[{"on":"weather","operator":"is","value":"x"},{"on":"query","operator":"contains","value":"gutter"}]' }
  await page.goto('/sites/s1/search-console?filters=kept:one')
  await expect(page.getByRole('alert')).toHaveText('These filters can’t be shown here. None of them are used.')
  await expect.poll(() => api.tablesAsked.at(-1)?.filters).toBeUndefined()
  api.keptFilters.one = '[{"on":"query","operator":"contains","value":"gutter"}]'
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(used(page)).toContainText('gutter')
  await expect.poll(() => api.tablesAsked.at(-1)?.filters).toBe('kept:one')
})

test('leaving while a long filter is kept changes nothing on the next screen', async ({ page, api }) => {
  fillOpportunities(api)
  // Answered the moment the address changes, while the screen left behind is still up.
  await page.addInitScript(() => {
    const [ask, push] = [window.fetch, window.history.pushState]
    let answer: (() => void) | undefined
    window.fetch = (to, how) => String(to).endsWith('/kept-filters')
      ? new Promise((done) => { answer = () => done(Response.json({ id: 'kept-1' })) })
      : ask(to, how)
    window.history.pushState = function (...given) {
      push.apply(this, given)
      if (window.location.pathname.endsWith('/overview')) answer?.()
    }
    Object.assign(window, { asked: () => !!answer })
  })
  await page.goto('/sites/s1/search-console')
  await open(page)
  await page.getByRole('button', { name: 'Add filter' }).click()
  await page.getByRole('combobox').nth(-1).selectOption('in')
  await page.getByRole('textbox', { name: /^List/ }).fill(Array.from({ length: 900 }, (_, n) => `query number ${n}`).join('\n'))
  await page.waitForFunction(() => (window as unknown as { asked: () => boolean }).asked())
  await page.keyboard.press('Escape')
  await page.getByRole('link', { name: 'Overview' }).click()
  await expect(page).toHaveURL(/overview/)
  await page.waitForTimeout(300)
  await expect(page).not.toHaveURL(/filters=/)
})

test('what a list leaves out of the filtered chart is said', async ({ page, api }) => {
  const chart = api.performance!.chart!
  api.performanceTables.countries = { ...api.performanceTables.countries!, counted: chart.counted, clicks: chart.now.clicks - 4 }
  await page.goto(`/sites/s1/search-console?by=countries&filters=${encodeURIComponent('[{"on":"address","operator":"contains","value":"shop"}]')}`)
  await expect(page.getByText(/^Google leaves out of this list 4 of/)).toBeVisible()
})
