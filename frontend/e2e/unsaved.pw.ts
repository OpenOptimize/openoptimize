import type { Page } from '@playwright/test'
import { BRIEF_ID, VIEW_TOKEN, versionOf } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// What was typed is never lost to someone else's save, a dropped connection or an ended link (#76, decision 0130).

const STALE = { status: 409, detail: 'This draft was changed somewhere else. Reload to get the latest.' }
const draft = (page: Page) => page.getByRole('textbox', { name: 'Draft' })
const kept = (page: Page) => page.getByRole('status').filter({ hasText: 'This browser kept writing you had not saved' })
const clash = (page: Page) => page.getByRole('alert').filter({ hasText: 'This draft was changed somewhere else' })

async function type(page: Page, text: string) {
  await draft(page).click()
  await page.keyboard.press('End')
  await page.keyboard.type(text)
}

for (const width of [375, 1366]) {
  test(`at ${width} px a save that loses a clash is kept in History and opened from there`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 768 })
    const now = new Date().toISOString()
    api.versions = [versionOf('mine', new Date(), { labels: [{ what: 'unsaved', by: 'Sam', link: false, at: now }] })]
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(draft(page)).toBeVisible()
    api.refuseSaves = STALE
    await type(page, ' My words.')
    await expect(clash(page)).toContainText('What you typed is in History.', { timeout: 5000 })
    await expectNoPageOverflow(page)
    expect(api.unsaved).toHaveLength(1)
    expect(JSON.stringify(api.unsaved[0]!.doc)).toContain('My words.')
    await clash(page).getByRole('button', { name: 'See what differs' }).click()
    await expect(page.getByTestId('version-page')).toContainText('Sam’s unsaved copy')
    await expect(page.getByRole('button', { name: 'What differs' })).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('button', { name: 'What it changed' })).toHaveCount(0)
    await expect(page.getByTestId('changes-summary')).toContainText('added')
    await page.getByTestId('version-page').getByRole('button', { name: 'Back' }).click()
    await expect(page.getByRole('complementary', { name: 'History' })).toContainText('Sam’s unsaved copy')
    // The server has it, so nothing is asked on the way out and nothing is offered back.
    api.refuseSaves = null
    await page.reload()
    await expect(draft(page)).toBeVisible()
    await expect(kept(page)).toHaveCount(0)
  })
}

test('a copy nobody typed in has nothing to keep', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.versions = [versionOf('v1', new Date())]
  api.restoreMoved = true
  await page.getByRole('button', { name: /Open history$/ }).click()
  await page.getByRole('complementary', { name: 'History' }).getByRole('button', { name: /words/ }).first().click()
  await page.getByRole('button', { name: 'Restore…' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('changed somewhere else')
  expect(api.unsaved).toEqual([])
})

test('a save whose answer was lost says it is saved', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.refuseSaves = STALE
  api.unsavedAnswer = { id: null, saved: true }
  await type(page, ' My words.')
  await expect(page.getByRole('alert').filter({ hasText: 'This draft is saved, but the answer never reached this screen.' })).toBeVisible({ timeout: 5000 })
})

test('a clash that can’t be sent stays in the browser, and is offered to copy once the brief has moved on', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.refuseSaves = STALE
  api.unsavedAnswer = null
  await type(page, ' My words.')
  await expect(clash(page)).toContainText('What you typed is kept in this browser only.', { timeout: 5000 })
  await expect(clash(page).getByRole('button', { name: 'Copy it' })).toBeVisible()
  api.refuseSaves = null
  // Someone else's save moved the draft on.
  api.savedDraft = { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Theirs.' }] }] }, revision: 5 }
  await clash(page).getByRole('button', { name: 'Reload the latest' }).click()
  await expect(draft(page)).toContainText('Theirs.')
  await expect(kept(page).getByRole('button', { name: 'Copy it' })).toBeVisible()
  await kept(page).getByRole('button', { name: 'Discard it' }).click()
  await page.reload()
  await expect(draft(page)).toBeVisible()
  await expect(kept(page)).toHaveCount(0)
})

test('typing while the server is down comes back after the tab is closed, and a good save forgets it', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.failSaves = true
  await type(page, ' My words.')
  await expect(page.getByText('Not saved. Trying again…')).toBeVisible({ timeout: 5000 })
  const held = () => page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('openoptimize:unsaved:')).length)
  await expect.poll(held).toBe(1)
  page.on('dialog', (d) => void d.accept())
  await page.reload()
  await expect(draft(page)).not.toContainText('My words.')
  api.failSaves = false
  await kept(page).getByRole('button', { name: 'Put it back' }).click()
  await expect(draft(page)).toContainText('My words.')
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc ?? null), { timeout: 5000 }).toContain('My words.')
  await expect.poll(held).toBe(0)
})

test('a browser with no room says so', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(draft(page)).toBeVisible()
  await page.evaluate(() => { Storage.prototype.setItem = () => { throw new Error('full') } })
  api.failSaves = true
  await type(page, ' My words.')
  await expect(page.getByRole('alert').filter({ hasText: 'This browser has no room to keep what isn’t saved yet.' })).toBeVisible({ timeout: 5000 })
})

test('someone who may no longer write is told once, and can copy what they typed', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.refuseSaves = { status: 403, detail: 'You can view this brief but not change it' }
  await type(page, ' My words.')
  const shut = page.getByRole('alert').filter({ hasText: 'can’t be saved here anymore' })
  await expect(shut.getByRole('button', { name: 'Copy it' })).toBeVisible({ timeout: 5000 })
  const sent = api.writes.length
  await page.waitForTimeout(5500)
  expect(api.writes.length).toBe(sent)
})

test('a shared link keeps its writing for the team, or in the browser once the link has ended', async ({ page, api }) => {
  api.linkWrites = true
  await page.goto(`/s/${VIEW_TOKEN}`)
  api.refuseSaves = STALE
  await type(page, ' My words.')
  await expect(clash(page)).toContainText('What you typed was kept for the team this brief belongs to.', { timeout: 5000 })
  await expect(page.getByText('History')).toHaveCount(0)

  api.refuseSaves = { status: 404, detail: 'This link is no longer active' }
  await page.reload()
  await type(page, ' More words.')
  await expect(page.getByRole('alert').filter({ hasText: 'can’t be saved here anymore' })).toBeVisible({ timeout: 5000 })
  await page.waitForTimeout(700)
  api.missing = true
  page.on('dialog', (d) => void d.accept())
  await page.reload()
  await expect(page.getByText('This link is no longer active.')).toBeVisible()
  await expect(page.getByText('This browser still has writing from here that was not saved.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Copy it' })).toBeVisible()
})

test('signing out saves first, and asks when it can’t', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.failSaves = true
  await type(page, ' My words.')
  const asked: string[] = []
  page.on('dialog', (d) => { asked.push(d.message()); void d.dismiss() })
  await page.getByRole('button', { name: 'Account' }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect.poll(() => asked).toHaveLength(1)
  expect(asked[0]).toContain('will be lost if you sign out')
  expect(api.writes).not.toContain('POST /logout')
  await expect(draft(page)).toContainText('My words.')
})

const DOWN = 'openoptimize:unsaved:'
/** Leaves a copy in the browser, as a tab closed while the server was down does, then opens the brief again. */
async function leaveCopy(page: Page, api: { failSaves: boolean }) {
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.failSaves = true
  await type(page, ' Older words.')
  await expect.poll(() => page.evaluate((k) => Object.keys(localStorage).filter((name) => name.startsWith(k)).length, DOWN), { timeout: 5000 }).toBe(1)
  page.once('dialog', (d) => void d.accept())
  await page.reload()
  await expect(kept(page).getByRole('button', { name: 'Put it back' })).toBeVisible()
}
const inBrowser = (page: Page) => page.evaluate((k) => Object.keys(localStorage).filter((name) => name.startsWith(k)).map((name) => localStorage.getItem(name)).join(), DOWN)

test('a kept copy is never put back over newer typing, or into a draft that has moved on', async ({ page, api }) => {
  await leaveCopy(page, api)
  await type(page, ' Newer words.')
  await expect(kept(page)).toContainText('you have typed since')
  await expect(kept(page).getByRole('button', { name: 'Put it back' })).toHaveCount(0)
  api.failSaves = false
  api.refuseSaves = STALE
  await expect(clash(page)).toContainText('What you typed is in History.', { timeout: 9000 })
  await expect(kept(page)).toContainText('this brief was saved since')
  await expect(kept(page).getByRole('button', { name: 'Copy it' })).toBeVisible()
  expect(await inBrowser(page)).toContain('Older words.')
})

test('a copy put back while saves fail is forgotten once a later try works', async ({ page, api }) => {
  await leaveCopy(page, api)
  await kept(page).getByRole('button', { name: 'Put it back' }).click()
  await expect(page.getByText('Not saved. Trying again…')).toBeVisible({ timeout: 5000 })
  expect(await inBrowser(page)).toContain('Older words.')
  api.failSaves = false
  await expect.poll(() => inBrowser(page), { timeout: 9000 }).toBe('')
  expect(JSON.stringify(api.savedDraft?.doc)).toContain('Older words.')
})

test('a sign out that fails leaves an editor that still saves', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.failSaves = true
  await type(page, ' My words.')
  await page.route('**/api/logout', (route) => route.abort())
  const asked: string[] = []
  page.on('dialog', (d) => { asked.push(d.message()); void d.accept() })
  await page.getByRole('button', { name: 'Account' }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect.poll(() => asked).toHaveLength(2)
  expect(asked[1]).toContain('You are still signed in')
  api.failSaves = false
  await page.keyboard.press('Escape')
  await type(page, ' And more.')
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc ?? null), { timeout: 5000 }).toContain('And more.')
})

test('a clash met only on the way out is kept before anyone is asked', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const asked: string[] = []
  page.on('dialog', (d) => { asked.push(d.message()); void d.dismiss() })
  api.refuseSaves = STALE
  await type(page, ' My words.')
  await page.getByRole('link', { name: 'Briefs' }).first().click()
  await expect(draft(page)).toHaveCount(0)
  expect(api.unsaved).toHaveLength(1)
  expect(JSON.stringify(api.unsaved[0]!.doc)).toContain('My words.')
  expect(asked).toEqual([])
})

test('signing out after the session has ended leaves nothing in the browser', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.failSaves = true
  await type(page, ' My words.')
  await expect.poll(() => inBrowser(page), { timeout: 5000 }).toContain('My words.')
  await page.route('**/api/logout', (route) => route.fulfill({ status: 401, json: { detail: 'Unauthorized' } }))
  const asked: string[] = []
  page.on('dialog', (d) => { asked.push(d.message()); void d.accept() })
  await page.getByRole('button', { name: 'Account' }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect.poll(() => inBrowser(page)).toBe('')
  expect(asked.filter((m) => m.includes('still signed in'))).toEqual([])
})

for (const leave of [true, false]) {
  test(`reloading with the instructions unsaved too keeps the draft's words when ${leave ? 'leaving' : 'staying'}`, async ({ page, api }) => {
    await page.setViewportSize({ width: 1366, height: 768 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(draft(page)).toBeVisible()
    api.refuseInstructions = { status: 503, detail: 'Down' }
    const instructions = page.getByRole('textbox', { name: 'Instructions' })
    if (!(await instructions.isVisible())) await page.getByRole('button', { name: /instructions/i }).first().click()
    await instructions.click()
    await page.keyboard.type('For the writer')
    api.refuseSaves = STALE
    api.unsavedAnswer = null
    await type(page, ' My words.')
    await expect(clash(page)).toContainText('kept in this browser only', { timeout: 6000 })
    await expect.poll(() => inBrowser(page)).toContain('For the writer')
    const asked = page.waitForEvent('dialog').then((d) => (leave ? d.accept() : d.dismiss()))
    await clash(page).getByRole('button', { name: 'Reload the latest' }).click({ noWaitAfter: true })
    await asked
    if (leave) await expect(kept(page)).toBeVisible()
    else {
      await instructions.click()
      await page.keyboard.type(' and more')
      await expect.poll(() => inBrowser(page), { timeout: 5000 }).toContain('and more')
    }
    expect(await inBrowser(page)).toContain('My words.')
  })
}
