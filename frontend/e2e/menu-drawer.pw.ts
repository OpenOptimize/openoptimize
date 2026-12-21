import { BRIEF_ID } from './mock-api.ts'
import { box, DESKTOPS, expect, expectNoPageOverflow, PHONES, reachable, TABLET, test } from './fixtures.ts'

// Under 640 px the menu is a drawer opened from the app bar (#269, decision 0025); from 640 px up
// it is the rail, and from 1280 px the full menu, as before.

for (const width of PHONES) {
  test(`at ${width} px the menu is a drawer, not a rail`, async ({ page }) => {
    await page.setViewportSize({ width, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()

    // No rail: the page card starts the frame's 8 px from the left edge.
    await expect(page.getByRole('navigation', { name: 'Content' })).toHaveCount(0)
    expect((await box(page.locator('.card.page'))).x).toBe(8)
    await expectNoPageOverflow(page)

    const menu = page.getByRole('button', { name: 'Menu', exact: true })
    expect(await reachable(menu)).toBe(true)
    const size = await box(menu)
    expect(Math.min(size.width, size.height), 'the Menu button is big enough for a thumb').toBeGreaterThanOrEqual(40)
    await expect(menu).toHaveAttribute('aria-expanded', 'false')

    // Opened by the button, it takes focus and the button says it is open.
    await menu.click()
    const drawer = page.getByRole('complementary', { name: 'Menu' })
    await expect(drawer).toBeVisible()
    await expect(menu).toHaveAttribute('aria-expanded', 'true')
    await expect(drawer.getByRole('button', { name: 'Close menu' })).toBeFocused()
    for (const name of ['New brief', 'Briefs', 'How scores work', 'Settings']) {
      expect(await reachable(drawer.getByRole(name === 'New brief' ? 'button' : 'link', { name, exact: true })), `${name} can be pressed`).toBe(true)
    }
    await expect(drawer.getByText('Workspace', { exact: true })).toBeVisible()
    await expect(drawer.getByText(/^Self-hosted /)).toBeVisible()

    // Escape closes it and hands focus back to the button.
    await page.keyboard.press('Escape')
    await expect(drawer).toHaveCount(0)
    await expect(menu).toBeFocused()
    await expect(menu).toHaveAttribute('aria-expanded', 'false')

    // So does a tap outside it.
    await menu.click()
    await expect(drawer).toBeVisible()
    const edge = await box(drawer)
    await page.mouse.click(edge.x + edge.width + (width - edge.width) / 2, 500)
    await expect(drawer).toHaveCount(0)
    await expect(menu).toBeFocused()

    // And choosing an item, which goes there.
    await menu.click()
    await drawer.getByRole('link', { name: 'Settings', exact: true }).click()
    await expect(page).toHaveURL(/\/settings$/)
    await expect(drawer).toHaveCount(0)
    await expect(menu).toBeFocused()
  })
}

test('the drawer is on every signed-in screen at 390 px, not only the editor', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto('/briefs')
  await expect(page.getByRole('navigation', { name: 'Content' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Menu', exact: true }).click()
  const drawer = page.getByRole('complementary', { name: 'Menu' })
  await expect(drawer.getByRole('link', { name: 'Briefs', exact: true })).toHaveAttribute('aria-current', 'page')
  await drawer.getByRole('button', { name: 'New brief' }).click()
  await expect(page).toHaveURL(/\/briefs\/new$/)
  await expect(drawer).toHaveCount(0)
})

test('a guest finds My briefs in the drawer and none of the workspace screens', async ({ page, api }) => {
  api.role = 'guest'
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto('/my-briefs')
  await page.getByRole('button', { name: 'Menu', exact: true }).click()
  const drawer = page.getByRole('complementary', { name: 'Menu' })
  await expect(drawer.locator('a.nav-item')).toHaveText(['Briefs', 'My briefs'])
  await expect(drawer.getByRole('button', { name: 'New brief' })).toHaveCount(0)
})

test('Escape closes the drawer wherever focus is, and focus is not trapped in it', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto('/briefs')
  const menu = page.getByRole('button', { name: 'Menu', exact: true })
  const drawer = page.getByRole('complementary', { name: 'Menu' })

  // A click on a heading in it leaves focus on nothing in particular.
  await menu.click()
  await drawer.getByText('Workspace', { exact: true }).click()
  await page.keyboard.press('Escape')
  await expect(drawer).toHaveCount(0)
  await expect(menu).toBeFocused()

  // Not a modal: Shift+Tab leaves it for the app bar, and it steps aside so focus can be seen there.
  await menu.click()
  await expect(drawer.getByRole('button', { name: 'Close menu' })).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(drawer).toHaveCount(0)
  const account = page.getByRole('button', { name: 'Account', exact: true })
  await expect(account).toBeFocused()
  expect(await reachable(account)).toBe(true)
})

test('widening the window with focus in the drawer moves focus to the content', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto('/briefs')
  await page.getByRole('button', { name: 'Menu', exact: true }).click()
  await page.keyboard.press('Tab')
  await page.setViewportSize({ width: 800, height: 740 })
  await expect(page.getByRole('complementary', { name: 'Menu' })).toHaveCount(0)
  await expect(page.locator('main')).toBeFocused()
})

test('opening the menu from the keyboard puts the brief drawer away', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
  // The Menu button sits behind the brief's drawer, but a keyboard can still reach it.
  const menu = page.getByRole('button', { name: 'Menu', exact: true })
  await menu.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('complementary', { name: 'Brief' })).toHaveCount(0)
  const drawer = page.getByRole('complementary', { name: 'Menu' })
  expect(await reachable(drawer.getByRole('button', { name: 'Close menu' }))).toBe(true)
  expect(await reachable(drawer.getByRole('link', { name: 'Settings', exact: true }))).toBe(true)
  // Escape hands focus back to a Menu button that can be seen.
  await page.keyboard.press('Escape')
  await expect(drawer).toHaveCount(0)
  await expect(menu).toBeFocused()
  expect(await reachable(menu)).toBe(true)
})

test(`at ${TABLET} px the rail is as before and there is no Menu button`, async ({ page }) => {
  await page.setViewportSize({ width: TABLET, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Menu', exact: true })).toHaveCount(0)
  const rail = page.locator('aside').filter({ has: page.getByRole('navigation', { name: 'Content' }) })
  expect((await box(rail)).width).toBe(56)
  // Icons only: each keeps its name for screen readers and as a tooltip.
  const briefs = rail.getByRole('link', { name: 'Briefs', exact: true })
  await expect(briefs).toHaveAttribute('title', 'Briefs')
  expect((await box(briefs)).width).toBeLessThanOrEqual(40)
})

for (const size of DESKTOPS) {
  test(`at ${size.width} px the full menu is as before and there is no Menu button`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Menu', exact: true })).toHaveCount(0)
    const full = page.locator('aside').filter({ has: page.getByRole('navigation', { name: 'Content' }) })
    expect((await box(full)).width).toBe(232)
    await expect(full.getByText('Content', { exact: true })).toBeVisible()
    await expect(full.getByRole('button', { name: 'New brief' })).toContainText('New brief')
  })
}
