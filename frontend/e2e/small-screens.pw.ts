import type { Locator } from '@playwright/test'
import { BRIEF_ID, type MockApi } from './mock-api.ts'
import { box, expect, expectNoPageOverflow, reachable, sidewaysShown, test } from './fixtures.ts'
import { fill } from './opportunities-data.ts'
import { own, fill as fillSearchConsole, SCREEN } from './search-console-data.ts'

// What a small window used to hide or squeeze (decision 0241). 330 px high stands in for a phone with its
// keyboard up; a real keyboard is still to be tried by hand.

const WHEN = '2026-12-01T00:00:00Z'
const KEYBOARD = { width: 390, height: 330 }
const SMALL = [{ width: 390, height: 664 }, { width: 360, height: 640 }, { width: 844, height: 390 }]
const SPAN = (size: { width: number; height: number }) => `${size.width}x${size.height}`

/** How much of the draft can be seen: the window between the bars and the keyboard. */
const room = (draft: Locator) => draft.evaluate((el) => { const s = window.__e2e.shownRect(el); return s.bottom - s.top })
/** The part of `of` that is on screen, top to bottom. */
const shownHeight = (of: Locator) => of.evaluate((el) => {
  const r = el.getBoundingClientRect(), s = window.__e2e.shownRect(el)
  return Math.max(0, Math.min(r.bottom, s.bottom) - Math.max(r.top, s.top))
})

function fillLists(api: MockApi) {
  fill(api)
  const rows = Array.from({ length: 12 }, (_, n) => own(n + 1, { title: `How to look after your gutters, part ${n + 1}` }))
  api.sitePages = { rows, total: 12, all: 12, unread: 0, page: 1, page_size: 50, cost: 0.03, cost_paid: 0.005, scoring: null, search: structuredClone(SCREEN.search) }
  api.automation = {
    tokens: [{ id: 't1', name: 'Publishing pipeline', prefix: 'oo_ab12', created: WHEN, created_by: 'Sam Owner', last_used: null, revoked: null }],
    webhooks: [{ id: 'h1', url: 'https://hooks.example.com/briefs/with/a/long/address', events: ['brief.ready'], created: WHEN, revoked: null, last_delivery: null }],
  }
}

test.beforeEach(({ api }) => fillLists(api))

for (const size of SMALL) {
  test(`the date picker's buttons stay on screen at ${SPAN(size)}`, async ({ page, api }) => {
    fillSearchConsole(api)
    await page.setViewportSize(size)
    await page.goto('/sites/s1/search-console')
    await page.getByRole('button', { name: /^Dates:/ }).click()
    for (const name of ['Cancel', 'Apply']) expect(await reachable(page.getByRole('button', { name, exact: true })), name).toBe(true)
  })
}

test('a button given a phone size is that size on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 664 })
  await page.goto('/sites/s1/opportunities')
  expect((await box(page.getByRole('button', { name: 'Filters' }))).height).toBe(40)
  // And its own size on a desktop.
  await page.setViewportSize({ width: 1440, height: 900 })
  expect((await box(page.getByRole('button', { name: 'Filters' }))).height).toBe(32)
})

test('Score pages is in the More menu only where its button is not', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/sites/s1/pages')
  await expect(page.getByRole('button', { name: 'Score pages' })).toHaveCount(1)
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Find new pages' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Score pages' }).locator('visible=true')).toHaveCount(1)
})

for (const { width, screen, name } of [
  { width: 1440, screen: '/sites/s1/opportunities', name: /^Optimize/ },
  { width: 1440, screen: '/settings/api', name: 'New token' },
  { width: 1440, screen: '/settings/api', name: 'Add webhook' },
  { width: 390, screen: '/settings/api', name: 'New token' },
]) {
  test(`closing the dialog gives the keyboard back to ${name} at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    await page.goto(screen)
    const opener = page.getByRole('button', { name }).locator('visible=true').first()
    await opener.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('dialog')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).toBeHidden()
    await expect(opener).toBeFocused()
  })
}

for (const width of [360, 390, 768]) {
  test(`a brief's score and actions are on screen at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    await page.goto('/briefs')
    const list = page.getByRole('region', { name: 'Briefs' })
    const score = list.locator('[data-col="score"]').locator('visible=true').nth(1)
    const buttons = list.getByRole('button', { name: /^(Rename|Duplicate|Delete)/ })
    await expect(buttons.first()).toBeVisible()
    for (let n = 0; n < 3; n++) expect(await reachable(buttons.nth(n)), `action ${n + 1}`).toBe(true)
    await expect(score).toBeVisible()
    expect(await sidewaysShown(score), 'the score').toBe(true)
    await expectNoPageOverflow(page)
  })
}

for (const width of [390, 768]) {
  test(`tokens, webhooks and people keep their actions on screen at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/settings/api')
    for (const name of [/^Revoke/, /^(Delete|Remove|Turn off|Revoke)/]) {
      const action = page.getByRole('region', { name: name.source.length < 10 ? /token/i : /webhook/i }).getByRole('button', { name }).first()
      await expect(action).toBeAttached()
      // Without Playwright's own scrolling, which would bring a hidden one into view.
      expect(await sidewaysShown(action), String(name)).toBe(true)
    }
    await page.goto('/settings/people')
    const people = page.getByRole('region', { name: 'Workspace people' })
    for (const name of [/^Reset password/, /^Remove/]) {
      const action = people.getByRole('button', { name }).first()
      await expect(action).toBeVisible()
      expect(await sidewaysShown(action), String(name)).toBe(true)
    }
  })
}

for (const screen of ['pages', 'opportunities']) {
  for (const size of SMALL) {
    test(`the head of ${screen} scrolls away and search stays at ${SPAN(size)}`, async ({ page }) => {
      await page.setViewportSize(size)
      await page.goto(`/sites/s1/${screen}`)
      const search = page.getByRole('textbox', { name: 'Search pages' })
      const title = page.locator('h1')
      await expect(search).toBeVisible()
      await page.mouse.move(size.width / 2, size.height - 40)
      for (let n = 0; n < 8; n++) { await page.mouse.wheel(0, 100); await page.waitForTimeout(30) }
      await expect.poll(() => shownHeight(title), 'the title makes room').toBe(0)
      expect(await reachable(search), 'search is still there').toBe(true)
      expect(await reachable(page.getByRole('button', { name: 'Filters' })), 'and Filters').toBe(true)
      await expectNoPageOverflow(page)
    })
  }

  test(`what ${screen} finds shows over the keyboard`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 664 })
    await page.goto(`/sites/s1/${screen}`)
    const search = page.getByRole('textbox', { name: 'Search pages' })
    await search.click()
    await page.setViewportSize(KEYBOARD)
    await page.keyboard.type('gutter')
    await expect(search).toHaveValue('gutter')
    const bottom = (await box(search)).y + (await box(search)).height
    await expect.poll(async () => { const b = await box(search); return b.y + b.height }, 'the field is near the top').toBeLessThan(130)
    expect(bottom).toBeLessThan(KEYBOARD.height)
    // The first result, whole.
    await expect.poll(() => reachable(page.getByRole('button', { name: /part 1/ }).locator('visible=true').first())).toBe(true)
  })
}

test('using Filters leaves a phone where it was in the list', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 664 })
  await page.goto('/sites/s1/pages')
  const card = page.locator('.list-card')
  await expect(page.getByRole('button', { name: /part 1/ }).locator('visible=true').first()).toBeVisible()
  await card.evaluate((el) => el.scrollTo({ top: 900 }))
  const at = await card.evaluate((el) => el.scrollTop)
  expect(at).toBeGreaterThan(600)
  await page.getByRole('button', { name: 'Filters' }).click()
  await page.getByRole('button', { name: 'Add filter' }).click()
  await page.getByRole('dialog').getByRole('textbox').first().click()
  expect(await card.evaluate((el) => el.scrollTop)).toBe(at)
})

test('the next page of a list starts at its top on a phone', async ({ page, api }) => {
  api.sitePages = { ...api.sitePages, total: 120, all: 120 }
  await page.setViewportSize({ width: 390, height: 664 })
  await page.goto('/sites/s1/pages')
  await page.getByRole('button', { name: 'Next page' }).click()
  await expect(page).toHaveURL(/page=2/)
  await expect.poll(() => page.locator('.list-card').evaluate((el) => el.scrollTop)).toBe(0)
})

test('the shortcut to search works while the header is hidden', async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 480 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  const header = page.locator('header[data-frame]')
  await expect(header).toBeHidden()
  await page.keyboard.press('ControlOrMeta+k')
  await expect(header.getByRole('textbox')).toBeFocused()
})

test('there is room to write with the keyboard up, and with Find open', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 664 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const draft = page.getByRole('textbox', { name: 'Draft' })
  await draft.click()
  await page.setViewportSize(KEYBOARD)
  const header = page.locator('header[data-frame]')
  await expect(header).toBeHidden()
  await expect.poll(() => room(draft), 'room to write').toBeGreaterThan(200)

  await page.getByRole('button', { name: 'Find and replace' }).click()
  const find = page.getByRole('search', { name: 'Find in draft' })
  await expect(find.getByRole('textbox', { name: 'Find' })).toBeFocused()
  await expect.poll(() => room(draft), 'room under Find').toBeGreaterThan(160)
  // Replace is a press away, and works.
  await expect(find.getByRole('textbox', { name: 'Replace with' })).toBeHidden()
  await find.getByRole('button', { name: 'Toggle replace' }).click()
  await expect(find.getByRole('textbox', { name: 'Replace with' })).toBeVisible()
  expect(await reachable(find.getByRole('button', { name: 'Close find' }))).toBe(true)

  // Away from the draft, the header is back.
  await page.setViewportSize({ width: 390, height: 664 })
  await expect(header).toBeVisible()
})

const light = (rgb: string) => {
  const [r, g, b] = rgb.match(/[\d.]+/g)!.slice(0, 3).map((v) => { const c = Number(v) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 })
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}
/** As the browser paints it: colors here are written in more than one way. */
const painted = (of: Locator, what: 'color' | 'backgroundColor') => of.evaluate((el, w) => {
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true })!
  c.fillStyle = getComputedStyle(el)[w]
  c.fillRect(0, 0, 1, 1)
  return [...c.getImageData(0, 0, 1, 1).data].join(' ')
}, what)

for (const theme of ['dark', 'light'] as const) {
  test(`the button that deletes a brief can be read in the ${theme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme })
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/briefs')
    await page.getByRole('region', { name: 'Briefs' }).getByRole('button', { name: /^Delete/ }).first().click()
    const button = page.getByRole('dialog').getByRole('button', { name: /^Delete/ })
    const [a, b] = [light(await painted(button, 'color')), light(await painted(button, 'backgroundColor'))]
    expect((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toBeGreaterThanOrEqual(4.5)
  })
}

test('tabs keep to one row, which scrolls sideways', async ({ page, api }) => {
  fillSearchConsole(api)
  await page.setViewportSize({ width: 360, height: 740 })
  await page.goto('/sites/s1/search-console')
  const tabs = page.getByRole('group', { name: 'List' })
  await expect(tabs).toBeVisible()
  const tops = await tabs.getByRole('button').evaluateAll((all) => all.map((el) => Math.round(el.getBoundingClientRect().top)))
  expect(tops.length).toBeGreaterThan(3)
  expect(new Set(tops).size, 'rows').toBe(1)
  // The last is reached with the keyboard.
  const last = tabs.getByRole('button').last()
  await last.focus()
  expect(await sidewaysShown(last)).toBe(true)
  await expectNoPageOverflow(page)
})

test('a long dialog keeps its title and Close in view', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 420 })
  await page.goto('/settings/api')
  await page.getByRole('button', { name: 'Add webhook' }).click()
  const dialog = page.getByRole('dialog')
  // At rest the title's own background is clear of the text under it.
  const [title, description] = [await box(dialog.locator('[data-slot="dialog-title"]')), await box(dialog.locator('[data-slot="dialog-description"]'))]
  expect(title.y + title.height).toBeLessThanOrEqual(description.y + 1)
  await dialog.evaluate((el) => { el.scrollTop = el.scrollHeight })
  expect(await dialog.evaluate((el) => el.scrollTop), 'it scrolls').toBeGreaterThan(0)
  expect(await reachable(dialog.getByRole('heading').first())).toBe(true)
  expect(await reachable(dialog.getByRole('button', { name: 'Close', exact: true }))).toBe(true)
})
