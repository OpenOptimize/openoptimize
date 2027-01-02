import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import type { MockApi } from './mock-api.ts'
import { fill, numbers, row, SCREEN, table } from './search-console-data.ts'

// Page groups and keyword groups (decision 0164). Every name and figure is made up.

const filter = (on: string, ...values: string[]) => JSON.stringify([{ on, operator: 'contains', value: values[0], to: '' }])

function groups(api: MockApi) {
  fill(api)
  const own = { can_change: true, added: [], removed: [] }
  api.siteGroups = [
    { id: 'g1', kind: 'page', name: 'Gutter guides', priority: true, rules: filter('address', '/guides/'), ...own },
    { id: 'g2', kind: 'page', name: 'Shop', priority: false, rules: filter('address', '/shop/'), ...own },
    { id: 'g3', kind: 'page', name: 'Spring work', priority: false, rules: filter('address', 'spring'), ...own },
    { id: 'q1', kind: 'query', name: 'Cleaning', priority: false, rules: filter('query', 'clean'), ...own },
  ]
  api.groupFigures = {
    page: {
      search: SCREEN.search, missing: 0, missing_before: 0, rows: [
        { id: 'g1', count: 42, now: numbers(820, 21000, 6.4), before: numbers(640, 19000, 7.2), problem: '' },
        { id: 'g2', count: 9, now: numbers(95, 4100, 11.3), before: numbers(130, 4300, 10.1), problem: '' },
        { id: 'g3', count: null, now: null, before: null, problem: 'That tag was deleted. Remove the filter that uses it.' },
      ],
    },
    query: { search: SCREEN.search, missing: 2, missing_before: 0, rows: [{ id: 'q1', count: 318, now: numbers(210, 9000, 5), before: null, problem: '' }] },
  }
  api.performanceTables.pages = table('pages', [row('https://www.example.com/guides/one/', 60, 40), row('https://www.example.com/guides/two/', 12, 3)])
  api.groupPreview = { total: 2, rows: [{ name: 'https://www.example.com/tools/ladder/', title: 'Ladders', clicks: 14 }, { name: 'https://www.example.com/tools/', title: 'Tools', clicks: 0 }] }
}

test.beforeEach(({ api }) => groups(api))

for (const width of [390, 1440]) {
  test(`groups are listed with their data and open beside them, at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/groups')
    await expect(page.getByRole('heading', { name: /^Groups/ })).toBeVisible()
    await expect(page.getByText('1 rising and 1 falling by clicks.')).toBeVisible()
    await expect(page.getByText('That tag was deleted.')).toBeVisible()
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Gutter guides' }).click()
    const panel = page.getByRole('complementary', { name: 'Details for Gutter guides' })
    await expect(panel.getByRole('heading', { name: 'Rising' })).toBeVisible()
    await expect(panel.getByRole('link', { name: 'guides/one' }).first()).toBeVisible()
    const only = [{ on: 'page_group', operator: 'is', value: 'g1', to: '' }]
    expect(JSON.parse(api.performanceAsked.at(-1)!.filters!)).toEqual(only)
    await expectNoPageOverflow(page)
    // The same group, as a filter on another screen.
    await panel.getByRole('link', { name: 'See in Search Console' }).click()
    await expect(page.getByRole('list', { name: 'Filters in use' })).toContainText('Page group: Gutter guides')
    await expectNoPageOverflow(page)
  })

  test(`a group is made with what it finds shown first, at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/groups')
    await page.getByRole('button', { name: 'New group' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('button', { name: 'Save' })).toBeDisabled()
    await dialog.getByLabel('Name', { exact: true }).fill('Tools')
    await dialog.getByRole('button', { name: 'Add rule', exact: true }).click()
    await dialog.getByRole('textbox', { name: 'Value' }).fill('/tools/')
    await dialog.getByLabel('Always leave out').fill('/tools/old/')
    await dialog.getByLabel('Priority').check()
    await expect(dialog.getByText('Finds 2 pages.')).toBeVisible()
    await expectNoPageOverflow(page)
    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(dialog).toBeHidden()
    expect(api.siteGroups.at(-1)).toMatchObject({ kind: 'page', name: 'Tools', priority: true, removed: ['/tools/old/'] })
    await expect(page.getByRole('button', { name: 'Tools' })).toBeVisible()
  })
}

test('rules are added and taken away without saving, and none is dropped quietly', async ({ page, api }) => {
  await page.goto('/sites/s1/groups')
  await page.getByRole('button', { name: 'Shop' }).click()
  const asked = api.performanceAsked.length
  await page.getByRole('complementary').getByRole('button', { name: 'Edit' }).click()
  const dialog = page.getByRole('dialog')
  const save = dialog.getByRole('button', { name: 'Save' })
  await dialog.getByLabel('Always include').fill('/sale/')
  await dialog.getByRole('button', { name: 'Add rule', exact: true }).click()
  await expect(save).toBeDisabled()
  await expect(dialog.getByText('Fill in every rule, or remove it, to save.')).toBeVisible()
  await dialog.getByRole('group', { name: 'Rule 2' }).getByRole('textbox', { name: 'Value' }).fill('/store/')
  await dialog.getByRole('button', { name: 'Add rule group' }).click()
  await dialog.getByRole('group', { name: 'Set 3' }).getByRole('button', { name: 'Remove rule' }).first().click()
  await dialog.getByRole('group', { name: 'Set 3' }).getByRole('button', { name: 'Remove rule' }).click()
  await page.mouse.click(5, 5)
  await expect(dialog.getByRole('group', { name: 'Rule 2' })).toBeVisible()
  expect(JSON.parse(api.siteGroups[1]!.rules)).toHaveLength(1)
  await save.click()
  await expect(dialog).toBeHidden()
  expect(JSON.parse(api.siteGroups[1]!.rules)).toHaveLength(2)
  // The panel beside it asks again.
  await expect.poll(() => api.performanceAsked.length).toBeGreaterThan(asked)
})

test('a group that is not compared has nothing rising beside it either', async ({ page, api }) => {
  const page_ = api.groupFigures.page!
  page_.missing_before = 1
  for (const one of page_.rows) one.before = null
  await page.goto('/sites/s1/groups')
  await expect(page.getByText('Not compared, because 1 day of the dates before is missing.')).toBeVisible()
  await page.getByRole('button', { name: 'Shop' }).click()
  await expect(page.getByRole('complementary').getByRole('link', { name: 'See its pages' })).toBeVisible()
  await expect(page.getByRole('complementary').getByRole('img').first()).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Rising' })).toHaveCount(0)
})

test('a group is edited, and deleted only when pressed twice', async ({ page, api }) => {
  await page.goto('/sites/s1/groups?kind=query')
  await expect(page.getByText('Anonymized queries aren’t counted.')).toBeVisible()
  await expect(page.getByText('2 days of these dates are missing.')).toBeVisible()
  await page.getByRole('button', { name: 'Cleaning' }).click()
  await page.getByRole('button', { name: 'Edit' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('textbox', { name: 'Value' })).toHaveValue('clean')
  await dialog.getByRole('button', { name: 'Delete' }).click()
  expect(api.siteGroups).toHaveLength(4)
  await dialog.getByRole('button', { name: 'Delete this group' }).click()
  await expect(page.getByText('No keyword groups yet')).toBeVisible()
})

test('a filter offers the groups there are, and every priority at once', async ({ page, api }) => {
  await page.goto('/sites/s1/search-console')
  await page.getByRole('button', { name: /^Filters/ }).click()
  await expect(page.getByRole('button', { name: 'Priority searches' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Priority pages' }).click()
  await page.getByRole('button', { name: 'Add filter' }).click()
  const second = page.getByRole('group', { name: 'Filter 2' })
  await second.getByLabel('Filter by').selectOption('Keyword group')
  await expect(second.getByLabel('Value')).toHaveValue('q1')
  await expect(second.getByLabel('Filter by').getByRole('option', { name: 'Brief tag' })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('list', { name: 'Filters in use' }).getByRole('listitem')).toHaveText(['Page group: Any priority', 'Keyword group: Cleaning'])
  await expect.poll(() => JSON.parse(api.performanceAsked.at(-1)!.filters ?? '[]')).toHaveLength(2)
})

for (const width of [390, 1440]) {
  test(`a suggested group is looked at before it is saved, at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 900 })
    api.siteGroups = []
    const rules = JSON.stringify([{ on: 'address', operator: 'starts_with', value: '/tools/', to: '' }])
    api.groupSuggestions = [{ name: 'Tools', rules, count: 14, examples: ['https://www.example.com/tools/ladder/', 'https://www.example.com/tools/scoop/'] }]
    await page.goto('/sites/s1/groups')
    const suggested = page.getByRole('region', { name: 'Suggested groups' })
    await expect(suggested).toContainText('14 pages')
    await expectNoPageOverflow(page)
    await suggested.getByRole('button', { name: 'Preview Tools' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('textbox', { name: 'Value' })).toHaveValue('/tools/')
    await expect(dialog.getByText('Finds 2 pages.')).toBeVisible()
    expect(api.siteGroups).toHaveLength(0)
    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByRole('button', { name: 'Tools' })).toBeVisible()
    await page.getByRole('button', { name: 'Suggestions' }).click()
    await expect(suggested).toContainText('No folders to suggest.')
  })
}

test('a group that opens late never takes over the one being made', async ({ page, api }) => {
  await page.goto('/sites/s1/groups')
  await page.getByRole('button', { name: 'Gutter guides' }).click()
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  await page.route('**/api/sites/s1/groups/g1', async (route) => { await held; await route.fallback() })
  await page.getByRole('complementary').getByRole('button', { name: 'Edit' }).click()
  await page.getByRole('button', { name: 'New group' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Name', { exact: true }).fill('Mine')
  const late = page.waitForResponse('**/api/sites/s1/groups/g1')
  release()
  await late
  await dialog.getByRole('button', { name: 'Add rule', exact: true }).click()
  await dialog.getByRole('textbox', { name: 'Value' }).fill('/mine/')
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(dialog).toBeHidden()
  expect(api.siteGroups).toHaveLength(5)
  expect(api.siteGroups[0]).toMatchObject({ name: 'Gutter guides', rules: filter('address', '/guides/') })
})

test('folders are never offered as keyword groups while those are looked for', async ({ page, api }) => {
  api.siteGroups = []
  api.groupSuggestions = [{ name: 'Tools', rules: '[]', count: 14, examples: [] }]
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  await page.route('**/groups/suggestions?kind=query', async (route) => { await held; await route.fulfill({ json: [] }) })
  await page.goto('/sites/s1/groups')
  const suggested = page.getByRole('region', { name: 'Suggested groups' })
  await expect(suggested).toContainText('14 pages')
  await page.getByRole('button', { name: 'Keyword groups' }).click()
  await expect(suggested).toHaveText('SuggestedLooking…')
  release()
  await expect(suggested).toContainText('No words to suggest.')
})
