import { BRIEF_ID } from './mock-api.ts'
import { box, DESKTOPS, expect, reachable, test } from './fixtures.ts'

// From 1280 px up the full menu folds to the rail by hand, and stays so in this browser (#272).

const ITEMS = ['Briefs', 'Shared links', 'Scoring', 'People', 'API and webhooks', 'Usage', 'Settings']

for (const size of DESKTOPS) {
  test(`at ${size.width} px the menu collapses and expands by button and shortcut, and is remembered`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
    const menu = page.locator('#menu')
    const card = page.locator('.card.page')
    expect((await box(menu)).width).toBe(232)
    const before = (await box(card)).width

    const collapse = page.getByRole('button', { name: 'Collapse menu' })
    await expect(collapse).toHaveAttribute('aria-expanded', 'true')
    await expect(collapse).toHaveAttribute('title', /^Collapse menu \((⌘|Ctrl\+)\\\)$/)
    await collapse.click()
    await expect.poll(async () => (await box(menu)).width).toBe(56)
    // The writing page gains the menu's width.
    await expect.poll(async () => (await box(card)).width).toBe(before + 176)
    const expand = page.getByRole('button', { name: 'Expand menu' })
    await expect(expand).toHaveAttribute('aria-expanded', 'false')

    // Every item is still there, named for screen readers and as a tooltip.
    for (const name of ITEMS) {
      const link = menu.getByRole('link', { name, exact: true })
      await expect(link).toHaveAttribute('title', name)
      expect(await reachable(link), `${name} can be pressed`).toBe(true)
      expect((await box(link)).width, `${name} is an icon`).toBeLessThanOrEqual(40)
    }
    expect(await reachable(menu.getByRole('button', { name: 'New brief' }))).toBe(true)

    // Remembered after a reload.
    await page.reload()
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
    expect((await box(menu)).width).toBe(56)

    // The shortcut, from inside the draft, expands it and types nothing.
    const draft = page.getByRole('textbox', { name: 'Draft' })
    await draft.click()
    const text = await draft.textContent()
    await page.keyboard.press('ControlOrMeta+Backslash')
    await expect.poll(async () => (await box(menu)).width).toBe(232)
    await expect(draft).toHaveText(text ?? '')
    await page.keyboard.press('ControlOrMeta+Backslash')
    await expect.poll(async () => (await box(menu)).width).toBe(56)

    await expand.click()
    await expect.poll(async () => (await box(menu)).width).toBe(232)
    await page.reload()
    expect((await box(page.locator('#menu'))).width).toBe(232)
  })
}

test('the shortcut works on other screens too', async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
  await page.goto('/briefs')
  const menu = page.locator('#menu')
  await expect(menu.getByRole('link', { name: 'Briefs', exact: true })).toBeVisible()
  await page.keyboard.press('ControlOrMeta+Backslash')
  await expect.poll(async () => (await box(menu)).width).toBe(56)
  await page.goto('/people')
  expect((await box(page.locator('#menu'))).width).toBe(56)
})

test('held down, the shortcut changes the menu once', async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
  await page.goto('/briefs')
  const menu = page.locator('#menu')
  await expect(menu.getByRole('link', { name: 'Briefs', exact: true })).toBeVisible()
  await page.keyboard.down('ControlOrMeta')
  // A first press and one repeat: two changes would leave it as it was.
  await page.keyboard.down('Backslash')
  await page.keyboard.down('Backslash')
  await page.keyboard.up('Backslash')
  await page.keyboard.up('ControlOrMeta')
  await expect.poll(async () => (await box(menu)).width).toBe(56)
})

test('narrowed past 1280 px with the button focused, focus moves to the menu', async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
  await page.goto('/briefs')
  await page.getByRole('button', { name: 'Collapse menu' }).focus()
  await page.setViewportSize({ width: 1100, height: 768 })
  await expect(page.getByRole('button', { name: /^(Collapse|Expand) menu$/ })).toHaveCount(0)
  await expect(page.locator('#menu').getByRole('button', { name: 'New brief' })).toBeFocused()
})

test('below 1280 px nothing changes: no button, and the shortcut does nothing', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  const menu = page.locator('#menu')
  expect((await box(menu)).width).toBe(56)
  await expect(page.getByRole('button', { name: /^(Collapse|Expand) menu$/ })).toHaveCount(0)
  await page.keyboard.press('ControlOrMeta+Backslash')
  // Widened again, the full menu is as it was: the shortcut changed nothing while it was a rail.
  await page.setViewportSize(DESKTOPS[0])
  expect((await box(menu)).width).toBe(232)
  await expect(menu.getByRole('link', { name: 'Settings', exact: true })).toHaveAttribute('title', 'Settings')
})
