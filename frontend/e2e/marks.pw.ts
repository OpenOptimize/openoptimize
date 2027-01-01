import type { Mark } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill as fillOpportunities } from './opportunities-data.ts'
import { fill, own } from './search-console-data.ts'

// Marks on charts and the Changes list (decision 0170). Every change is made up.

const page = { id: own(1).id, title: own(1).title, address: own(1).address }
const mark = (id: string, start: string, more: Partial<Mark> = {}): Mark => ({ kind: 'note', id, start, end: start, title: id, whole_site: true, pages: [], at: null, by: 'Sam', brief: null, revision: null, score: null, ...more })

test.beforeEach(({ api }) => {
  fill(api)
  api.pageNames = [page, { id: own(2).id, title: own(2).title, address: own(2).address }]
  api.marks = [
    mark('Updated', '2026-11-20', { kind: 'send', id: 's1', whole_site: false, pages: [page], brief: 'b1', score: 81.4 }),
    mark('New menu', '2026-11-05', { id: 'n1', end: '2026-11-08' }),
  ]
})

const chartOf = (p: import('@playwright/test').Page) => p.getByRole('region', { name: 'Performance' })

test('the chart shows what changed, by keyboard too', async ({ page: p, api }) => {
  await p.goto('/sites/s1/search-console')
  const chart = chartOf(p)
  await expect(chart.locator('[data-mark]')).toHaveCount(2)
  await expect(chart.locator('[data-span="note"]')).toHaveCount(1)
  // The days that may still change are on the chart, so marks are asked for on them.
  expect(api.marksAsked.at(-1)).toEqual({ start: '2026-11-03', end: '2026-12-02' })
  await chart.getByRole('img').focus()
  for (let n = 0; n < 4; n++) await p.keyboard.press('ArrowRight')
  await expect(chart.locator('[aria-live]')).toContainText('. Note 5 Nov to 8 Nov 2026: New menu')
})

test('a kind turned off stays off', async ({ page: p }) => {
  await p.goto('/sites/s1/search-console')
  const chart = chartOf(p)
  await chart.getByRole('button', { name: 'Marks' }).click()
  await p.getByRole('switch', { name: /Notes/ }).click()
  await expect(chart.locator('[data-mark]')).toHaveCount(1)
  await p.reload()
  await expect(chart.locator('[data-mark="send"]')).toHaveCount(1)
  await expect(chart.locator('[data-mark="note"]')).toHaveCount(0)
})

test('two charts on the page show the same', async ({ page: p, api }) => {
  const panel = p.getByRole('complementary', { name: /^Details for/ })
  await p.goto('/sites/s1/search-console?by=pages')
  await p.getByRole('button', { name: page.title }).first().click()
  await expect(panel.getByRole('button', { name: 'Marks' })).toBeVisible()
  const main = chartOf(p)
  await panel.getByRole('button', { name: 'Marks' }).click()
  await p.getByRole('switch', { name: /Notes/ }).click()
  await expect(main.locator('[data-mark="note"]')).toHaveCount(0)
  await p.getByRole('switch', { name: /Notes/ }).click()
  await p.keyboard.press('Escape')
  await expect(main.locator('[data-mark="note"]')).toHaveCount(1)
  await panel.getByRole('button', { name: 'Add note' }).click()
  const form = p.getByRole('dialog', { name: 'Add note' })
  await form.getByLabel('What changed').fill('From the panel')
  await form.getByLabel('First day').fill('2026-11-15')
  await form.getByRole('button', { name: 'Save' }).click()
  await expect(main.locator('[data-mark="note"]')).toHaveCount(2)
  expect(api.marks[0]!.title).toBe('From the panel')
})

test('a chart still shows when its marks don’t load', async ({ page: p, api }) => {
  api.marksFail = true
  await p.goto('/sites/s1/search-console')
  const chart = chartOf(p)
  await expect(chart.locator('[data-line="clicks"]')).toHaveCount(1)
  await chart.getByRole('button', { name: 'Marks' }).click()
  await expect(p.getByText('These didn’t load.')).toBeVisible()
  api.marksFail = false
  await p.getByRole('button', { name: 'Try again' }).click()
  await expect(chart.locator('[data-mark]')).toHaveCount(2)
})

test('a note is written from the day being read', async ({ page: p, api }) => {
  await p.goto('/sites/s1/search-console')
  const chart = chartOf(p)
  await chart.getByRole('img').focus()
  await p.keyboard.press('ArrowRight')
  await p.keyboard.press('Enter')
  const form = p.getByRole('dialog', { name: 'Add note' })
  await expect(form.getByLabel('First day')).toHaveValue('2026-11-03')
  await expect(form.getByLabel('What changed')).toHaveValue('')
  await expect(form.getByLabel('What changed')).toBeFocused()
  await p.keyboard.press('Escape')
  await expect(chart.getByRole('img')).toBeFocused()
  await p.keyboard.press('ArrowRight')
  await p.keyboard.press('Enter')
  await form.getByLabel('What changed').fill('Moved the prices up')
  await form.getByRole('button', { name: 'Some pages' }).click()
  await expect(form.getByRole('button', { name: 'Save' })).toBeDisabled()
  await form.getByLabel('Find pages').fill('part 2')
  await form.getByRole('button', { name: /part 2/ }).click()
  await form.getByRole('button', { name: 'Save' }).click()
  await expect(form).toHaveCount(0)
  await expect(chart.locator('[data-mark="note"]')).toHaveCount(2)
  expect(api.marks[0]).toMatchObject({ title: 'Moved the prices up', start: '2026-11-03', end: '2026-11-03', whole_site: false, pages: [{ id: own(2).id }] })
})

test('a press on the chart starts a note for that day', async ({ page: p, api }) => {
  fillOpportunities(api)
  fill(api)
  api.overviewLayout = { boxes: [{ name: 'each-figure', shown: true }] }
  await p.goto('/sites/s1/overview')
  const chart = p.getByRole('region', { name: 'Clicks', exact: true }).getByRole('img')
  await expect(chart.locator('[data-mark]')).toHaveCount(2)
  await chart.click()
  await expect(p.getByRole('dialog', { name: 'Add note' })).toBeVisible()
})

test('a page’s own charts ask for that page', async ({ page: p, api }) => {
  await p.goto(`/sites/s1/search-console?by=pages&open=${encodeURIComponent(own(1).address)}`)
  await expect.poll(() => api.marksAsked.some((a) => a.page === own(1).id)).toBe(true)
  const panel = p.getByRole('complementary', { name: `Details for ${own(1).title}` })
  await panel.getByRole('button', { name: 'Add note' }).click()
  const form = p.getByRole('dialog', { name: 'Add note' })
  await expect(form.getByRole('list', { name: 'Chosen pages' })).toContainText(own(1).title)
})

for (const width of [390, 1440]) {
  test(`the list of changes at ${width} px`, async ({ page: p }) => {
    await p.setViewportSize({ width, height: 900 })
    await p.goto('/sites/s1/changes')
    await expect(p.getByRole('listitem').filter({ hasText: 'Updated' })).toContainText('Content score 81')
    await expect(p.getByRole('link', { name: 'Updated' })).toHaveAttribute('href', '/briefs/b1')
    await expectNoPageOverflow(p)
  })
}

test('a note is changed and deleted from the list', async ({ page: p, api }) => {
  await p.goto('/sites/s1/changes?kind=note')
  await p.getByRole('button', { name: 'Edit note: New menu' }).click()
  const form = p.getByRole('dialog', { name: 'Edit note' })
  await expect(form.getByLabel('Last day')).toHaveValue('2026-11-08')
  await form.getByLabel('What changed').fill('New main menu')
  await form.getByRole('button', { name: 'Save' }).click()
  await p.getByRole('button', { name: 'Edit note: New main menu' }).click()
  await form.getByRole('button', { name: 'Delete' }).click()
  await form.getByRole('button', { name: 'Delete for good' }).click()
  await expect(p.getByText('None of these yet')).toBeVisible()
  expect(api.marks.map((m) => m.id)).toEqual(['s1'])
})

test('someone who can only read sees the list and writes nothing', async ({ page: p, api }) => {
  api.role = 'viewer'
  await p.goto('/sites/s1/changes')
  await expect(p.getByText('New menu')).toBeVisible()
  await expect(p.getByRole('button', { name: /Add note|Edit note/ })).toHaveCount(0)
})
