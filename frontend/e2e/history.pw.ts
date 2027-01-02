import type { Page } from '@playwright/test'
import { BRIEF_ID, connection, publication, versionOf, type MockApi } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Earlier versions of a draft: the list, reading one, and putting it back (#76, decision 0129).

const today = (h: number, m: number) => { const d = new Date(); d.setHours(h, m, 0, 0); return d }
const yesterday = () => { const d = today(16, 12); d.setDate(d.getDate() - 1); return d }
const named = { what: 'named' as const, name: 'Ready for Jo', by: 'Priya Nair', link: false, at: today(0, 5).toISOString() }

function fill(api: MockApi) {
  api.versions = [
    versionOf('v5', today(0, 9)),
    versionOf('v4', today(0, 7)),
    versionOf('v3', today(0, 5), { by: 'Priya Nair', labels: [named], words: 590, score: 74, seo_title: 'How to clean gutters safely', slug: 'clean-gutters' }),
    versionOf('v2', today(0, 1), { via: 'docs', link: true, by: 'Jo', labels: [{ what: 'before_docs', by: 'Jo', link: true, at: today(0, 1).toISOString() }] }),
    versionOf('v1', yesterday(), { labels: [{ what: 'imported', by: 'Sam', link: false, at: yesterday().toISOString() }] }),
  ]
}
const opener = (page: Page) => page.getByRole('button', { name: /Open history$/ })
const list = (page: Page) => page.getByRole('complementary', { name: 'History' })
const draft = (page: Page) => page.getByRole('textbox', { name: 'Draft' })
const open = (page: Page) => page.getByTestId('version-page')

for (const width of [375, 1366]) {
  test.describe(`at ${width} px`, () => {
    test.beforeEach(async ({ page, api }) => {
      await page.setViewportSize({ width, height: 768 })
      fill(api)
      await page.goto(`/briefs/${BRIEF_ID}`)
      await opener(page).click()
      await expect(list(page).getByRole('button', { name: 'Close' })).toBeFocused()
    })

    test('the list goes by day and folds what is close together', async ({ page }) => {
      const today = list(page).getByRole('region', { name: 'Today' })
      await expect(today.getByRole('button', { name: /Ready for Jo/ })).toContainText('Priya Nair · 590 words')
      await expect(today.getByRole('button', { name: /Before a Google Docs sync/ })).toContainText('Jo, through Google Docs')
      await expect(list(page).getByRole('region', { name: 'Yesterday' })).toContainText('Imported from a web page')
      await expect(today.getByText('12:07 am')).toHaveCount(0)
      await today.getByRole('button', { name: '1 more just before' }).click()
      await expect(today.getByText('12:07 am')).toBeVisible()
      await list(page).getByRole('button', { name: 'Key moments' }).click()
      await expect(today.getByText('12:09 am')).toHaveCount(0)
      await expect(today.getByText('Ready for Jo')).toBeVisible()
      await expectNoPageOverflow(page)
    })

    test('a version is read, put back and undone', async ({ page, api }) => {
      await list(page).getByRole('button', { name: /Ready for Jo/ }).click()
      await expect(open(page)).toContainText('The text of version v3.')
      await expect(open(page).getByTestId('version-score')).toContainText('Scored 74 at the time. With today’s scoring rules it is')
      await expect(draft(page)).toBeHidden()
      await expectNoPageOverflow(page)
      await open(page).getByRole('button', { name: 'Restore…' }).click()
      const ask = page.getByRole('dialog')
      await expect(ask.getByRole('checkbox', { name: 'Draft text' })).toBeChecked()
      await expect(ask.getByRole('checkbox', { name: 'Slug' })).toBeChecked()
      await expect(ask).toContainText('Meta description, excerpt, featured image, social sharing and marked facts are the same in both.')
      await ask.getByRole('checkbox', { name: 'SEO title' }).uncheck()
      await expectNoPageOverflow(page)
      await ask.getByRole('button', { name: 'Restore', exact: true }).click()
      await expect(draft(page)).toContainText('The text of version v3.')
      await expect(list(page)).toHaveCount(0)
      expect(api.restores).toEqual([{ version: 'v3', parts: ['text', 'slug'], revision: 3 }])
      // The next save goes over the restored draft, not over the one it replaced.
      await draft(page).click()
      await page.keyboard.press('End')
      await page.keyboard.type(' More.')
      await expect.poll(() => (api.savedDraft as { revision?: number } | null)?.revision, { timeout: 5000 }).toBe(4)
      await expect(page.getByText('is back in your draft.')).toBeVisible()
      await page.getByRole('button', { name: 'Undo', exact: true }).last().click()
      await expect(draft(page)).toContainText('The text of version v1.')
      expect(api.restores[1]).toMatchObject({ version: 'v1', revision: 5 })
      expect(api.restores[1]?.parts).toHaveLength(8)
    })

    test('typing is saved before a restore, and a draft that moved is left alone', async ({ page, api }) => {
      await list(page).getByRole('button', { name: /Ready for Jo/ }).click()
      api.restoreMoved = true
      await open(page).getByRole('button', { name: 'Restore…' }).click()
      await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click()
      await expect(page.getByRole('dialog')).toContainText('changed somewhere else, so nothing was restored')
      await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click()
      await expect(open(page)).toContainText('Reload to get the latest')
      await expect(open(page).getByRole('button', { name: 'Restore…' })).toBeDisabled()
      await open(page).getByRole('button', { name: 'Back' }).click()
      await list(page).getByRole('button', { name: 'Close' }).click()
      await expect(draft(page)).toContainText('Start at the downpipe')
      await expect(page.getByRole('button', { name: 'Reload the latest' })).toBeVisible()
    })

    test('by keyboard, Escape goes back one step at a time', async ({ page }) => {
      await list(page).getByRole('button', { name: /Ready for Jo/ }).focus()
      await page.keyboard.press('Enter')
      await expect(open(page)).toContainText('The text of version v3.')
      // On a phone the list makes way for the version, so focus goes with it.
      if (width < 1024) await expect(open(page).getByRole('button', { name: 'Back' })).toBeFocused()
      else await expect(list(page).getByRole('button', { name: /Ready for Jo/ })).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(open(page)).toHaveCount(0)
      await expect(list(page)).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(list(page)).toHaveCount(0)
      await expect(opener(page)).toBeFocused()
    })

    test('the draft as it is now can be named', async ({ page, api }) => {
      await list(page).getByRole('button', { name: 'Name this version' }).click()
      await page.getByLabel('Name for the draft as it is now').fill('Before the client call')
      await page.keyboard.press('Enter')
      await expect(list(page).getByText('Before the client call')).toBeVisible()
      expect(api.versions[0]?.labels[0]?.name).toBe('Before the client call')
    })
  })
}

const POST = { link: 'https://example.com/?p=41', edit_link: 'https://example.com/e', status: 'draft', date: null, slug: 'x', asked_slug: 'x' }
for (const [when, why] of [
  ['was sent to WordPress', 'this draft is in WordPress'],
  ['was linked to a post by hand', 'this draft is in WordPress'],
  ['may be in WordPress, which could not be read', 'couldn’t check whether this draft is in WordPress'],
] as const) {
  test(`the slug is left out once the draft ${when}`, async ({ page, api }) => {
    await page.setViewportSize({ width: 1366, height: 768 })
    fill(api)
    api.connections = [connection()]
    if (when.startsWith('was sent')) api.publications = [publication('c1', { post: POST, sent_at: '2026-12-22T09:00:00Z' })]
    if (when.startsWith('was linked')) api.publications = [publication('c1', { post: { ...POST, asked_slug: '', linked: true } })]
    if (when.startsWith('may be')) await page.route(`**/api/publishing/briefs/${BRIEF_ID}`, (route) => route.fulfill({ status: 503, json: { detail: 'Down' } }))
    await page.goto(`/briefs/${BRIEF_ID}`)
    await opener(page).click()
    await list(page).getByRole('button', { name: /Ready for Jo/ }).click()
    await open(page).getByRole('button', { name: 'Restore…' }).click()
    await expect(page.getByRole('dialog').getByRole('checkbox', { name: 'Slug' })).not.toBeChecked()
    await expect(page.getByRole('dialog')).toContainText(why)
  })
}

test('Change in Publishing shows Publishing in place of History', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  api.connections = [connection()]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await opener(page).click()
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Change in Publishing' }).click()
  await expect(page.getByRole('complementary', { name: 'Publishing' })).toBeVisible()
  await expect(list(page)).toHaveCount(0)
})

test('focus mode has History too, and Escape leaves it before focus mode', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  fill(api)
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Focus mode' }).click()
  await opener(page).click()
  await expect(list(page)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(list(page)).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Leave focus/ })).toBeVisible()
})

test('links that used up their room are named', async ({ page, api }) => {
  api.linksFilledBy = 'Client'
  await page.goto(`/briefs/${BRIEF_ID}`)
  await opener(page).click()
  await expect(list(page)).toContainText('Most came through “Client”.')
  await expect(list(page)).toContainText('No earlier versions yet.')
})

for (const role of ['viewer', 'guest'] as const) {
  test(`a ${role} is not offered History`, async ({ page, api }) => {
    api.role = role
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(draft(page)).toBeVisible()
    await expect(opener(page)).toHaveCount(0)
  })
}

test('a restore that can’t start yet can be tried again, and never opens over another version', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  fill(api)
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.failSaves = true
  await draft(page).click()
  await page.keyboard.type('More ')
  await opener(page).click()
  await list(page).getByRole('button', { name: /Ready for Jo/ }).click()
  const restore = open(page).getByRole('button', { name: 'Restore…' })
  await restore.click()
  await expect(open(page)).toContainText('Your latest changes are not saved yet, so nothing was restored.')
  api.failSaves = false
  api.draftDelay = 800
  // While the typing is being saved, another version is opened: the first one's question is not asked.
  await restore.click()
  await list(page).getByRole('button', { name: /Before a Google Docs sync/ }).click()
  await expect.poll(() => api.savedDraft !== null).toBe(true)
  await page.waitForTimeout(1200)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await restore.click()
  await expect(page.getByRole('dialog')).toBeVisible()
})

test('naming one version while opening another leaves the other open', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  fill(api)
  api.nameDelay = 600
  await page.goto(`/briefs/${BRIEF_ID}`)
  await opener(page).click()
  await list(page).getByRole('button', { name: /Ready for Jo/ }).click()
  await list(page).getByRole('button', { name: 'Rename' }).click()
  await page.getByLabel(/^Name for/).fill('Signed off')
  await page.keyboard.press('Enter')
  await list(page).getByRole('button', { name: /Before a Google Docs sync/ }).click()
  await expect(list(page).getByText('Signed off')).toBeVisible()
  await expect(open(page)).toContainText('The text of version v2.')
  await expect(open(page).getByRole('heading', { level: 2 }).first()).toContainText('12:01 am')
})

test('an image still uploading in Publishing holds up a restore', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  fill(api)
  await page.goto(`/briefs/${BRIEF_ID}`)
  let arrive = () => {}
  const waits = new Promise<void>((done) => { arrive = done })
  await page.route('**/uploads', async (route) => { await waits; await route.fallback() })
  await page.getByRole('button', { name: 'Publishing', exact: true }).click()
  await page.getByRole('radio', { name: /Choose an image/ }).first().click()
  await page.locator('aside input[type=file]').first().setInputFiles({ name: 'a.png', mimeType: 'image/png', buffer: Buffer.from('x') })
  await opener(page).click()
  await list(page).getByRole('button', { name: /Ready for Jo/ }).click()
  await open(page).getByRole('button', { name: 'Restore…' }).click()
  await expect(open(page)).toContainText('An image is still uploading.')
  arrive()
  await expect.poll(() => JSON.stringify(api.savedDraft ?? null), { timeout: 5000 }).toContain('chosen')
  await open(page).getByRole('button', { name: 'Restore…' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
})
