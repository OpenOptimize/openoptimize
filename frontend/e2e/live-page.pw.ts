import { BRIEF_ID, connection, publication } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import type { Page } from '@playwright/test'
import type { FoundPost } from '../src/lib/types.ts'

// A draft for a page that is on the site already: updating it instead of making a second post (#500).

const PAGE: FoundPost = { id: 12, type: 'page', title: 'Gutter cleaning, step by step', link: 'https://example.com/guides/clean-gutters/', status: 'publish', slug: 'clean-gutters', by: 'source', can_update: true, version: 'v1', keeps_versions: true, other: '' }
const CLASH: FoundPost = { ...PAGE, id: 14, type: 'post', title: 'Cleaning gutters', status: 'draft', link: 'https://example.com/?p=14', slug: 'clean-gutters', by: 'slug', keeps_versions: false }
const SEND = `/publishing/briefs/${BRIEF_ID}/send`
const LINK = `/publishing/briefs/${BRIEF_ID}/connections/c1/link`

async function openSend(page: Page) {
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  return page.getByRole('dialog')
}
async function openSection(page: Page) {
  if (page.viewportSize()!.width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await page.getByRole('button', { name: 'Publishing', exact: true }).click()
  const section = page.getByTestId('wordpress-section')
  await section.scrollIntoViewIfNeeded()
  return section
}
/** For looking at by eye: set LIVE_SHOTS to a folder. */
const shot = async (page: Page, name: string) => {
  if (process.env.LIVE_SHOTS) await page.screenshot({ path: `${process.env.LIVE_SHOTS}/${name}-${page.viewportSize()!.width}.png`, animations: 'disabled' })
}

for (const width of [390, 1366]) {
  test.describe(`at ${width} px`, () => {
    test.beforeEach(async ({ page, api }) => {
      await page.setViewportSize({ width, height: 844 })
      api.connections = [connection()]
    })

    test('the page the draft came from is offered, and updated', async ({ page, api }) => {
      api.found = PAGE
      api.sends = [{ sending: false, progress: '', sent_at: '2026-12-31T00:00:00Z' }]
      const dialog = await openSend(page)
      await expect(dialog).toContainText('This draft came from a page on this site.')
      await expect(dialog).toContainText(PAGE.title)
      await expect(dialog).toContainText('example.com/guides/clean-gutters')
      await expect(dialog).toContainText('Pages · Published')
      await expect(dialog).toContainText('WordPress keeps the old version.')
      await expect(dialog.getByRole('button', { name: 'Send', exact: true })).toHaveCount(0)
      await expectNoPageOverflow(page)
      await shot(page, 'source')
      expect(api.publishing).toEqual([])
      await dialog.getByRole('button', { name: 'Update the live page' }).click()
      await expect(dialog).toContainText('Sent as published')
      expect(api.publishing).toMatchObject([
        { method: 'PUT', path: LINK, body: { type: 'page', id: 12 } },
        { method: 'POST', path: SEND, body: { shown: { post_type: 'page' }, overwrite: 'v1', live: true } },
      ])
      await dialog.getByRole('button', { name: 'Done' }).click()
      await expect(page.getByRole('button', { name: 'Update in WordPress' })).toBeVisible()
    })

    test('a new draft can be sent instead', async ({ page, api }) => {
      api.found = PAGE
      const dialog = await openSend(page)
      await dialog.getByRole('button', { name: 'Send as a new draft' }).click()
      await expect.poll(() => api.publishing).toMatchObject([{ method: 'POST', path: SEND, body: { as_new: true } }])
    })

    test('a post with the same address is shown, with neither choice suggested', async ({ page, api }) => {
      api.found = { ...CLASH, other: 'gutter cleaning cost' }
      const dialog = await openSend(page)
      await expect(dialog).toContainText('Another post already uses this address.')
      await expect(dialog).toContainText('WordPress would give a new draft another address.')
      await expect(dialog).toContainText('what is there now can’t be got back')
      await expect(dialog).toContainText('The brief “gutter cleaning cost” last sent to it.')
      const [fresh, update] = [dialog.getByRole('button', { name: 'Send as a new draft' }), dialog.getByRole('button', { name: 'Update the post' })]
      expect(await fresh.getAttribute('class')).toBe(await update.getAttribute('class'))
      await expectNoPageOverflow(page)
      await shot(page, 'slug')
      await update.click()
      await expect.poll(() => api.publishing.at(-1)).toMatchObject({ path: SEND, body: { overwrite: 'v1', live: false } })
    })

    test('a page that would move says from where to where', async ({ page, api }) => {
      api.found = PAGE
      await page.goto(`/briefs/${BRIEF_ID}`)
      await page.getByLabel('Slug').fill('gutter-guide')
      await page.getByRole('button', { name: 'Send to WordPress' }).click()
      await expect(page.getByTestId('address-moves')).toHaveText('Its live address would change from example.com/guides/clean-gutters to example.com/guides/gutter-guide.')
      await expectNoPageOverflow(page)
      await shot(page, 'moves')
    })

    test('one the site’s user can’t edit is shown without the choice', async ({ page, api }) => {
      api.found = { ...PAGE, can_update: false }
      const dialog = await openSend(page)
      await expect(dialog).toContainText('The WordPress user this site is connected as can’t edit it.')
      await expect(dialog.getByRole('button', { name: /^Update/ })).toHaveCount(0)
      await expect(dialog.getByRole('button', { name: 'Send as a new draft' })).toBeVisible()
      await shot(page, 'cannot-edit')
    })

    test('a page that can’t be found is said before it is sent as new', async ({ page, api }) => {
      api.cameFrom = 'https://example.com/old-page/'
      const dialog = await openSend(page)
      await expect(page.getByTestId('missing')).toHaveText('This draft came from example.com/old-page, which could not be found on this site. It will be sent as a new post.')
      await expect(dialog.getByRole('button', { name: 'Send', exact: true })).toBeEnabled()
      await shot(page, 'missing')
    })

    test('one the send itself found is asked about the same way', async ({ page, api }) => {
      api.publications = [publication('c1', { asks: { why: 'exists', version: 'v1', link: PAGE.link, keeps_versions: true, found: PAGE } })]
      await page.goto(`/briefs/${BRIEF_ID}`)
      await expect(page.getByTestId('send-status')).toContainText('Not sent to Live site. A post this draft may be meant for is already there.')
      await page.getByRole('button', { name: 'Choose what to do' }).click()
      await page.getByRole('dialog').getByRole('button', { name: 'Update the live page' }).click()
      // The server links it, as the send names the version that was shown.
      await expect.poll(() => api.publishing).toMatchObject([{ path: SEND, body: { overwrite: 'v1', live: true } }])
    })

    test('a post is found by its title, linked and unlinked', async ({ page, api }) => {
      api.sitePosts = [PAGE, { ...CLASH, title: 'Roof repairs' }]
      await page.goto(`/briefs/${BRIEF_ID}`)
      const section = await openSection(page)
      await section.getByRole('button', { name: 'Update an existing post' }).click()
      await section.getByLabel('Existing post').fill('gutter')
      const list = section.getByRole('listbox', { name: 'Posts on the site' })
      await expect(list.getByRole('option')).toHaveCount(1)
      await list.getByRole('option').scrollIntoViewIfNeeded()
      await expectNoPageOverflow(page)
      await shot(page, 'find')
      await list.getByRole('option', { name: PAGE.title }).click()
      const linked = section.getByTestId('linked')
      await expect(linked).toContainText('Linked to example.com/guides/clean-gutters')
      await expect(section.getByLabel('Type')).toHaveValue('page')
      await expect(section.getByText('WordPress changed the slug')).toHaveCount(0)
      // Nothing was sent, so nothing says it was.
      await expect(page.getByTestId('send-status')).toHaveCount(0)
      await linked.scrollIntoViewIfNeeded()
      await shot(page, 'linked')
      expect(api.publishing).toEqual([{ method: 'PUT', path: LINK, body: { type: 'page', id: 12 } }])
      await linked.getByRole('button', { name: 'Unlink' }).click()
      await expect(section.getByRole('button', { name: 'Update an existing post' })).toBeVisible()
      expect(api.publishing.at(-1)).toMatchObject({ method: 'DELETE', path: LINK })
    })
  })
}

test('updating a draft that would go live says so', async ({ page, api }) => {
  api.connections = [connection()]
  api.found = CLASH
  api.publications = [publication('c1', { settings: { post_type: 'post', status: 'publish', date: null, categories: [], tags: [] } })]
  const dialog = await openSend(page)
  await expect(dialog).toContainText('Status is set to Published in Publishing, so updating it publishes it at once.')
})

test('the first update of a linked post says why it asks', async ({ page, api }) => {
  api.connections = [connection()]
  const post = { link: PAGE.link, edit_link: 'https://example.com/wp-admin/', status: 'publish', date: null, slug: 'clean-gutters', asked_slug: '', linked: true, can_unlink: true }
  api.publications = [publication('c1', { post, asks: { why: 'unsure', version: 'v1', link: PAGE.link, keeps_versions: true } })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  await expect(page.getByRole('dialog')).toContainText('This is the first update of a post that was already there.')
})
