import { BRIEF_ID, connection, publication } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import type { Page } from '@playwright/test'
import type { FoundPost } from '../src/lib/types.ts'

// A draft for a page that is on the site already: updating it instead of making a second post (#500).

const PAGE: FoundPost = { id: 12, type: 'page', title: 'Gutter cleaning, step by step', link: 'https://example.com/guides/clean-gutters/', status: 'publish', slug: 'clean-gutters', nested: false, by: 'source', can_update: true, version: 'v1', keeps_versions: true, other: '' }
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
      await expect(dialog).toContainText('Page · Published')
      await expect(dialog).toContainText('Updating replaces its title and text. WordPress keeps the old title and text.')
      await expect(dialog.getByRole('status').first()).toContainText('This draft came from')
      if (width > 640) {
        const [change, update] = await Promise.all(['Change in Publishing', 'Update the live page'].map((name) => dialog.getByRole('button', { name }).boundingBox()))
        expect(change!.y).toBe(update!.y)
      }
      await expect(dialog.getByRole('button', { name: 'Send', exact: true })).toHaveCount(0)
      await expectNoPageOverflow(page)
      await shot(page, 'source')
      if (width < 640) {
        // One above another, the main one first, all as wide.
        const boxes = await Promise.all(['Update the live page', 'Send as a new draft', 'Change in Publishing'].map((name) => dialog.getByRole('button', { name }).boundingBox()))
        expect(boxes.map((b) => b!.y)).toEqual(boxes.map((b) => b!.y).sort((a, b) => a - b))
        expect(new Set(boxes.map((b) => b!.width)).size).toBe(1)
      }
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
      await expect(dialog).toContainText('Another post has the same slug.')
      await expect(dialog).toContainText('WordPress would add a number to a new draft’s slug.')
      await expect(dialog).toContainText('what is there now can’t be got back')
      await expect(dialog).toContainText('The brief “gutter cleaning cost” last sent to it.')
      const [fresh, update] = [dialog.getByRole('button', { name: 'Send as a new draft' }), dialog.getByRole('button', { name: 'Update the post' })]
      const look = (el: Element) => { const { backgroundColor, color, borderColor } = getComputedStyle(el); return [backgroundColor, color, borderColor] }
      expect(await fresh.evaluate(look)).toEqual(await update.evaluate(look))
      await expectNoPageOverflow(page)
      await shot(page, 'slug')
      await update.click()
      await expect.poll(() => api.publishing.at(-1)).toMatchObject({ path: SEND, body: { overwrite: 'v1', live: false } })
    })

    test('a page at almost the same address is shown, and not suggested', async ({ page, api }) => {
      api.found = { ...PAGE, by: 'near' }
      const dialog = await openSend(page)
      await expect(dialog).toContainText('This page has the same address as the one this draft came from, except for the part after “?”.')
      await expect(dialog).not.toContainText('slug')
      const [fresh, update] = [dialog.getByRole('button', { name: 'Send as a new draft' }), dialog.getByRole('button', { name: 'Update the live page' })]
      const [a, b] = await Promise.all([fresh.boundingBox(), update.boundingBox()])
      expect(width < 640 ? a!.y < b!.y : a!.x < b!.x).toBe(true)
      await expect(update).not.toHaveClass(/bg-primary/)
      await shot(page, 'near')
    })

    test('a page that was found and couldn’t be read is named', async ({ page, api }) => {
      api.unchecked = true
      api.unread = { title: PAGE.title, link: PAGE.link }
      const dialog = await openSend(page)
      await expect(dialog.getByTestId('unchecked')).toContainText('OpenOptimize found this in WordPress but couldn’t read it.')
      await expect(dialog.getByTestId('unchecked')).toContainText(PAGE.title)
      await expect(dialog.getByRole('link', { name: 'example.com/guides/clean-gutters' })).toBeVisible()
      await expectNoPageOverflow(page)
      await shot(page, 'unread')
    })

    test('a page that would move says from where to where', async ({ page, api }) => {
      api.found = PAGE
      await page.goto(`/briefs/${BRIEF_ID}`)
      await page.getByLabel('Slug').fill('gutter-guide')
      await page.getByRole('textbox', { name: 'SEO title' }).fill('A gutter guide')
      await page.getByRole('textbox', { name: 'Meta description' }).fill('How to clean gutters.')
      await page.getByRole('button', { name: 'Send to WordPress' }).click()
      await expect(page.getByRole('dialog')).toContainText('Updating replaces its title, text, SEO title and meta description.')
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
      await expect(page.getByTestId('missing')).toHaveText('This draft came from example.com/old-page. OpenOptimize couldn’t find a post at that address, so this will be sent as a new one.')
      await expect(dialog.getByRole('button', { name: 'Send', exact: true })).toBeEnabled()
      const [said, facts] = await Promise.all([page.getByTestId('missing').boundingBox(), dialog.getByRole('term').first().boundingBox()])
      expect(said!.y).toBeLessThan(facts!.y)
      await shot(page, 'missing')
    })

    test('a site that can’t be checked offers a new draft or another try', async ({ page, api }) => {
      api.unchecked = true
      const dialog = await openSend(page)
      await expect(dialog.getByRole('status').first()).toContainText('OpenOptimize couldn’t check whether this is already in WordPress.')
      await expect(dialog.getByRole('button', { name: 'Send', exact: true })).toHaveCount(0)
      await expectNoPageOverflow(page)
      await shot(page, 'unchecked')
      api.unchecked = false
      api.found = PAGE
      await dialog.getByRole('button', { name: 'Try again' }).click()
      await expect(dialog).toContainText('This draft came from a page on this site.')
      expect(api.publishing).toEqual([])
    })

    test('a page waiting for review says when that would end', async ({ page, api }) => {
      api.found = { ...CLASH, status: 'pending' }
      api.publications = [publication('c1', { status_chosen: true })]
      const dialog = await openSend(page)
      await expect(dialog).toContainText('Its status would change from Pending review to Draft.')
      await shot(page, 'status')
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
      await expect(linked).toBeFocused()
      await shot(page, 'linked')
      expect(api.publishing).toEqual([{ method: 'PUT', path: LINK, body: { type: 'page', id: 12 } }])
      await linked.getByRole('button', { name: 'Unlink' }).click()
      await expect(section.getByRole('button', { name: 'Update an existing post' })).toBeVisible()
      expect(api.publishing.at(-1)).toMatchObject({ method: 'DELETE', path: LINK })
      const again = section.getByRole('button', { name: 'Update an existing post' })
      await expect(again).toBeFocused()
      for (const leave of ['Escape', 'Cancel']) {
        await again.press('Enter')
        await expect(section.getByLabel('Existing post')).toBeFocused()
        if (leave === 'Escape') await page.keyboard.press('Escape')
        else await section.getByRole('button', { name: 'Cancel' }).click()
        await expect(again).toBeFocused()
      }
    })
  })
}

test('updating a draft that would go live says so', async ({ page, api }) => {
  api.connections = [connection()]
  api.found = CLASH
  api.publications = [publication('c1', { settings: { post_type: 'post', status: 'publish', date: null, categories: [], tags: [] } })]
  const dialog = await openSend(page)
  await expect(dialog).toContainText('Its status would change from Draft to Published, so it goes live at once.')
})

test('a check that fails is said, and a new draft can be sent', async ({ page, api }) => {
  api.connections = [connection()]
  api.unchecked = 'fails'
  // Published was chosen, but a new one beside what may be there is a draft.
  api.publications = [publication('c1', { settings: { post_type: 'post', status: 'publish', date: null, categories: [], tags: [] }, status_chosen: true })]
  api.sends = [{ sending: false, error: 'The site did not answer.' }]
  const dialog = await openSend(page)
  await expect(dialog).toContainText('OpenOptimize couldn’t check whether this is already in WordPress.')
  await dialog.getByRole('button', { name: 'Send as a new draft' }).click()
  await expect(dialog.getByRole('alert')).toContainText('The site did not answer.')
  await expect(dialog.getByRole('definition').filter({ hasText: /^Draft$/ })).toHaveCount(1)
  await expect(dialog).not.toContainText('at once')
  await dialog.getByRole('button', { name: 'Try again' }).click()
  await expect.poll(() => api.publishing.filter((p) => p.path === SEND)).toMatchObject([{ body: { as_new: true } }, { body: { as_new: true } }])
})

test('a send that couldn’t check asks the same, and looks again', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [publication('c1', { asks: { why: 'unchecked', version: '', link: '', keeps_versions: false } })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Nothing was sent.')
  await dialog.getByRole('button', { name: 'Try again' }).click()
  await expect(dialog.getByRole('button', { name: 'Send', exact: true })).toBeEnabled()
})

test('a page and a post are said to share an address only when they would', async ({ page, api }) => {
  api.connections = [connection()]
  api.found = { ...PAGE, by: 'slug', link: 'https://example.com/guides/clean-gutters/' }
  const dialog = await openSend(page)
  await expect(dialog).toContainText('Another page has the same slug.')
  await expect(dialog).not.toContainText('same address')
  await page.keyboard.press('Escape')
  api.found = { ...PAGE, by: 'slug', link: 'https://example.com/news/the-keyword/' }
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await expect(dialog).toContainText('A new one would have the same address, and visitors would see only one of them.')
})

test('overwriting a live post that would move says so', async ({ page, api }) => {
  api.connections = [connection()]
  const post = { link: PAGE.link, edit_link: 'https://example.com/wp-admin/', status: 'publish', date: null, slug: 'clean-gutters', asked_slug: 'clean-gutters' }
  api.publications = [publication('c1', { post, asks: { why: 'changed', version: 'v1', link: PAGE.link, keeps_versions: true } })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByLabel('Slug').fill('gutter-guide')
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  await expect(page.getByTestId('address-moves')).toHaveText('Its live address would change from example.com/guides/clean-gutters to example.com/guides/gutter-guide.')
  await expect(page.getByRole('button', { name: 'Overwrite the live page' })).toBeEnabled()
  // All in one row.
  const tops = await Promise.all(['Cancel', 'Send as a new draft', 'Overwrite the live page'].map(async (name) => (await page.getByRole('dialog').getByRole('button', { name }).boundingBox())!.y))
  expect(new Set(tops).size).toBe(1)
  await shot(page, 'overwrite-moves')
})

test('a private page that would move says so', async ({ page, api }) => {
  api.connections = [connection()]
  const post = { link: PAGE.link, edit_link: 'https://example.com/wp-admin/', status: 'private', date: null, slug: 'clean-gutters', asked_slug: 'clean-gutters' }
  api.publications = [publication('c1', { post, asks: { why: 'live', version: 'v1', link: PAGE.link, keeps_versions: true } })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByLabel('Slug').fill('gutter-guide')
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('alert')).toContainText('Updating it would change its address.')
  await expect(page.getByTestId('address-moves')).toHaveText('Its address would change from example.com/guides/clean-gutters to example.com/guides/gutter-guide.')
  await expect(dialog.getByRole('button', { name: 'Update the post' })).toBeVisible()
})

test('the first update of a linked post says why it asks', async ({ page, api }) => {
  api.connections = [connection()]
  const post = { link: PAGE.link, edit_link: 'https://example.com/wp-admin/', status: 'publish', date: null, slug: 'clean-gutters', asked_slug: '', linked: true, can_unlink: true }
  api.publications = [publication('c1', { post, asks: { why: 'unsure', version: 'v1', link: PAGE.link, keeps_versions: true } })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  await expect(page.getByRole('dialog')).toContainText('This is the first update of a post that was already there.')
})
