import type { Page } from '@playwright/test'
import type { Brief } from '../../packages/scorer/src/index.ts'
import { withGoogle, withKeywords } from './brief-shapes.ts'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Issue #449: every term in one table, with search, sort and copy.

const panel = (page: Page) => page.locator('.brief-panel')
const opener = (page: Page) => panel(page).getByRole('button', { name: 'All terms' })
const table = (page: Page) => page.getByRole('dialog', { name: 'All terms' })
const names = (page: Page) => table(page).getByRole('rowheader')

/** What a cell sorts by: a group or status by its place, a range by its bottom then its top. */
const WORDS = ['Essential', 'Important', 'Nice to have', 'Long tail', 'Not used', 'Below target', 'In range', 'Over target']
const rank = (text: string) => {
  if (WORDS.includes(text)) return WORDS.indexOf(text)
  const [low, high] = text.split('–').map(Number)
  return low! * 1000 + (high ?? low!)
}

/** Words the draft uses: one below its target, one in it and one over, with the fewest uses in the middle. */
const USED: Record<number, Partial<Brief['terms'][number]>> = {
  4: { term: 'downpipe', variants: ['downpipe', 'drainpipe'] },
  5: { term: 'gutter', variants: ['gutter', 'gutters'], min: 3, max: 5 },
  7: { term: 'work', variants: ['work'], min: 1, max: 4 },
  8: { term: 'the', variants: ['the'], min: 1, max: 1 },
}
/** Terms that differ, so an order can be told from another: no two columns rise and fall together. */
const varied = (b: Brief): Brief => ({
  ...b,
  terms: b.terms.map((t, i) => ({
    ...t, min: 1 + (i % 5), max: 5 + (i % 9), weight: Math.round(30 - i / 4) / 10, usedBy: (i % 3) + 1, uses: [0, 1, 2].map((page) => (page <= i % 3 ? 1 + (i % 7) + page : 0)), inHeadings: i % 2,
    ...USED[i],
  })),
})

async function openTable(page: Page, width = 1280, path = `/briefs/${BRIEF_ID}`) {
  await page.setViewportSize({ width, height: 800 })
  await page.goto(path)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await opener(page).focus()
  await page.keyboard.press('Enter')
  await expect(table(page)).toBeVisible()
}

test('lists every term, target keywords too, and counts the draft’s own uses', async ({ page, api }) => {
  api.shapeBrief = (b) => withKeywords(varied(b), 'gutter guards')
  await openTable(page)
  await expect(names(page)).toHaveCount(82)
  await expect(names(page).filter({ hasText: 'how to clean gutters' })).toHaveCount(1)
  // The draft says "downpipe" once and none of the made-up terms.
  await expect(table(page).getByRole('row', { name: /^downpipe / }).getByRole('cell').nth(6)).toHaveText('1')
  await expect(table(page).getByRole('row', { name: /^gutter term 1 / }).getByRole('cell').nth(6)).toHaveText('0')
})

test('sorts on every column and says which way', async ({ page, api }) => {
  api.shapeBrief = varied
  await openTable(page)
  const heads = table(page).getByRole('columnheader')
  await expect(heads).toHaveCount(9)
  await expect(heads.nth(2)).toHaveAttribute('aria-sort', 'descending')
  for (let i = 0; i < 9; i++) {
    const head = heads.nth(i)
    await head.getByRole('button').click()
    const first = await head.getAttribute('aria-sort')
    expect(first).toMatch(/^(ascending|descending)$/)
    await expect(table(page).locator('[aria-sort]')).toHaveCount(1)
    const other = first === 'ascending' ? 'descending' : 'ascending'
    for (const way of [first, other]) {
      if (way === other) await head.getByRole('button').click()
      await expect(head).toHaveAttribute('aria-sort', way!)
      const rows = await table(page).locator('tbody tr').evaluateAll((trs) => trs.map((r) => [...r.children].map((c) => c.textContent!)))
      // Only the column asked for is in order, so sorting by any other one would fail here.
      const inOrder = rows[0]!.flatMap((_, n) => {
        const shown = rows.map((r) => r[n]!)
        const up = [...shown].sort((a, b) => (n === 0 ? a.localeCompare(b, 'en') : rank(a) - rank(b)))
        return shown.join() === (way === 'ascending' ? up : up.reverse()).join() ? [n] : []
      })
      expect(inOrder, `sorted by column ${i}, ${way}`).toEqual([i])
    }
  }
  await heads.nth(0).getByRole('button').click()
  await expect(names(page).first()).toHaveText('downpipe')
})

test('copies the rows shown, in their order, for a spreadsheet', async ({ page, api, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  api.shapeBrief = varied
  await openTable(page)
  await table(page).getByRole('searchbox').fill('term 1')
  // Twice, for an order the brief is not already in.
  await table(page).getByRole('button', { name: 'Term', exact: true }).click()
  await table(page).getByRole('button', { name: 'Term', exact: true }).click()
  await table(page).getByRole('button', { name: 'Copy' }).click()
  await expect(table(page).getByRole('status')).toHaveText('Copied 11 terms')
  const rows = (await page.evaluate(() => navigator.clipboard.readText())).split('\n').map((r) => r.split('\t'))
  expect(rows[0]).toEqual(['Term', 'Group', 'Weight', 'Pages', 'In headings', 'Usual uses', 'Target', 'Yours', 'Status'])
  expect(rows.slice(1).map((r) => r[0])).toEqual([19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 1].map((n) => `gutter term ${n}`))
  expect(rows.every((r) => r.length === 9)).toBe(true)
})

test('finds a term by another spelling, and says when nothing matches', async ({ page, api }) => {
  api.shapeBrief = varied
  await openTable(page)
  await table(page).getByRole('searchbox').fill('drainpipe')
  await expect(names(page)).toHaveCount(1)
  await expect(names(page)).toContainText('also counts "drainpipe"')
  await table(page).getByRole('searchbox').fill('nothing like it')
  await expect(table(page).getByText('No term matches "nothing like it".')).toBeVisible()
  await expect(table(page).getByRole('button', { name: 'Copy' })).toBeDisabled()
})

for (const width of [1280, 375]) {
  test(`opens a term’s evidence and comes back to its row by keyboard at ${width} px`, async ({ page, api }) => {
    api.shapeBrief = varied
    await openTable(page, width)
    await expect(table(page).getByRole('searchbox')).toBeFocused()
    await page.keyboard.type('gutter term 7')
    const row = table(page).getByRole('button', { name: 'gutter term 7', exact: true })
    await row.focus()
    await page.keyboard.press('Enter')
    await expect(table(page)).toHaveCount(0)
    await expect(panel(page).getByRole('heading', { name: 'gutter term 7' })).toBeVisible()
    await expect(panel(page).getByRole('button', { name: 'Back', exact: true })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(table(page).getByRole('searchbox')).toHaveValue('gutter term 7')
    await expect(row).toBeFocused()
    // Escape closes the table and nothing behind it.
    await page.keyboard.press('Escape')
    await expect(table(page)).toHaveCount(0)
    await expect(opener(page)).toBeFocused()
  })
}

test('at 375 px the table scrolls inside its own box', async ({ page, api }) => {
  api.shapeBrief = varied
  await openTable(page, 375)
  const box = page.getByRole('region', { name: 'Terms table' })
  await box.focus()
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => box.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
  expect(await box.evaluate((el) => el.scrollWidth > el.clientWidth && el.scrollHeight > el.clientHeight)).toBe(true)
  const dialog = (await table(page).boundingBox())!
  expect(dialog.x).toBeGreaterThanOrEqual(0)
  expect(dialog.x + dialog.width).toBeLessThanOrEqual(375)
  expect(await table(page).evaluate((el) => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight)).toBe(true)
  await expectNoPageOverflow(page)
})

test('at 375 px a sort button that takes focus comes out from under the pinned column', async ({ page, api }) => {
  api.shapeBrief = varied
  await openTable(page, 375)
  const box = page.getByRole('region', { name: 'Terms table' })
  const group = table(page).getByRole('button', { name: 'Group' })
  const seen = () => group.evaluate((el) => {
    const { left, right, top, height } = el.getBoundingClientRect()
    return [left + 2, right - 2].every((x) => el.contains(document.elementFromPoint(x, top + height / 2)))
  })
  await box.evaluate((el) => { el.scrollLeft = 90 })
  await table(page).getByRole('button', { name: 'Term', exact: true }).focus()
  expect(await seen()).toBe(false)
  await page.keyboard.press('Tab')
  await expect(group).toBeFocused()
  await expect.poll(seen).toBe(true)
})

test('a view-only share link has the table too', async ({ page, api }) => {
  api.shapeBrief = varied
  await openTable(page, 1280, `/s/${VIEW_TOKEN}`)
  await expect(names(page)).toHaveCount(80)
})

test('the button fits beside the tabs of a brief with Google data', async ({ page, api }) => {
  api.shapeBrief = (b) => withGoogle(b)
  await openTable(page, 375)
  await page.keyboard.press('Escape')
  const filter = panel(page).locator('.brief-filter')
  expect(await filter.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
})
