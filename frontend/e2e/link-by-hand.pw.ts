import type { Page } from '@playwright/test'
import { BRIEF_ID, VIEW_TOKEN, type MockApi } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, test } from './fixtures.ts'
import { draft, GUARDS, HOME, open, page_, panel, row, set, spot } from './links-site.ts'

// Issue #73: linking words the writer picked to any page of the site.

/** Selects words in the draft as a writer would: from the keyboard, at the end of their paragraph or before `after` letters. */
async function pick(page: Page, paragraph: string, letters: number, after = 0) {
  const text = draft(page).locator('p', { hasText: paragraph })
  // On its last line: a phone wraps it.
  await text.click({ position: { x: 3, y: (await text.boundingBox())!.height - 4 } })
  await page.keyboard.press(process.platform === 'darwin' ? 'Meta+ArrowRight' : 'End')
  for (let i = 0; i < after; i++) await page.keyboard.press('ArrowLeft')
  for (let i = 0; i < letters; i++) await page.keyboard.press('Shift+ArrowLeft')
}

for (const width of [390, 1440]) {
  test(`at ${width} px words picked in the draft are linked to a page the brief shares nothing with`, async ({ page, api }) => {
    set(api)
    api.linkable = Array.from({ length: 3000 }, (_, i) => ({ address: `${HOME}/area-${i}`, title: `Area ${i}` })).concat({ address: `${HOME}/contact`, title: 'Contact our team' })
    await page.setViewportSize({ width, height: 844 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await pick(page, 'They pay for themselves.', 'themselves'.length, 1)
    if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await panel(page).getByRole('button', { name: /^Links: / }).click()
    await expect(panel(page)).toContainText('Link “themselves” to')
    // The lists make way.
    await expect(row(page, GUARDS).getByRole('button', { name: `Link to ${GUARDS}` })).toBeVisible()
    await expect(panel(page).getByRole('button', { name: /^Suggested/ })).toHaveCount(0)
    await expectControlsUnclipped(panel(page))

    const field = panel(page).getByRole('textbox', { name: 'Find a page' })
    await field.fill('area')
    await expect(spot(page)).toHaveText('themselves')
    await expect(panel(page).getByRole('listitem')).toHaveCount(20)
    await expect(panel(page)).toContainText('There are more.')
    await field.fill('contact team')
    await expect(panel(page).getByRole('listitem')).toHaveCount(1)
    await expectNoPageOverflow(page)
    await panel(page).getByRole('button', { name: 'Link to Contact our team' }).press('Enter')
    await expect(draft(page).locator(`a[href="${HOME}/contact"]`)).toHaveText('themselves')
    await expect(panel(page).getByRole('button', { name: 'In draft 1' })).toBeVisible()
    await expect(panel(page).locator(':focus')).toHaveCount(1)
    await page.keyboard.press('ControlOrMeta+z')
    await expect(draft(page).locator('a')).toHaveCount(0)
  })
}

test('the closest pages come first, and a link already there is changed whole', async ({ page, api }) => {
  set(api)
  api.linkable = [{ address: `${HOME}/roof`, title: 'Roof repairs' }]
  api.blocks.push({ type: 'paragraph', content: [{ type: 'text', text: 'Ask about ' }, { type: 'text', text: 'our roof ladders', marks: [{ type: 'link', attrs: { href: `${HOME}/old` } }] }, { type: 'text', text: '.' }] })
  await open(page, 1440)
  await pick(page, 'Ask about', 'ladders'.length, 1)
  await expect(panel(page)).toContainText('Link “our roof ladders” to')
  await expect(panel(page)).toContainText('Now /old')
  await expect(panel(page).getByRole('listitem').first()).toContainText('Roof ladder hire')
  await panel(page).getByRole('button', { name: 'Change the link to Roof ladder hire' }).click()
  await expect(draft(page).locator('a')).toHaveCount(1)
  await expect(draft(page).locator(`a[href="${HOME}/ladders"]`)).toHaveText('our roof ladders')
  // Said once more, it is not offered again.
  await pick(page, 'Ask about', 'ladders'.length, 1)
  await expect(row(page, 'Roof ladder hire')).toContainText('Linked')
  await panel(page).getByRole('button', { name: 'Clear the selected words' }).click()
  await expect(panel(page).getByRole('button', { name: /^Suggested/ })).toBeVisible()
})

/** A paragraph with a link of the writer's own in it: "Ask about [our roof ladders] today." */
const withLink = (api: MockApi) => api.blocks.push({ type: 'paragraph', content: [{ type: 'text', text: 'Ask about ' }, { type: 'text', text: 'our roof ladders', marks: [{ type: 'link', attrs: { href: `${HOME}/old` } }] }, { type: 'text', text: ' today.' }] })

test('words that touch a link take all of it, and Undo on a row never loses the link that was there', async ({ page, api }) => {
  set(api)
  withLink(api)
  await open(page, 1440)
  // "about our roof", which ends inside the link.
  await pick(page, 'Ask about', 'about our roof'.length, ' ladders today.'.length)
  await expect(panel(page)).toContainText('Link “about our roof ladders” to')
  await expect(panel(page)).toContainText('Replaces the link to /old')
  await panel(page).getByRole('button', { name: 'Change the link to Roof ladder hire' }).click()
  await expect(draft(page).locator('a')).toHaveCount(1)
  await expect(draft(page).locator(`a[href="${HOME}/ladders"]`)).toHaveText('about our roof ladders')
  await expect(row(page, 'Roof ladder hire')).toContainText('Linked')
  await expect(row(page, 'Roof ladder hire').getByRole('button', { name: /^Undo link/ })).toHaveCount(0)
  await page.keyboard.press('ControlOrMeta+z')
  await expect(draft(page).locator(`a[href="${HOME}/old"]`)).toHaveText('our roof ladders')
  // From the panel still, as the words are selected again.
  await page.keyboard.press('ControlOrMeta+Shift+z')
  await expect(draft(page).locator(`a[href="${HOME}/ladders"]`)).toHaveCount(1)
})

test('a link of the writer’s own is not offered to Undo because one was put there before', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  const fit = async () => { await pick(page, 'They pay for themselves.', 'themselves'.length, 1); await expect(panel(page)).toContainText('Link “themselves” to') }
  await fit()
  await panel(page).getByRole('button', { name: 'Link to Roof ladder hire' }).click()
  await page.keyboard.press('ControlOrMeta+z')
  await expect(draft(page).locator('a')).toHaveCount(0)
  await fit()
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await page.getByRole('textbox', { name: 'Page or address' }).fill('https://other.example.org/x')
  await page.getByRole('button', { name: 'Add link', exact: true }).click()
  await expect(draft(page).locator('a')).toHaveCount(1)
  await fit()
  await panel(page).getByRole('button', { name: 'Change the link to Roof ladder hire' }).click()
  await expect(row(page, 'Roof ladder hire')).toContainText('Linked')
  await expect(row(page, 'Roof ladder hire').getByRole('button', { name: /^Undo link/ })).toHaveCount(0)
})

test('a second link to a page leaves Undo on the first', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  await pick(page, 'They pay for themselves.', 'themselves'.length, 1)
  await panel(page).getByRole('button', { name: 'Link to Roof ladder hire' }).click()
  await pick(page, 'Filler paragraph 5', 'scroll'.length, 1)
  await panel(page).getByRole('button', { name: 'Link to Roof ladder hire' }).click()
  await expect(draft(page).locator('a')).toHaveText(['themselves', 'scroll'])
  await row(page, 'Roof ladder hire').getByRole('button', { name: /^Undo link/ }).click()
  await expect(draft(page).locator('a')).toHaveText(['scroll'])
})

test('a plural finds the page named in the singular, ahead of a long list', async ({ page, api }) => {
  set(api, Array.from({ length: 30 }, (_, i) => page_(`/more-${i}`, `Roof ladder ${i}`)))
  api.linkable = [{ address: `${HOME}/box`, title: 'Box hire' }]
  api.blocks.push({ type: 'paragraph', content: [{ type: 'text', text: 'Pack your boxes.' }] })
  await open(page, 1440)
  await pick(page, 'Pack your boxes.', 'boxes'.length, 1)
  await expect(panel(page).getByRole('listitem').first()).toContainText('Box hire')
  await expect(panel(page)).toContainText('Closest pages first.')
})

test('letting go of words goes back to where the lists were', async ({ page, api }) => {
  set(api, Array.from({ length: 30 }, (_, i) => page_(`/more-${i}`, `Roof ladder ${i}`)))
  await open(page, 1440)
  await panel(page).getByRole('button', { name: /^Show more/ }).click()
  const last = panel(page).locator('[data-row]').last()
  await last.scrollIntoViewIfNeeded()
  const before = (await last.boundingBox())!.y
  await pick(page, 'They pay for themselves.', 'themselves'.length, 1)
  await expect(panel(page).getByText('Link “themselves” to')).toBeInViewport()
  await page.keyboard.press('ArrowRight')
  await expect(last).toBeInViewport()
  expect(Math.abs((await last.boundingBox())!.y - before)).toBeLessThan(3)
})

test('pages are listed once they are all known, by any of the words in any form', async ({ page, api }) => {
  set(api)
  api.linkable = [{ address: `${HOME}/pay`, title: 'Themselves' }, { address: `${HOME}/ladders/`, title: 'Roof ladder hire' }]
  api.findDelay = 600
  await open(page, 1440)
  await pick(page, 'They pay for themselves.', 'for themselves.'.length)
  await expect(panel(page)).toContainText('Looking for pages…')
  await expect(panel(page).getByRole('listitem')).toHaveCount(0)
  await expect(panel(page).getByRole('listitem').first()).toContainText('Themselves')
  expect(api.pageSearches).toHaveLength(1)
  await panel(page).getByRole('button', { name: 'Clear the selected words' }).press('Enter')
  await expect(panel(page).getByRole('button', { name: /^Suggested/ })).toBeFocused()
  await panel(page).getByRole('textbox', { name: 'Find a page' }).fill('roof')
  await panel(page).getByRole('button', { name: 'Clear the search' }).press('Enter')
  await expect(panel(page).getByRole('textbox', { name: 'Find a page' })).toBeFocused()
  // No title has the word, and then no answer at all.
  await pick(page, 'Filler paragraph 5', 4, 1)
  await expect(panel(page)).toContainText('No page’s title has these words.')
  api.findFails = true
  await pick(page, 'They pay for themselves.', 'pay for themselves'.length, 1)
  await expect(panel(page).getByRole('alert')).toHaveText('Pages could not be looked up. Try again.')
  await expect(row(page, GUARDS)).toBeVisible()
})

test('words across paragraphs are not one link, and a search alone lists pages', async ({ page, api }) => {
  set(api)
  api.linkable = [{ address: `${HOME}/contact`, title: 'Contact our team' }]
  await open(page, 1440)
  await draft(page).locator('p', { hasText: 'Filler paragraph 2 ' }).click()
  for (let i = 0; i < 3; i++) await page.keyboard.press('Shift+ArrowDown')
  await expect(panel(page).getByRole('button', { name: /^Suggested/ })).toBeVisible()
  await panel(page).getByRole('textbox', { name: 'Find a page' }).fill('contact')
  await expect(row(page, 'Contact our team').getByRole('link')).toHaveAttribute('href', `${HOME}/contact`)
  await expect(row(page, 'Contact our team').getByRole('button')).toHaveCount(0)
  await panel(page).getByRole('textbox', { name: 'Find a page' }).fill('nowhere')
  await expect(panel(page)).toContainText('No page matches “nowhere”.')
})

test('the toolbar’s Link field finds pages by title and still takes an address', async ({ page, api }) => {
  set(api)
  api.linkable = [{ address: `${HOME}/contact`, title: 'Contact our team' }]
  await page.setViewportSize({ width: 1440, height: 844 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await pick(page, 'They pay for themselves.', 'themselves'.length, 1)
  const field = page.getByRole('textbox', { name: 'Page or address' })
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await field.fill('contact')
  await page.getByRole('button', { name: /Contact our team/ }).press('Enter')
  await expect(draft(page).locator(`a[href="${HOME}/contact"]`)).toHaveText('themselves')

  // Its own address is not looked for until it is changed.
  const before = api.pageSearches.length
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await expect(field).toHaveValue(`${HOME}/contact`)
  await field.fill('https://council.example.org/rules')
  await page.getByRole('button', { name: 'Update link' }).click()
  await expect(draft(page).locator('a')).toHaveAttribute('href', 'https://council.example.org/rules')
  expect(api.pageSearches.length).toBe(before)

  // With nothing selected, the page's title is the link.
  await draft(page).locator('p', { hasText: 'Filler paragraph 2 ' }).click()
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await field.fill('team')
  await page.getByRole('button', { name: /Contact our team/ }).click()
  await expect(draft(page).locator(`a[href="${HOME}/contact"]`)).toHaveText('Contact our team')
})

test('someone who can only view has nothing to find', async ({ page, api }) => {
  set(api)
  await open(page, 1440, `/s/${VIEW_TOKEN}`)
  await expect(row(page, GUARDS)).toBeVisible()
  await expect(panel(page).getByRole('textbox')).toHaveCount(0)
  expect(api.pageSearches).toEqual([])
})
