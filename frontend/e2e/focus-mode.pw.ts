import type { Page } from '@playwright/test'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { box, expect, expectNoPageOverflow, reachable, test } from './fixtures.ts'

// Focus mode on the editor screen (#271, decision 0064): the frame steps back, the page card fills
// the window, and the bar keeps Leave focus, the keyword, the save state, the score chip and the count.

const WIDTHS = [360, 390, 640, 1366] as const
const HEIGHT = 760
const SHORTCUT = 'ControlOrMeta+Shift+Backslash'
const CHIP = /^Score (\d+|not known yet)\.? ?(of 100\. )?(Open|Close) the brief\.$/

const card = (page: Page) => page.locator('.card.page')
const bar = (page: Page) => card(page).locator('> div').first()
const leave = (page: Page) => page.getByRole('button', { name: /^Leave focus/ })
const focusButton = (page: Page) => page.getByRole('button', { name: 'Focus mode', exact: true })

async function openEditor(page: Page, width: number, path = `/briefs/${BRIEF_ID}`) {
  await page.setViewportSize({ width, height: HEIGHT })
  await page.goto(path)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
}

/** Every element that keyboard focus could reach, outside the page card and the skip link. */
async function focusableOutsideCard(page: Page) {
  return page.evaluate(() => {
    const all = [...document.querySelectorAll<HTMLElement>('a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"]), [contenteditable="true"]')]
    const cardEl = document.querySelector('.card.page')
    return all
      .filter((el) => !el.closest('.card.page') && !el.classList.contains('skip-link') && !el.closest('[inert]'))
      .filter((el) => el.getClientRects().length > 0 && !(el as HTMLButtonElement).disabled)
      .map((el) => el.getAttribute('aria-label') ?? el.textContent?.trim() ?? el.tagName)
      .concat(cardEl ? [] : ['no card'])
  })
}

async function expectFocusMode(page: Page, width: number) {
  // Only the card is drawn: no app bar, menu, breadcrumb or brief panel.
  await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toHaveCount(0)
  await expect(page.getByRole('searchbox').or(page.getByLabel('Search briefs and keywords'))).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Account' })).toHaveCount(0)
  await expect(page.getByRole('navigation', { name: 'Content' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Menu', exact: true })).toHaveCount(0)
  await expect(card(page).getByRole('link', { name: 'Briefs' })).toHaveCount(0)
  await expect(page.getByRole('complementary')).toHaveCount(0)
  // The card floats on the frame with its usual 8 px on every side.
  const c = await box(card(page))
  expect(c.x).toBe(8)
  expect(c.y).toBe(8)
  expect(Math.round(c.x + c.width)).toBe(width - 8)
  expect(Math.round(c.y + c.height)).toBe(HEIGHT - 8)
  await expectNoPageOverflow(page)
  // The slim bar: Leave focus first, the keyword, the save state, the chip, and from 640 px the count.
  expect(await reachable(leave(page))).toBe(true)
  await expect(bar(page).getByText('how to clean gutters', { exact: true })).toBeVisible()
  await expect(bar(page).getByRole('status').filter({ hasText: 'Saved' })).toBeVisible()
  expect(await reachable(bar(page).getByRole('button', { name: CHIP }))).toBe(true)
  const count = bar(page).getByText(/of [\d,]+\+ words/)
  if (width >= 640) await expect(count).toBeVisible()
  else await expect(count).toBeHidden()
  expect(await bar(page).evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  // The tools stay.
  await expect(page.getByRole('toolbar', { name: 'Formatting' })).toBeVisible()
  // The tools row scrolls sideways on a narrow page, as it does outside focus mode.
  for (const name of ['Find and replace', "Show the brief's terms in the draft", /^(Dark|Light) page$/]) {
    const tool = page.getByRole('button', { name })
    await tool.scrollIntoViewIfNeeded()
    expect(await reachable(tool)).toBe(true)
  }
  // Nothing outside the card can take focus.
  expect(await focusableOutsideCard(page)).toEqual([])
}

for (const width of WIDTHS) {
  test(`at ${width} px focus mode leaves only the card, and turning it off puts the screen back`, async ({ page }) => {
    await openEditor(page, width)
    const before = await box(card(page))
    const button = focusButton(page)
    expect(await reachable(button)).toBe(true)
    await expect(button).toHaveAttribute('aria-pressed', 'false')
    await expect(button).toHaveAttribute('title', /Focus mode \((⌘⇧|Ctrl\+Shift\+)\\\)/)
    const briefPanelOpen = width >= 1024

    await button.click()
    await expectFocusMode(page, width)
    // Pressed from the bar, focus goes to the button in its place, and the change is said once.
    await expect(leave(page)).toBeFocused()
    await expect(page.getByTestId('focus-said')).toHaveText('Focus mode on. Press Escape to leave.')

    // Tab never reaches a hidden part: it stays in the card (or the skip link) all the way round.
    for (let i = 0; i < 40; i++) {
      await page.keyboard.press('Tab')
      const inside = await page.evaluate(() => {
        const el = document.activeElement
        return !el || el === document.body || !!el.closest('.card.page') || el.classList.contains('skip-link') || el.id === 'main'
      })
      expect(inside, `Tab ${i + 1} stays in the card`).toBe(true)
    }

    await leave(page).click()
    await expect(focusButton(page)).toBeFocused()
    await expect(page.getByTestId('focus-said')).toHaveText('Focus mode off.')
    await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toBeVisible()
    await expect(page.getByRole('complementary', { name: 'Brief' })).toHaveCount(briefPanelOpen ? 1 : 0)
    expect(await box(card(page))).toEqual(before)
  })

  test(`at ${width} px the chip opens the brief drawer on Brief, with the Properties switch`, async ({ page }) => {
    await openEditor(page, width)
    // The side panel last showed Properties; the chip still opens on Brief.
    await page.evaluate(() => localStorage.setItem('openoptimize.side-panel', 'open'))
    await focusButton(page).click()
    const chip = bar(page).getByRole('button', { name: CHIP })
    await chip.click()
    const drawer = page.getByRole('complementary', { name: 'Brief' })
    await expect(drawer).toBeVisible()
    await expect(chip).toHaveAttribute('aria-expanded', 'true')
    const d = await box(drawer)
    expect(Math.round(d.x + d.width), 'the drawer comes from the right edge').toBe(width)
    const switcher = drawer.getByRole('group', { name: 'Show in the side panel' })
    await expect(switcher.getByRole('button', { name: 'Brief' })).toHaveAttribute('aria-pressed', 'true')
    await switcher.getByRole('button', { name: 'Publishing' }).click()
    await expect(page.getByRole('complementary', { name: 'Publishing' })).toBeVisible()
    await page.getByRole('complementary', { name: 'Publishing' }).getByRole('button', { name: 'Brief', exact: true }).click()
    await expect(drawer).toBeVisible()

    // Escape closes the drawer and leaves focus mode on; so does Hide.
    await drawer.getByRole('button', { name: 'Hide brief' }).focus()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('complementary')).toHaveCount(0)
    await expect(chip).toBeFocused()
    await expect(leave(page)).toBeVisible()
    await chip.click()
    await page.getByRole('button', { name: 'Hide brief' }).click()
    await expect(page.getByRole('complementary')).toHaveCount(0)
    await expect(leave(page)).toBeVisible()
    // Escape typed in the writer's brief, an editor in the drawer, goes back to the scores, then closes it.
    await chip.click()
    await drawer.locator('[data-opens="writer"]').click()
    await page.getByRole('textbox', { name: 'Instructions' }).click()
    await page.keyboard.press('Escape')
    await expect(drawer.locator('[data-opens="writer"]')).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('complementary')).toHaveCount(0)
    await expect(leave(page)).toBeVisible()
    // A click outside closes it too, where the drawer leaves room beside it.
    if (width > 420) {
      await chip.click()
      await page.mouse.click(4, HEIGHT / 2)
      await expect(page.getByRole('complementary')).toHaveCount(0)
      await expect(leave(page)).toBeVisible()
    }
  })

  test(`at ${width} px Escape closes one thing at a time, then leaves focus mode`, async ({ page }) => {
    await openEditor(page, width)
    await focusButton(page).click()
    const toolbar = page.getByRole('toolbar', { name: 'Formatting' })

    // A popover, then find and replace, then focus mode.
    await page.getByRole('button', { name: 'Find and replace' }).click()
    const find = page.getByRole('search', { name: 'Find in draft' })
    await expect(find).toBeVisible()
    const more = toolbar.getByRole('button', { name: 'Table' })
    await more.click()
    const popup = page.getByRole('dialog')
    await expect(popup).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(popup).toHaveCount(0)
    await expect(find).toBeVisible()
    await expect(leave(page)).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(find).toHaveCount(0)
    await expect(leave(page)).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(leave(page)).toHaveCount(0)
    await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toBeVisible()

    // With the drawer open over the page, the drawer goes first, then find, then focus mode: also
    // when focus rests on nothing in particular.
    await focusButton(page).click()
    await page.getByRole('button', { name: 'Find and replace' }).click()
    await bar(page).getByRole('button', { name: CHIP }).click()
    await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())
    await page.keyboard.press('Escape')
    await expect(page.getByRole('complementary')).toHaveCount(0)
    await expect(find).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(find).toHaveCount(0)
    await expect(leave(page)).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(leave(page)).toHaveCount(0)

    // Focus in the find bar with the drawer still open over it: the drawer goes first.
    await focusButton(page).click()
    await page.getByRole('button', { name: 'Find and replace' }).click()
    await bar(page).getByRole('button', { name: CHIP }).click()
    await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
    await find.getByRole('textbox', { name: 'Find' }).focus()
    await page.keyboard.press('Escape')
    await expect(page.getByRole('complementary')).toHaveCount(0)
    await expect(find).toBeVisible()
  })

  test(`at ${width} px the shortcut toggles focus mode, keeps the caret, and the choice survives a reload`, async ({ page }) => {
    await openEditor(page, width)
    const draft = page.getByRole('textbox', { name: 'Draft' })
    await draft.click()
    await page.keyboard.press('End')
    const caret = async () => page.evaluate(() => {
      type View = { state: { selection: { head: number } }; coordsAtPos: (pos: number) => { top: number } }
      const view = (document.querySelector('.ProseMirror[aria-label="Draft"]') as HTMLElement & { editor: { view: View } }).editor.view
      const scroller = view && (document.querySelector('.ProseMirror[aria-label="Draft"]') as HTMLElement).closest('.overflow-y-auto') as HTMLElement
      const head = view.state.selection.head
      const top = view.coordsAtPos(head).top
      const box = scroller.getBoundingClientRect()
      return { head, fromTop: Math.round(top), shown: top >= box.top && top <= box.bottom }
    })
    const at = await caret()

    await page.keyboard.press(SHORTCUT)
    await expect(leave(page)).toBeVisible()
    await expect(draft).toBeFocused()
    const inFocus = await caret()
    expect(inFocus.head).toBe(at.head)
    expect(Math.abs(inFocus.fromTop - at.fromTop), 'the line being written stays put in the window').toBeLessThanOrEqual(2)
    expect(inFocus.shown).toBe(true)
    // Typing still goes to the same place.
    await page.keyboard.type(' Typed in focus.')
    await expect(draft).toContainText('Typed in focus.')

    await page.reload()
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
    // Leave focus is the first thing in the bar.
    await expect(leave(page)).toBeVisible()
    expect(await bar(page).evaluate((el) => (el.querySelector('button, a') as HTMLElement | null)?.textContent)).toMatch(/^Leave focus/)
    await expectFocusMode(page, width)

    // Other screens keep their menu.
    await page.goto('/briefs')
    await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toBeVisible()
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(leave(page)).toBeVisible()

    await page.getByRole('textbox', { name: 'Draft' }).click()
    await page.keyboard.press('End')
    const inside = await caret()
    await page.keyboard.press(SHORTCUT)
    await expect(leave(page)).toHaveCount(0)
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeFocused()
    const out = await caret()
    expect(out.head).toBe(inside.head)
    expect(out.shown, 'the caret is still in sight').toBe(true)
    await expect(page.getByTestId('focus-said')).toHaveText('Focus mode off.')
  })
}

test('at 1366 px a closed brief panel stays closed after focus mode, and an open one open', async ({ page }) => {
  await openEditor(page, 1366)
  await page.getByRole('button', { name: 'Hide brief' }).click()
  await expect(page.getByRole('complementary', { name: 'Brief' })).toHaveCount(0)
  await focusButton(page).click()
  await leave(page).click()
  await expect(page.getByRole('complementary', { name: 'Brief' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Show brief' })).toBeVisible()
})

test('at 1440 px focus mode leaves only the card', async ({ page }) => {
  await openEditor(page, 1440)
  await focusButton(page).click()
  await expectFocusMode(page, 1440)
})

for (const width of [390, 1366]) {
  test(`at ${width} px a view-only share link can use focus mode`, async ({ page }) => {
    await openEditor(page, width, `/s/${VIEW_TOKEN}`)
    await expect(page.getByText('Shared brief', { exact: true })).toBeVisible()
    await focusButton(page).click()
    await expect(page.getByText('Shared brief', { exact: true })).toHaveCount(0)
    await expect(bar(page).getByRole('status').filter({ hasText: 'View only' })).toBeVisible()
    const c = await box(card(page))
    expect([c.x, c.y]).toEqual([8, 8])
    await bar(page).getByRole('button', { name: CHIP }).click()
    await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
    await page.keyboard.press('Escape')
    await page.keyboard.press('Escape')
    await expect(leave(page)).toHaveCount(0)
    await expect(page.getByText('Shared brief', { exact: true })).toBeVisible()
  })
}

for (const width of [360, 640]) {
  test(`at ${width} px the bar stays put when the first score arrives`, async ({ page }) => {
    await openEditor(page, width)
    const chip = bar(page).getByRole('button', { name: /^Score \d\d of/ })
    await expect(chip).toBeVisible()
    const scored = await box(focusButton(page))
    // As it is before there is a score.
    await chip.locator('span').last().evaluate((el) => { el.textContent = '' })
    expect(await box(focusButton(page))).toEqual(scored)
  })
}

test('with reduced motion nothing slides', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openEditor(page, 390)
  await focusButton(page).click()
  await bar(page).getByRole('button', { name: CHIP }).click()
  const moving = await page.evaluate(() => [...document.querySelectorAll('*')].some((el) => {
    const s = getComputedStyle(el)
    return (s.animationName !== 'none' && parseFloat(s.animationDuration) > 0) || parseFloat(s.transitionDuration) > 0
  }))
  expect(moving).toBe(false)
})

test('at 1366 px the side panel shows Properties again after the chip opened the brief in focus mode', async ({ page }) => {
  await openEditor(page, 1366)
  const switcher = page.getByRole('group', { name: 'Show in the side panel' })
  await switcher.getByRole('button', { name: 'Publishing' }).click()
  await expect(page.getByRole('complementary', { name: 'Publishing' })).toBeVisible()
  await focusButton(page).click()
  await bar(page).getByRole('button', { name: CHIP }).click()
  await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
  await page.keyboard.press('Escape')
  await leave(page).click()
  await expect(page.getByRole('complementary', { name: 'Publishing' })).toBeVisible()
})

test('at 1366 px the shortcut from the app bar moves focus to Leave focus, not to nothing', async ({ page }) => {
  await openEditor(page, 1366)
  await page.getByLabel('Search briefs and keywords').focus()
  await page.keyboard.press(SHORTCUT)
  await expect(leave(page)).toBeFocused()
  await page.keyboard.press(SHORTCUT)
  await expect(focusButton(page)).toBeFocused()
})

test('the shortcut does nothing on other screens, and ⌘\\ does not fold the hidden menu', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: HEIGHT })
  await page.goto('/briefs')
  await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toBeVisible()
  await page.keyboard.press(SHORTCUT)
  await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toBeVisible()
  expect(await page.evaluate(() => localStorage.getItem('openoptimize.focus'))).toBeNull()

  await page.goto(`/briefs/${BRIEF_ID}`)
  await focusButton(page).click()
  await page.keyboard.press('ControlOrMeta+Backslash')
  await leave(page).click()
  await expect(page.getByRole('button', { name: 'Collapse menu' })).toBeVisible()
})

for (const width of [390, 1366]) {
  test(`at ${width} px with a view open in the brief, Escape goes back one step before the drawer closes`, async ({ page }) => {
    await openEditor(page, width)
    await focusButton(page).click()
    const chip = bar(page).getByRole('button', { name: CHIP })
    await chip.click()
    const drawer = page.getByRole('complementary', { name: 'Brief' })
    const back = drawer.getByRole('button', { name: 'Back' })

    // Focus resting on nothing in particular.
    await drawer.locator('[data-opens="score"]').click()
    await expect(back).toBeVisible()
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur())
    await page.keyboard.press('Escape')
    await expect(back).toHaveCount(0)
    await expect(drawer).toBeVisible()

    // The caret in the writer's brief, an editor in the drawer.
    await drawer.locator('[data-opens="writer"]').click()
    await expect(back).toBeVisible()
    await drawer.getByRole('textbox', { name: 'Instructions' }).click()
    await page.keyboard.press('Escape')
    await expect(back).toHaveCount(0)
    await expect(drawer).toBeVisible()

    // Focus on the drawer's own header, outside the panel.
    await drawer.locator('[data-opens="score"]').click()
    await expect(back).toBeVisible()
    await drawer.getByRole('button', { name: 'Hide brief' }).focus()
    await page.keyboard.press('Escape')
    await expect(back).toHaveCount(0)
    await expect(drawer).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(drawer).toHaveCount(0)
    await expect(leave(page)).toBeVisible()
  })

  test(`at ${width} px an open list closes before focus mode, and the Esc hint shows where there is room`, async ({ page }) => {
    await openEditor(page, width)
    await focusButton(page).click()
    const hint = leave(page).locator('kbd')
    if (width >= 640) await expect(hint).toBeVisible()
    else await expect(hint).toBeHidden()
    await page.getByRole('combobox', { name: 'Text style' }).click()
    const list = page.getByRole('listbox')
    await expect(list).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(list).toHaveCount(0)
    await expect(leave(page)).toBeVisible()
  })
}

for (const [name, path, frame] of [['a draft', `/briefs/${BRIEF_ID}`, 'a[aria-label="OpenOptimize: briefs"]'], ['a shared link', `/s/${VIEW_TOKEN}`, 'header[data-frame]']] as const) {
  test(`${name} opened in remembered focus mode never shows the frame on the way`, async ({ page }) => {
    await page.addInitScript((selector) => {
      localStorage.setItem('openoptimize.focus', 'open')
      const w = window as Window & { __frameSeen?: boolean }
      // Looked for before each frame is painted: what is there then is what the person sees.
      const look = () => {
        if (document.querySelector(selector)?.getClientRects().length) w.__frameSeen = true
        requestAnimationFrame(look)
      }
      requestAnimationFrame(look)
    }, frame)
    await openEditor(page, 1366, path)
    await expect(leave(page)).toBeVisible()
    expect(await page.evaluate(() => (window as Window & { __frameSeen?: boolean }).__frameSeen ?? false)).toBe(false)
  })
}

test('leaving the editor inside the app puts the frame back', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: HEIGHT })
  await page.goto('/briefs')
  await page.getByRole('link', { name: /how to clean gutters/i }).first().click()
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  await focusButton(page).click()
  await expect(page.locator('html')).toHaveAttribute('data-focus', '')
  await page.goBack()
  await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toBeVisible()
  await expect(page.locator('html')).not.toHaveAttribute('data-focus')
  await expect(page.getByRole('navigation', { name: 'Content' })).toBeVisible()
})

test('Escape held down closes what is open but does not leave focus mode', async ({ page }) => {
  await openEditor(page, 1366)
  await focusButton(page).click()
  await bar(page).getByRole('button', { name: CHIP }).click()
  await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
  await page.keyboard.down('Escape')
  await page.keyboard.down('Escape')
  await page.keyboard.down('Escape')
  await page.keyboard.up('Escape')
  await expect(page.getByRole('complementary')).toHaveCount(0)
  await expect(leave(page)).toBeVisible()
})

test('with a dialog open, the shortcut and Escape are the dialog’s', async ({ page }) => {
  await openEditor(page, 1366)
  await focusButton(page).click()
  await bar(page).getByRole('button', { name: CHIP }).click()
  await page.getByRole('complementary', { name: 'Brief' }).getByRole('button', { name: 'Share' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await page.keyboard.press(SHORTCUT)
  // The dialog hides the rest of the screen from the accessibility tree, so it is looked for as drawn.
  await expect(page.locator('button', { hasText: 'Leave focus' })).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(leave(page)).toHaveCount(1)
})

test('at 390 px outside focus mode, Escape in the writer’s brief goes back, then closes the drawer', async ({ page }) => {
  await openEditor(page, 390)
  await bar(page).getByRole('button', { name: CHIP }).click()
  const drawer = page.getByRole('complementary', { name: 'Brief' })
  await drawer.locator('[data-opens="writer"]').click()
  await drawer.getByRole('textbox', { name: 'Instructions' }).click()
  await page.keyboard.press('Escape')
  await expect(drawer.locator('[data-opens="writer"]')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(drawer).toHaveCount(0)
})

// Focus mode remembered, on a brief with no editor to show (#316): the screen is its usual self.
const remember = (page: Page) => page.addInitScript(() => { localStorage.setItem('openoptimize.focus', 'open') })

async function expectUsualFrame(page: Page) {
  await expect(page.getByRole('link', { name: 'OpenOptimize: briefs' })).toBeVisible()
  await expect(page.locator('html')).not.toHaveAttribute('data-focus')
  await expect(leave(page)).toHaveCount(0)
}

for (const width of [390, 1366]) {
  test(`at ${width} px a building brief keeps the usual screen in remembered focus mode, then opens in it`, async ({ page, api }) => {
    api.building = true
    await remember(page)
    await page.setViewportSize({ width, height: HEIGHT })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByText('Reading the ranking pages…')).toBeVisible()
    await expectUsualFrame(page)
    // The shortcut has no editor to act on, and Escape has nothing to close.
    await page.keyboard.press(SHORTCUT)
    await page.keyboard.press('Escape')
    await expectUsualFrame(page)

    // Built while the person waits: the editor arrives in focus mode, and can be left.
    api.building = false
    await expect(leave(page)).toBeVisible({ timeout: 10_000 })
    await leave(page).click()
    await expectUsualFrame(page)
  })

  test(`at ${width} px a missing brief keeps the usual screen in remembered focus mode`, async ({ page, api }) => {
    api.missing = true
    await remember(page)
    await page.setViewportSize({ width, height: HEIGHT })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByText('That brief does not exist.')).toBeVisible()
    await expectUsualFrame(page)
    await page.keyboard.press(SHORTCUT)
    await expectUsualFrame(page)
    // Not trapped: the way back to the list works.
    await page.getByRole('link', { name: 'OpenOptimize: briefs' }).click()
    await expect(page.getByRole('link', { name: /how to clean gutters/ }).first()).toBeVisible()
  })

  for (const [name, state, text] of [['building', 'building', 'Building the brief'], ['dead', 'missing', 'This link is no longer active.']] as const) {
    test(`at ${width} px a ${name} shared link keeps its header in remembered focus mode`, async ({ page, api }) => {
      api[state] = true
      await remember(page)
      await page.setViewportSize({ width, height: HEIGHT })
      await page.goto(`/s/${VIEW_TOKEN}`)
      await expect(page.getByText(text)).toBeVisible()
      await expect(page.getByText('Shared brief', { exact: true })).toBeVisible()
      await expect(page.locator('html')).not.toHaveAttribute('data-focus')
    })
  }
}

// Safari keeps ⌘⇧\ for its tab overview, so the button must do the whole job on its own, and a press
// the browser never passes on must leave things as they were.
test('focus mode works by button alone, and a shortcut the browser keeps changes nothing', async ({ page }) => {
  // Stands in for a browser that takes the keys: added before the app's own listener, so it hears
  // them first and the app never does.
  await page.addInitScript(() => window.addEventListener('keydown', (e) => { if (e.shiftKey && (e.ctrlKey || e.metaKey)) e.stopImmediatePropagation() }, true))
  await openEditor(page, 1366)
  await page.keyboard.press(SHORTCUT)
  await expect(leave(page)).toHaveCount(0)
  await expect(focusButton(page)).toHaveAttribute('aria-pressed', 'false')
  await focusButton(page).click()
  await expectFocusMode(page, 1366)
  await page.keyboard.press(SHORTCUT)
  await expect(leave(page)).toBeVisible()
  await leave(page).click()
  await expect(focusButton(page)).toBeFocused()
})
