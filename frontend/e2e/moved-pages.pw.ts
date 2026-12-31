import type { Move } from '../src/lib/types.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import { fill, own } from './search-console-data.ts'

// Pages that moved (decision 0174). Every page is made up.

const flights = { id: 'p1', title: 'Cheap flights to Bali', address: 'https://example.com/au/flights' }
const move = (id: string, old: string, more: Partial<Move> = {}): Move => ({ id, old: `https://example.com/au/${old}`, page: flights, how: 'redirect', day: '2026-11-02', by: '', apart: false, ...more })

test.beforeEach(({ api }) => {
  fill(api)
  api.pageNames = [flights]
  api.moves = [move('m1', 'plane-tickets'), move('m2', 'fly', { how: 'person', by: 'Sam', day: null }), move('m3', 'a-very-long-old-address-about-cheap-plane-tickets-to-bali-in-the-dry-season', { apart: true })]
  api.marks = [{ kind: 'move', id: '2026-11-02', start: '2026-11-02', end: '2026-11-02', title: '12 pages moved', whole_site: false, pages: [], at: null, by: '', brief: null, revision: null, score: null }]
})

for (const width of [1440, 390]) {
  test(`moved pages are listed, taken apart and joined again at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/sites/s1/changes')
    await page.getByRole('link', { name: '12 pages moved' }).click()
    await expect(page.getByText('3 old addresses')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Moved pages' })).toBeInViewport({ ratio: 1 })
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: /^Separate: .*plane-tickets$/ }).click()
    await page.getByRole('button', { name: /^Join again: .*\/plane-tickets$/ }).click()
    await expect(page.getByRole('button', { name: /^Separate: .*plane-tickets$/ })).toBeVisible()
  })
}

test('one page is joined, and a list says which it couldn’t', async ({ page, api }) => {
  api.moves = []
  api.movesRefused = { '/gone': 'The new address isn’t one of this site’s pages' }
  await page.goto('/sites/s1/changes?kind=move')
  await page.getByRole('button', { name: 'Join pages' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Old address').fill('/au/old')
  await dialog.getByLabel('New address').fill('/au/flights')
  await dialog.getByLabel('Day it moved, if you know it').fill('2026-10-01')
  await dialog.getByRole('button', { name: 'Join', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: 'Join pages' }).click()
  await dialog.getByRole('button', { name: 'A list' }).click()
  const list = dialog.getByLabel('Old and new address on each line')
  await list.fill('/a /au/flights\nnonsense')
  await dialog.getByRole('button', { name: 'Join', exact: true }).click()
  await expect(dialog.getByText('Put an old address and a new one on line 2')).toBeVisible()
  await list.fill('/a /au/flights\n/gone /nowhere')
  await dialog.getByRole('button', { name: 'Join', exact: true }).click()
  await expect(dialog.getByText('1 page joined. 1 was not:')).toBeVisible()
  await expect(list).toHaveValue('/gone\t/nowhere')
  expect(api.movesAsked).toEqual([
    { moves: [{ old: '/au/old', new: '/au/flights' }], day: '2026-10-01' },
    { moves: [{ old: '/a', new: '/au/flights' }, { old: '/gone', new: '/nowhere' }] },
  ])
})

test('a page’s panel says where it was, and leads to adding another', async ({ page, api }) => {
  const row = own(1)
  api.moves = [move('m1', 'plane-tickets', { page: row })]
  await page.goto(`/sites/s1/search-console?by=pages&open=${encodeURIComponent(row.address)}`)
  const old = page.getByRole('region', { name: 'Old addresses' })
  await expect(old.getByText('plane-tickets')).toBeVisible()
  await old.getByRole('link', { name: 'Add an old address' }).click()
  await expect(page.getByRole('dialog').getByLabel('New address')).toHaveValue(row.address)
})

test('someone who can’t manage sites only reads them', async ({ page, api }) => {
  api.role = 'member'
  await page.goto('/sites/s1/changes?kind=move')
  await expect(page.getByText('3 old addresses')).toBeVisible()
  await expect(page.getByRole('button', { name: /Separate|Join/ })).toHaveCount(0)
})

test('a long list goes in parts, and says which add no figures', async ({ page, api }) => {
  const sizes: number[] = []
  page.on('request', (r) => { if (r.method() === 'POST' && r.url().endsWith('/moves')) sizes.push((r.postDataJSON() as { moves: unknown[] }).moves.length) })
  await page.goto('/sites/s1/changes?kind=move')
  await page.getByRole('button', { name: 'Join pages' }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'A list' }).click()
  await dialog.getByRole('textbox').first().fill(Array.from({ length: 230 }, (_, i) => `${i < 2 ? 'https://old.example' : ''}/old-${i},301,/new-${i}`).join('\n'))
  await dialog.getByRole('button', { name: 'Join', exact: true }).click()
  await expect(dialog.getByText('2 old addresses are outside what this site covers')).toBeVisible()
  expect(sizes).toEqual([100, 100, 30])
  expect(api.moves.some((m) => m.old.endsWith('/old-229'))).toBe(true)
  await dialog.getByRole('button', { name: 'Close' }).first().click()
  await expect(dialog).toBeHidden()
})
