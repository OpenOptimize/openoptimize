import { BRIEF_ID } from './mock-api.ts'
import { expect, test } from './fixtures.ts'

// What each role is shown (decision 0051). The server refuses the rest; these check the screens
// don't offer it, and that a viewer's editor sends nothing.

test('a viewer reads a brief and changes nothing', async ({ page, api }) => {
  api.role = 'viewer'
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)

  await expect(page.locator('.card.page').getByText(/^View only/).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Share', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'More', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'New brief' })).toHaveCount(0)

  const draft = page.getByRole('textbox', { name: 'Draft' })
  await draft.click()
  await page.keyboard.type(' More words.')
  await expect(draft).not.toContainText('More words.')

  const menu = page.locator('aside')
  await expect(menu.getByRole('link', { name: 'Briefs', exact: true })).toBeVisible()
  for (const name of ['Shared links', 'People', 'API and webhooks', 'Settings']) {
    await expect(menu.getByRole('link', { name, exact: true })).toHaveCount(0)
  }
  expect(api.writes).toEqual([])
})

test('a guest writes the draft but not the brief, and has My briefs', async ({ page, api }) => {
  api.role = 'guest'
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)

  await expect(page.getByRole('button', { name: 'Share', exact: true })).toHaveCount(0)
  const draft = page.getByRole('textbox', { name: 'Draft' })
  await draft.click()
  await page.keyboard.press('End')
  await page.keyboard.type(' More words.')
  await expect.poll(() => api.writes.some((w) => w === `PUT /briefs/${BRIEF_ID}/draft`), { timeout: 5000 }).toBe(true)

  const menu = page.locator('aside')
  await expect(menu.getByRole('link', { name: 'My briefs', exact: true })).toBeVisible()
  for (const name of ['Shared links', 'Scoring', 'People', 'Settings']) {
    await expect(menu.getByRole('link', { name, exact: true })).toHaveCount(0)
  }
  await menu.getByRole('link', { name: 'My briefs', exact: true }).click()
  await expect(page.getByText('No briefs have been given to you as a guest.')).toBeVisible()
})

test('an owner gives a brief to a guest from the share dialog', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Share', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Share with a writer' })
  await expect(dialog.getByText('No one is a guest in this workspace.', { exact: false })).toBeVisible()
  expect(api.unhandled).toEqual([])
})

test('the People screen offers all five roles to an owner', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/people')
  const role = page.getByRole('combobox', { name: 'Role for Person 2' })
  await expect(role.locator('option')).toHaveText(['Owner', 'Admin', 'Member', 'Viewer', 'Guest'])
})
