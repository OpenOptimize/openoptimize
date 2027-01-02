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
  // Their More menu only takes the brief away: nothing in it changes anything.
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Copy brief' })).toBeVisible()
  await expect(page.getByRole('button', { name: /Rebuild|Delete/ })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: 'New brief' })).toHaveCount(0)

  const draft = page.getByRole('textbox', { name: 'Draft' })
  await draft.click()
  await page.keyboard.type(' More words.')
  await expect(draft).not.toContainText('More words.')

  const menu = page.locator('aside')
  await expect(menu.getByRole('link', { name: 'Briefs', exact: true })).toBeVisible()
  // How scores work shows them the workspace's split; Settings has nothing they can change (#274).
  await expect(menu.getByRole('link', { name: 'How scores work', exact: true })).toBeVisible()
  for (const name of ['Shared links', 'Settings', 'People', 'API and webhooks']) {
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
  for (const name of ['Shared links', 'How scores work', 'People', 'Settings']) {
    await expect(menu.getByRole('link', { name, exact: true })).toHaveCount(0)
  }
  // Every write names the workspace the tab shows, so the server can refuse one meant for another.
  expect(api.shown.every((w) => w === 'w1')).toBe(true)
  await menu.getByRole('link', { name: 'My briefs', exact: true }).click()
  await expect(page.getByText('No briefs yet. They show here when a team gives you one to write.')).toBeVisible()
})

test("a guest's My briefs lists what they were given, in every organization", async ({ page, api }) => {
  api.role = 'guest'
  api.myBriefs = [
    { id: BRIEF_ID, keyword: 'sourdough starter', title: '', status: 'ready', workspace_id: 'w1', workspace: 'Test workspace', organisation: 'Bakery', updated: '2026-12-01T00:00:00Z' },
    { id: 'b-elsewhere', keyword: 'rye bread', title: '', status: 'ready', workspace_id: 'w2', workspace: 'Client site', organisation: 'Agency', updated: '2026-12-01T00:00:00Z' },
  ]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/my-briefs')
  await expect(page.getByText('sourdough starter')).toBeVisible()
  await expect(page.getByText('rye bread')).toBeVisible()
  await expect(page.getByText('Agency', { exact: false })).toBeVisible()
})

test('an owner gives a brief to a guest from the share dialog, and takes it back', async ({ page, api }) => {
  api.guests = [{ id: 'g1', name: 'Gus Guest', email: 'gus@example.com', assigned: false }]
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Share', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Share with a writer' })
  await dialog.getByRole('checkbox', { name: 'Give this brief to Gus Guest' }).click()
  await expect(dialog.getByRole('checkbox', { name: 'Take this brief from Gus Guest' })).toBeChecked()
  await dialog.getByRole('checkbox', { name: 'Take this brief from Gus Guest' }).click()
  await expect(dialog.getByRole('checkbox', { name: 'Give this brief to Gus Guest' })).not.toBeChecked()
  expect(api.writes).toEqual([`PUT /briefs/${BRIEF_ID}/guests/g1`, `DELETE /briefs/${BRIEF_ID}/guests/g1`])
  expect(api.unhandled).toEqual([])
})

test('an admin can export the workspace but is not offered its deletion', async ({ page, api }) => {
  api.role = 'admin'
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings/workspace')
  await expect(page.getByRole('heading', { name: /Export/ }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete workspace…' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Export workspace' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Exporting…' })).toBeVisible()
  expect(api.writes).toContain('POST /workspace/exports')
  api.role = 'owner'
  await page.reload()
  await expect(page.getByRole('button', { name: 'Delete workspace…' })).toBeVisible()
})

test('the People screen offers all five roles to an owner', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings/people')
  const role = page.getByRole('combobox', { name: 'Role for Person 2' })
  await expect(role.locator('option')).toHaveText(['Owner', 'Admin', 'Member', 'Viewer', 'Guest'])
})

test('a tab stops writing when another tab moves the session, and offers back what it had not saved after the reload', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const draft = page.getByRole('textbox', { name: 'Draft' })
  await draft.click()
  // Another tab moves the session once this one has loaded.
  api.movedTo = 'w2'
  await page.keyboard.press('End')
  await page.keyboard.type(' Kept words.')
  const stopped = page.getByRole('alertdialog')
  await expect(stopped).toContainText('You switched to Other workspace in another tab. Reload to keep working in Test workspace.', { timeout: 5000 })
  const refused = api.writes.length
  // Nothing more is sent from the stopped tab, however long it waits.
  await page.waitForTimeout(6000)
  expect(api.writes.length).toBe(refused)
  expect(api.savedDraft).toBeNull()
  // Moving back fails the first time: the tab stays stopped, and says so.
  api.failSwitches = 1
  await stopped.getByRole('button', { name: 'Reload' }).click()
  await expect(stopped).toContainText('Couldn’t load this. Check your connection and try again.')
  await stopped.getByRole('button', { name: 'Reload' }).click()
  // After the reload the draft is the saved one, and the writing kept in the browser is offered back.
  const offer = page.getByRole('status').filter({ hasText: 'This browser kept writing you had not saved' })
  await expect(offer).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('alertdialog')).toHaveCount(0)
  await expect(page.getByRole('textbox', { name: 'Draft' })).not.toContainText('Kept words.')
  await offer.getByRole('button', { name: 'Put it back' }).click()
  await expect(page.getByRole('textbox', { name: 'Draft' })).toContainText('Kept words.')
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc ?? null), { timeout: 10000 }).toContain('Kept words.')
  await page.reload()
  await expect(page.getByRole('textbox', { name: 'Draft' })).toContainText('Kept words.')
  await expect(page.getByRole('status').filter({ hasText: 'This browser kept writing' })).toHaveCount(0)
})

test('writing put back as the workspace moves again is still kept', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  api.movedTo = 'w2'
  await page.keyboard.press('End')
  await page.keyboard.type(' Kept words.')
  const stopped = page.getByRole('alertdialog')
  await stopped.getByRole('button', { name: 'Reload' }).click({ timeout: 5000 })
  const back = page.getByRole('status').filter({ hasText: 'This browser kept writing' }).getByRole('button', { name: 'Put it back' })
  await expect(back).toBeVisible({ timeout: 10000 })
  api.movedTo = 'w2'
  await back.click()
  await stopped.getByRole('button', { name: 'Reload' }).click({ timeout: 5000 })
  await expect(back).toBeVisible({ timeout: 10000 })
  await back.click()
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc ?? null), { timeout: 10000 }).toContain('Kept words.')
})

test('writing kept by a stopped tab is never put back over a draft saved since', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  api.movedTo = 'w2'
  await page.keyboard.press('End')
  await page.keyboard.type(' Old words.')
  const stopped = page.getByRole('alertdialog')
  await expect(stopped).toBeVisible({ timeout: 5000 })
  // Someone else saves the draft meanwhile.
  api.savedDraft = { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Their newer words.' }] }] }, revision: 7 }
  await stopped.getByRole('button', { name: 'Reload' }).click()
  const offer = page.getByRole('status').filter({ hasText: 'saved since' })
  await expect(offer).toBeVisible({ timeout: 10000 })
  await expect(offer.getByRole('button', { name: 'Put it back' })).toHaveCount(0)
  await expect(offer.getByRole('button', { name: 'Copy it' })).toBeVisible()
  await page.waitForTimeout(2000)
  // Nothing was saved over theirs.
  expect(api.savedDraft?.revision).toBe(7)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toContainText('Their newer words.')
  await offer.getByRole('button', { name: 'Discard it' }).click()
  await page.reload()
  await expect(page.getByRole('textbox', { name: 'Draft' })).toContainText('Their newer words.')
  await expect(page.getByRole('status').filter({ hasText: 'This browser kept writing' })).toHaveCount(0)
})

test('kept writing is no longer offered to put back once the reloaded draft has been saved', async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const draft = page.getByRole('textbox', { name: 'Draft' })
  await draft.click()
  api.movedTo = 'w2'
  await page.keyboard.press('End')
  await page.keyboard.type(' Kept words.')
  const stopped = page.getByRole('alertdialog')
  await expect(stopped).toBeVisible({ timeout: 5000 })
  await stopped.getByRole('button', { name: 'Reload' }).click()
  const offer = page.getByRole('status').filter({ hasText: 'This browser kept writing' })
  await expect(offer.getByRole('button', { name: 'Put it back' })).toBeVisible({ timeout: 10000 })
  // They write and save in the reloaded tab before answering the offer.
  await draft.click()
  await page.keyboard.press('End')
  await page.keyboard.type(' Newer words.')
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc ?? null), { timeout: 10000 }).toContain('Newer words.')
  await expect(offer.getByRole('button', { name: 'Put it back' })).toHaveCount(0)
  await expect(offer.getByRole('button', { name: 'Copy it' })).toBeVisible()
})

test('kept writing can be copied where the browser offers no clipboard API', async ({ page, api }) => {
  // A self-hosted install on plain HTTP has no navigator.clipboard.
  await page.addInitScript(() => Object.defineProperty(Navigator.prototype, 'clipboard', { get: () => undefined }))
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  api.movedTo = 'w2'
  await page.keyboard.press('End')
  await page.keyboard.type(' Old words.')
  const stopped = page.getByRole('alertdialog')
  await expect(stopped).toBeVisible({ timeout: 5000 })
  api.savedDraft = { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Their newer words.' }] }] }, revision: 7 }
  await stopped.getByRole('button', { name: 'Reload' }).click()
  const offer = page.getByRole('status').filter({ hasText: 'saved since' })
  await expect(offer).toBeVisible({ timeout: 10000 })
  await offer.getByRole('button', { name: 'Copy it' }).click()
  await expect(offer.getByRole('button', { name: 'Copied' })).toBeVisible()
})

test('a second stop notice keeps the writer’s brief writing the first one kept', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  // The draft's save is still on its way when the notices come.
  await page.route(`**/api/briefs/${BRIEF_ID}/draft`, (route) => (route.request().method() === 'PUT' ? undefined : route.fallback()))
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' Draft words.')
  await page.waitForRequest((r) => r.method() === 'PUT' && r.url().endsWith(`/briefs/${BRIEF_ID}/draft`))
  await page.getByRole('button', { name: /^Instructions:/ }).click()
  await page.getByRole('region', { name: 'Instructions' }).getByRole('textbox').click()
  await page.keyboard.press('End')
  await page.keyboard.type(' Writer kept.')
  const moved = (upload: boolean) => page.evaluate((detail) => window.dispatchEvent(new CustomEvent('openoptimize:workspace-moved', { detail })), { upload })
  await moved(false)
  // An upload answered after the stop says so again.
  await moved(true)
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await page.reload()
  const offer = page.getByRole('status').filter({ hasText: 'This browser kept writing' })
  await offer.getByRole('button', { name: 'Put it back' }).click({ timeout: 10000 })
  await page.getByRole('button', { name: /^Instructions:/ }).click()
  await expect(page.getByRole('region', { name: 'Instructions' })).toContainText('Writer kept.')
})
