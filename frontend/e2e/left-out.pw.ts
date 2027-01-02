import type { Page } from '@playwright/test'
import type { Brief } from '../../packages/scorer/src/index.ts'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Issue #451: the words a brief left out, and why.

const table = (page: Page) => page.getByRole('dialog', { name: 'All terms' })
const names = (page: Page) => table(page).getByRole('rowheader')
const tab = (page: Page) => table(page).getByRole('button', { name: /^Left out/ })

const withDropped = (b: Brief): Brief => ({
  ...b,
  dropped: [
    { term: 'leaf blower', pages: 5, out: 'limit' },
    { term: 'gutter vacuum', pages: 4, out: 'piece' },
    { term: 'sydney', pages: 3, out: 'place' },
    ...Array.from({ length: 60 }, (_, i) => ({ term: `ordinary ${i + 1}`, pages: 3, out: 'common' })),
  ],
})
/** The same, with one term the person left out themselves. */
const withOwn = (b: Brief): Brief => ({ ...withDropped(b), terms: b.terms.slice(1), off: [{ ...b.terms[0]!, at: 0 }] })

async function openTable(page: Page, width = 1280, path = `/briefs/${BRIEF_ID}`) {
  await page.setViewportSize({ width, height: 800 })
  await page.goto(path)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await page.locator('.brief-panel').getByRole('button', { name: 'All terms' }).click()
  await expect(table(page)).toBeVisible()
}

for (const width of [1280, 375]) {
  test(`selects several words and adds them in one rebuild, by keyboard at ${width} px`, async ({ page, api }) => {
    api.shapeBrief = withDropped
    await openTable(page, width)
    await tab(page).focus()
    await page.keyboard.press('Enter')
    await expect(names(page)).toHaveCount(63)
    await expect(table(page).getByRole('row', { name: /leaf blower/ })).toContainText('Ranked below the limit')
    const add = table(page).getByRole('button', { name: /^Add/ })
    await expect(add).toBeDisabled()
    await table(page).getByRole('checkbox', { name: 'leaf blower' }).focus()
    await page.keyboard.press('Space')
    await page.keyboard.press('Tab')
    await expect(table(page).getByRole('checkbox', { name: 'gutter vacuum' })).toBeFocused()
    await page.keyboard.press('Space')
    // A search that hides a selection does not lose it.
    await table(page).getByRole('searchbox').fill('place name')
    await expect(names(page)).toHaveText(['sydney'])
    await expect(table(page).getByRole('status')).toHaveText('1 of 63 words, 2 selected')
    await expect(add).toHaveText('Add 2 terms')
    await add.focus()
    await page.keyboard.press('Enter')
    await expect(table(page)).toHaveCount(0)
    expect(api.termsSent).toEqual([{ off: [], added: ['leaf blower', 'gutter vacuum'] }])
  })
}

test('uses a term the person left out again, and keeps focus in the table', async ({ page, api }) => {
  api.shapeBrief = withOwn
  await openTable(page)
  await tab(page).click()
  const own = names(page).first()
  await expect(own).toHaveText('gutter term 1')
  await expect(table(page).getByRole('row', { name: /gutter term 1/ })).toContainText('Excluded by you')
  // It is not one to select: it comes back at once, with no rebuild.
  await expect(table(page).getByRole('checkbox', { name: 'gutter term 1' })).toHaveCount(0)
  await table(page).getByRole('button', { name: 'Use gutter term 1 again' }).click()
  await expect.poll(() => api.termsSent).toEqual([{ off: [], added: [] }])
  await expect(table(page).getByRole('region', { name: 'Words left out' })).toBeFocused()
  await expect(names(page)).toHaveCount(63)
  await table(page).getByRole('button', { name: 'In the brief' }).click()
  await expect(table(page).getByRole('rowheader', { name: 'gutter term 1', exact: true })).toHaveCount(1)
})

test('using the last word again leaves focus on the search box', async ({ page, api }) => {
  api.shapeBrief = (b) => ({ ...withOwn(b), dropped: [] })
  await openTable(page)
  await tab(page).click()
  await table(page).getByRole('button', { name: 'Use gutter term 1 again' }).focus()
  await page.keyboard.press('Enter')
  await expect(table(page).getByRole('status')).toHaveText('0 words')
  await expect(table(page).getByRole('searchbox')).toBeFocused()
})

test('a word too long to be a term is listed with nothing to select', async ({ page, api }) => {
  const long = 'a'.repeat(121)
  api.shapeBrief = (b) => ({ ...b, dropped: [{ term: long, pages: 3, out: 'few' }, { term: 'b'.repeat(120), pages: 3, out: 'few' }] })
  await openTable(page, 375)
  await tab(page).click()
  await expect(table(page).getByRole('checkbox')).toHaveCount(1)
  await expect(table(page).getByRole('row', { name: long })).toContainText('Too long to add')
  await expectNoPageOverflow(page)
})

test('says what went wrong and keeps the selections', async ({ page, api }) => {
  api.shapeBrief = withDropped
  await openTable(page)
  await page.route('**/terms', (route) => route.fulfill({ status: 409, json: { detail: 'Too many briefs are being built.' } }))
  await tab(page).click()
  await table(page).getByRole('checkbox', { name: 'leaf blower' }).check()
  await table(page).getByRole('button', { name: 'Add term' }).click()
  await expect(table(page).getByRole('alert')).toHaveText('Too many briefs are being built.')
  await expect(table(page).getByRole('checkbox', { name: 'leaf blower' })).toBeChecked()
})

test('explains the reasons, and Escape closes that before the table', async ({ page, api }) => {
  api.shapeBrief = withDropped
  await openTable(page, 375)
  await tab(page).click()
  await table(page).getByRole('button', { name: 'About Reason' }).click()
  await expect(page.getByText('Too common in everyday English to be a useful target.')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByText('Too common in everyday English to be a useful target.')).toHaveCount(0)
  await expect(table(page)).toBeVisible()
})

test('an older brief says to rebuild', async ({ page }) => {
  await openTable(page)
  await tab(page).click()
  await expect(table(page).getByText('This brief is from an older version, so excluded words aren’t listed. Rebuild it to see them.')).toBeVisible()
})

test('a view-only share link sees the words and reasons, with nothing to select', async ({ page, api }) => {
  api.shapeBrief = withOwn
  await openTable(page, 1280, `/s/${VIEW_TOKEN}`)
  await tab(page).click()
  await expect(names(page)).toHaveCount(64)
  await expect(table(page).getByRole('checkbox')).toHaveCount(0)
  await expect(table(page).getByRole('button', { name: /^Add|again$/ })).toHaveCount(0)
})

test('at 375 px the words scroll inside their own box', async ({ page, api }) => {
  api.shapeBrief = withOwn
  await openTable(page, 375)
  await tab(page).click()
  const box = page.getByRole('region', { name: 'Words left out' })
  expect(await box.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true)
  expect(await table(page).evaluate((el) => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight)).toBe(true)
  await expectNoPageOverflow(page)
})

test('a checkbox that takes focus comes out from under the pinned head', async ({ page, api }) => {
  api.shapeBrief = withDropped
  await openTable(page, 375)
  await tab(page).click()
  const above = table(page).getByRole('checkbox', { name: 'ordinary 9', exact: true })
  const seen = () => above.evaluate((el) => {
    const { left, top, width } = el.getBoundingClientRect()
    return document.elementFromPoint(left + width / 2, top + 2) === el
  })
  await table(page).getByRole('checkbox', { name: 'ordinary 10', exact: true }).focus()
  // Its row sits at the very top of the box, where the head covers it.
  await above.evaluate((el) => { const box = el.closest('[role=region]')!; box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - 4 })
  expect(await seen()).toBe(false)
  await page.keyboard.press('Shift+Tab')
  await expect(above).toBeFocused()
  await expect.poll(seen).toBe(true)
})
