import { BRIEF_ID, connection, publication } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import type { Page } from '@playwright/test'

// Sending a draft to WordPress from the editor (#263), and the section that says where it goes (#252).

const POST = { link: 'https://example.com/?p=41', edit_link: 'https://example.com/wp-admin/post.php?post=41&action=edit', status: 'draft', date: null, slug: 'how-to-clean-gutters', asked_slug: 'how-to-clean-gutters' }
const WHEN = '2026-12-22T09:00:00Z'

/** The WordPress section, in the drawer on a phone. */
async function openSection(page: Page) {
  if (page.viewportSize()!.width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await page.getByRole('button', { name: 'Publishing', exact: true }).click()
  const section = page.getByTestId('wordpress-section')
  await section.scrollIntoViewIfNeeded()
  return section
}
const pressSend = async (page: Page) => {
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Send', exact: true }).click()
}

/** How it is filed when nobody has chosen. */
const SHOWN = { post_type: 'post', status: 'draft', date: null, categories: [], tags: [] }

for (const width of [390, 1366]) {
  test.describe(`at ${width} px`, () => {
    test.beforeEach(async ({ page, api }) => {
      await page.setViewportSize({ width, height: 844 })
      api.connections = [connection()]
    })

    test('what will be sent is confirmed, then each step shows', async ({ page, api }) => {
      api.sends = [{ progress: 'Uploading 1 of 3 images' }, { sending: false, progress: '', post: POST, left_out: { seo: ['title', 'description'] } }]
      await page.goto(`/briefs/${BRIEF_ID}`)
      await page.getByRole('button', { name: 'Send to WordPress' }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toContainText('Live site · example.com')
      await expect(dialog).toContainText('There is no featured image.')
      await expectNoPageOverflow(page)
      expect(api.publishing).toEqual([])
      await dialog.getByRole('button', { name: 'Send', exact: true }).click()
      await expect(dialog).toContainText('Uploading 1 of 3 images')
      await expect(dialog).toContainText('Sent as a draft')
      await expect(dialog).toContainText('did not keep the SEO title and meta description')
      await expect(dialog.getByRole('link', { name: 'Open in WordPress' })).toHaveAttribute('href', POST.edit_link)
      await dialog.getByRole('button', { name: 'Done' }).click()
      await expect(page.getByTestId('send-status')).toContainText('Sent to Live site as a draft')
      // From now on it is that post that is updated.
      await expect(page.getByRole('button', { name: 'Send to WordPress' })).toHaveCount(0)
      await expect(page.getByRole('button', { name: 'Update in WordPress' })).toBeVisible()
      expect(api.publishing).toEqual([{ method: 'POST', path: `/publishing/briefs/${BRIEF_ID}/send`, body: { connection: 'c1', shown: SHOWN, revision: 3, live: false } }])
      await expectNoPageOverflow(page)
    })

    test('a site with no SEO plugin is not said to have dropped the fields', async ({ page, api }) => {
      api.sends = [{ sending: false, progress: '', post: POST, left_out: { seo: ['title', 'description'], seo_nowhere: true } }]
      await page.goto(`/briefs/${BRIEF_ID}`)
      await pressSend(page)
      const dialog = page.getByRole('dialog')
      await expect(dialog).toContainText('no SEO plugin that takes the SEO title and meta description, so they were not sent')
      await expect(dialog).not.toContainText('did not keep')
    })

    test('what went wrong is shown, and can be tried again', async ({ page, api }) => {
      api.sends = [{ sending: false, progress: '', error: 'WordPress was busy. OpenOptimize tried 3 times. Try again later.' }]
      await page.goto(`/briefs/${BRIEF_ID}`)
      await pressSend(page)
      const dialog = page.getByRole('dialog')
      await expect(dialog.getByRole('alert')).toContainText('WordPress was busy.')
      await page.keyboard.press('Escape')
      const said = page.getByTestId('send-status')
      await expect(said).toContainText('Not sent to Live site. WordPress was busy.')
      await expectNoPageOverflow(page)
      api.sends = [{ sending: false, progress: '', post: POST }]
      await said.getByRole('button', { name: 'Try again' }).click()
      await expect(said).toContainText('Sent to Live site as a draft')
    })

    test('the section holds where it goes and how it is filed, and the dialog shows it', async ({ page, api }) => {
      await page.goto(`/briefs/${BRIEF_ID}`)
      const section = await openSection(page)
      await section.getByLabel('Status').selectOption('Pending review')
      await section.getByLabel('Categories').click()
      await section.getByRole('option', { name: 'Gutters' }).click()
      await section.getByLabel('Tags').fill('Rain')
      await section.getByRole('option', { name: 'Add “Rain” in WordPress' }).click()
      await expect(section.getByRole('button', { name: 'Remove Rain' })).toBeVisible()
      // This WordPress user may not make categories.
      await section.getByLabel('Categories').fill('Roofs')
      await expect(section.getByRole('paragraph').filter({ hasText: 'No other category matches.' })).toBeVisible()
      await expectNoPageOverflow(page)
      expect(api.publications[0].settings).toEqual({ post_type: 'post', status: 'pending', date: null, categories: [{ id: 3, name: 'Gutters' }], tags: [{ id: 99, name: 'Rain' }] })
      await page.keyboard.press('Escape')
      if (width === 390) await page.getByRole('button', { name: 'Hide brief' }).click()
      await page.getByRole('button', { name: 'Send to WordPress' }).click()
      const dialog = page.getByRole('dialog', { name: 'Send to WordPress' })
      for (const text of ['Pending review', 'Gutters', 'Rain']) await expect(dialog.getByText(text, { exact: true })).toBeVisible()
      // Nothing is changed there: it leads back to the pane.
      await expect(dialog.locator('input, select, textarea')).toHaveCount(0)
      await dialog.getByRole('button', { name: 'Change in Publishing' }).click()
      await expect(page.getByTestId('wordpress-section')).toBeVisible()
    })

    test('the history says who sent what', async ({ page, api }) => {
      api.publications = [publication('c1', { post: POST, sent_at: WHEN })]
      const row = { status: 'draft', link: POST.link, id: 'a1', at: WHEN, by: 'Sam Owner', site: 'Live site', action: 'create' as const, sending: false, error: '', left_out: {}, asked: '' as const }
      api.attempts = [row, { ...row, id: 'a2', link: '', error: 'The site says the image “a.png” is too big.' }]
      await page.goto(`/briefs/${BRIEF_ID}`)
      await (await openSection(page)).getByRole('button', { name: 'Publishing history' }).click()
      const dialog = page.getByRole('dialog', { name: 'Publishing history' })
      await expect(dialog).toContainText('Sam Owner')
      await expect(dialog).toContainText('“a.png” is too big')
      await dialog.getByRole('button', { name: 'What was sent' }).first().click()
      await expect(dialog.getByLabel('The content sent')).toContainText('<p>Words.</p>')
      await expectNoPageOverflow(page)
    })
  })
}

test('terms are picked by keyboard, the one typed first', async ({ page, api }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  api.connections = [connection()]
  api.terms.tags = [{ id: 1, name: 'Latest news' }, { id: 2, name: 'News' }, { id: 3, name: 'Roofs' }]
  await page.goto(`/briefs/${BRIEF_ID}`)
  const section = await openSection(page)
  const tags = section.getByLabel('Tags', { exact: true })
  await tags.fill('news')
  await expect(section.getByRole('listbox').getByRole('option')).toHaveCount(2)
  await tags.press('Enter')
  await expect(section.getByRole('button', { name: 'Remove News' })).toBeVisible()
  // The box keeps the focus throughout, and Escape closes the list alone, not the drawer.
  await expect(tags).toBeFocused()
  await tags.press('ArrowDown')
  await expect(section.getByRole('listbox').getByRole('option')).toHaveCount(2)
  await tags.press('ArrowDown')
  await tags.press('ArrowDown')
  await expect(section.getByRole('option', { name: 'Roofs' })).toHaveAttribute('aria-selected', 'true')
  await tags.press('Enter')
  await expect(section.getByRole('button', { name: 'Remove Roofs' })).toBeVisible()
  await section.getByRole('button', { name: 'Remove News' }).click()
  await expect(tags).toBeFocused()
  await tags.press('ArrowDown')
  await expect(section.getByRole('listbox')).toBeVisible()
  await tags.press('Escape')
  await expect(section.getByRole('listbox')).toHaveCount(0)
  await expect(tags).toBeVisible()
})

test('a tag that is slow to be made joins what was picked since, and a send waits for it', async ({ page, api }) => {
  api.connections = [connection()]
  api.terms.tags = [{ id: 3, name: 'Gutters' }]
  let made = () => {}
  const wait = new Promise<void>((resolve) => { made = resolve })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.route('**/api/publishing/connections/c1/terms', async (route) => { await wait; await route.fallback() })
  const section = await openSection(page)
  const tags = section.getByLabel('Tags', { exact: true })
  await tags.fill('Rain')
  await section.getByRole('option', { name: 'Add “Rain” in WordPress' }).click()
  await tags.fill('Gutt')
  await section.getByRole('option', { name: 'Gutters' }).click()
  // The pane is closed meanwhile.
  await page.getByRole('button', { name: 'Brief', exact: true }).click()
  await expect(section).toHaveCount(0)
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  // Not until the dialog can show it.
  const press = page.getByRole('dialog').getByRole('button', { name: /^(Send|Adding…)$/ })
  await expect(press).toBeDisabled()
  made()
  await expect(page.getByRole('dialog')).toContainText('Gutters, Rain')
  await press.click()
  await expect.poll(() => api.publishing.at(-1)?.path).toBe(`/publishing/briefs/${BRIEF_ID}/send`)
  expect((api.publishing.at(-1)?.body?.shown as { tags: { name: string }[] }).tags.map((t) => t.name)).toEqual(['Gutters', 'Rain'])
})

test('a tag that could not be added is said, and Enter takes only what is typed in full', async ({ page, api }) => {
  api.connections = [connection()]
  api.terms.tags = [{ id: 1, name: 'Rainwater' }]
  await page.goto(`/briefs/${BRIEF_ID}`)
  let down = true
  await page.route('**/api/publishing/connections/c1/terms**', (route) => (down ? route.fulfill({ status: 429, json: { detail: 'Other people are waiting.' } }) : route.fallback()))
  const section = await openSection(page)
  const tags = section.getByLabel('Tags', { exact: true })
  await tags.click()
  await expect(section.getByRole('alert')).toContainText('Other people are waiting.')
  down = false
  await tags.click()
  await expect(section.getByRole('option', { name: 'Rainwater' })).toBeVisible()
  await tags.fill('Rain')
  await expect(section.getByRole('option', { name: 'Add “Rain” in WordPress' })).toBeVisible()
  await tags.press('Enter')
  await expect(section.getByRole('button', { name: 'Remove Rainwater' })).toHaveCount(0)
  down = true
  await section.getByRole('option', { name: 'Add “Rain” in WordPress' }).click()
  await expect(section.getByRole('alert')).toContainText('“Rain” was not added. Other people are waiting.')
})

test('a send is followed even when the first look at it fails', async ({ page, api }) => {
  api.connections = [connection()]
  await page.goto(`/briefs/${BRIEF_ID}`)
  api.sends = [{ sending: false, progress: '', post: POST, sent_at: WHEN }]
  let failed = false
  await page.route(`**/api/publishing/briefs/${BRIEF_ID}`, (route) => {
    if (failed || !api.publishing.length) return route.fallback()
    failed = true
    return route.fulfill({ status: 502, body: '' })
  })
  await pressSend(page)
  await expect(page.getByRole('dialog')).toContainText('Sent as a draft')
  expect(failed).toBe(true)
})

test('a send someone else has started is followed to its end', async ({ page, api }) => {
  api.connections = [connection(), connection({ id: 'c2', name: 'Staging' })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  const section = await openSection(page)
  api.publications = [publication('c2', { sending: true, progress: 'Uploading' })]
  await section.getByLabel('Send to').selectOption('Staging')
  await expect(section.getByLabel('Status')).toBeDisabled()
  api.publications = [publication('c2', { post: POST, sent_at: WHEN })]
  await expect(section.getByLabel('Status')).toBeEnabled()
})

test('nothing is sent when an earlier choice could not be kept', async ({ page, api }) => {
  api.connections = [connection()]
  api.terms.tags = [{ id: 3, name: 'Gutters' }]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.route('**/api/publishing/briefs/*/settings', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500))
    if (route.request().postDataJSON().status) return route.fulfill({ status: 500, json: { detail: 'No.' } })
    await route.fallback()
  })
  const section = await openSection(page)
  await section.getByLabel('Status').selectOption('pending')
  await section.getByLabel('Tags', { exact: true }).fill('Gutt')
  await section.getByRole('option', { name: 'Gutters' }).click()
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Send', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('nothing was sent')
  expect(api.publishing.filter((p) => p.path.endsWith('/send'))).toEqual([])
})

const there = (more = {}) => publication('c1', { post: POST, sent_at: WHEN, ...more })
const asks = (why: 'changed' | 'unsure' | 'trashed' | 'deleted' | 'live', more = {}) => ({ sending: false, progress: '', asks: { why, version: 'a1b2', link: POST.link, keeps_versions: true, ...more } })
const done = { sending: false, progress: '', asks: null, post: POST }
const path = `/publishing/briefs/${BRIEF_ID}/send`

for (const width of [390, 1366]) {
  test(`an edit made in WordPress is overwritten only when chosen, at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 844 })
    api.connections = [connection()]
    api.publications = [there()]
    api.sends = [asks('changed')]
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.getByRole('button', { name: 'Update in WordPress' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('button', { name: 'Update', exact: true }).click()
    await expect(dialog.getByRole('alert')).toContainText('changed in WordPress after it was last sent')
    await expect(dialog).toContainText('WordPress keeps the text there now')
    await expectNoPageOverflow(page)
    // Cancel leaves it, and the question stays in reach.
    await dialog.getByRole('button', { name: 'Cancel' }).click()
    await expect(page.getByTestId('send-status')).toContainText('Not sent to Live site.')
    expect(api.publishing).toEqual([{ method: 'POST', path, body: { connection: 'c1', shown: SHOWN, revision: 3, live: false } }])
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Choose what to do' }).click()
    api.sends = [done]
    await dialog.getByRole('button', { name: 'Overwrite' }).click()
    await expect(dialog).toContainText('Sent as a draft')
    expect(api.publishing.at(-1)?.body).toEqual({ connection: 'c1', shown: SHOWN, revision: 3, overwrite: 'a1b2', live: false })
  })
}

test('or it is left alone, and a new draft made', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [there(asks('changed', { keeps_versions: false }))]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('WordPress has no old version of this post, so what is there now would be lost')
  // A failure keeps the choice for another try.
  api.sends = [{ sending: false, progress: '', error: 'WordPress was busy.' }]
  await dialog.getByRole('button', { name: 'Send as a new draft' }).click()
  await expect(dialog.getByRole('alert')).toContainText('WordPress was busy.')
  api.sends = [done]
  await dialog.getByRole('button', { name: 'Try again' }).click()
  await expect(dialog).toContainText('Sent as a draft')
  expect(api.publishing.map((p) => p.body)).toEqual([{ connection: 'c1', shown: SHOWN, revision: 3, as_new: true }, { connection: 'c1', shown: SHOWN, revision: 3, as_new: true }])
})

for (const why of ['trashed', 'deleted'] as const) {
  test(`a ${why} post leads to a new one`, async ({ page, api }) => {
    api.connections = [connection()]
    api.publications = [there()]
    api.sends = [asks(why)]
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.getByRole('button', { name: 'Update in WordPress' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('button', { name: 'Update', exact: true }).click()
    await expect(dialog.getByRole('button', { name: 'Overwrite' })).toHaveCount(0)
    await dialog.getByRole('button', { name: 'Send as a new post' }).click()
    await expect.poll(() => api.publishing.at(-1)?.body).toEqual({ connection: 'c1', shown: SHOWN, revision: 3, as_new: true })
  })
}

test('a post that may have been changed is asked about the same way', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [there(asks('unsure'))]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('alert')).toContainText('can’t tell whether the post was changed')
  await expect(dialog.getByRole('button', { name: 'Send as a new draft' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Overwrite' }).click()
  await expect.poll(() => api.publishing.at(-1)?.body).toMatchObject({ overwrite: 'a1b2' })
})

test('a live page is named before it is changed, and keeps its status', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [there({ post: { ...POST, status: 'publish', link: 'https://example.com/clean-gutters/' } })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  const section = await openSection(page)
  await expect(section.getByLabel('Status')).toBeDisabled()
  await page.getByRole('button', { name: 'Update in WordPress' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('This post is live at example.com/clean-gutters. Updating it changes that page at once.')
  await expect(dialog).toContainText('Stays published')
  await dialog.getByRole('button', { name: 'Update the live page' }).click()
  await expect.poll(() => api.publishing.at(-1)?.body).toEqual({ connection: 'c1', shown: SHOWN, revision: 3, live: true })
})

for (const width of [390, 1366]) {
  test(`a post is scheduled by the site’s clock, and confirmed, at ${width} px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 844 })
    api.connections = [connection()]
    await page.goto(`/briefs/${BRIEF_ID}`)
    const section = await openSection(page)
    await section.getByLabel('Status').selectOption('Scheduled')
    await expect(section).toContainText('By the site’s clock: Auckland time.')
    await section.getByLabel('Goes live').fill('2027-01-05T09:00')
    await section.getByLabel('Goes live').blur()
    await expect.poll(() => api.publications[0]?.settings.date).toBe('2027-01-05T09:00')
    await expectNoPageOverflow(page)
    if (width === 390) await page.getByRole('button', { name: 'Hide brief' }).click()
    await page.getByRole('button', { name: 'Send to WordPress' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByTestId('going-live')).toHaveText(/WordPress will publish it on Live site on Tuesday,? 5 January 2027 at 9:00.am, Auckland time, at example\.com\/news\/[a-z-]+\./)
    await expectNoPageOverflow(page)
    api.sends = [{ sending: false, progress: '', post: { ...POST, status: 'future', date: '2027-01-05T09:00' } }]
    await dialog.getByRole('button', { name: 'Schedule', exact: true }).click()
    await expect(dialog).toContainText(/Sent, scheduled for Tuesday,? 5 January 2027/)
    expect(api.publishing.at(-1)?.body).toEqual({ connection: 'c1', shown: { ...SHOWN, status: 'future', date: '2027-01-05T09:00' }, revision: 3, live: false })
    await dialog.getByRole('button', { name: 'Done' }).click()
    await expect(page.getByTestId('send-status')).toContainText(/Sent to Live site, scheduled for Tuesday/)
    await expectNoPageOverflow(page)
  })
}

test('publishing names the site and address first, even on another try', async ({ page, api }) => {
  api.connections = [connection()]
  api.address = ''
  api.publications = [publication('c1', { settings: { ...SHOWN, status: 'publish' }, error: 'WordPress was busy.' })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByTestId('send-status').getByRole('button', { name: 'Try again' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('going-live')).toContainText('This publishes it on Live site at once, for anyone to see, at an address WordPress will choose.')
  expect(api.publishing).toEqual([])
  await dialog.getByRole('button', { name: 'Try again' }).click()
  await expect.poll(() => api.publishing.at(-1)?.body).toEqual({ connection: 'c1', shown: { ...SHOWN, status: 'publish' }, revision: 3 })
})

test('overwriting says where and when it goes live, before it can be pressed', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [publication('c1', {
    settings: { ...SHOWN, status: 'future', date: '2027-01-05T09:00' },
    post: POST,
    asks: { why: 'changed', version: 'a1b2', link: POST.link, keeps_versions: true },
  })]
  let answer = () => {}
  const held = new Promise<void>((go) => { answer = go })
  await page.route('**/address?*', async (route) => { await held; await route.fallback() })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByTestId('send-status').getByRole('button', { name: 'Choose what to do' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('changed in WordPress')
  await expect(dialog.getByRole('button', { name: 'Overwrite' })).toBeDisabled()
  answer()
  await expect(dialog.getByTestId('going-live')).toHaveText(/WordPress will publish it on Live site on Tuesday,? 5 January 2027 at 9:00.am, Auckland time, at example\.com\//)
  await expect(dialog.getByRole('button', { name: 'Overwrite' })).toBeEnabled()
})

test('the address is looked up again when the post was changed in WordPress', async ({ page, api }) => {
  api.connections = [connection()]
  api.address = 'https://example.com/old/'
  api.publications = [publication('c1', { settings: { ...SHOWN, status: 'publish' }, post: POST })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Update in WordPress' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('going-live')).toContainText('example.com/old')
  api.address = 'https://example.com/theirs/'
  api.sends = [{ sending: false, progress: '', asks: { why: 'changed', version: 'a1b2', link: POST.link, keeps_versions: true } }]
  await dialog.getByRole('button', { name: 'Publish now' }).click()
  await expect(dialog).toContainText('changed in WordPress')
  await expect(dialog.getByTestId('going-live')).toContainText('example.com/theirs')
})

test('a time has to be chosen before it can be scheduled', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [publication('c1', { settings: { ...SHOWN, status: 'future' } })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Choose when it goes live in Publishing first.')
  await expect(dialog.getByRole('button', { name: 'Schedule' })).toBeDisabled()
})

test('only what a person may do is offered', async ({ page, api }) => {
  api.connections = [connection()]
  api.choice = { can_go_live: false }
  await page.goto(`/briefs/${BRIEF_ID}`)
  const statuses = (await openSection(page)).getByLabel('Status').getByRole('option')
  await expect(statuses).toHaveText(['Draft', 'Pending review'])
  // Nor when an owner or admin has chosen it.
  api.publications = [publication('c1', { settings: { ...SHOWN, status: 'publish' } })]
  await page.reload()
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Only owners and admins can publish live on this site')
  await expect(dialog.getByRole('button', { name: 'Publish now' })).toBeDisabled()
  // And what the site's own user may not do is offered to nobody.
  api.choice = { post_types: [{ type: 'post', name: 'Posts', taxonomies: [], can_publish: false }] }
  api.publications = []
  await page.reload()
  await expect((await openSection(page)).getByLabel('Status').getByRole('option')).toHaveText(['Draft', 'Pending review'])
})

test('a live page only an admin may change can’t be updated by others', async ({ page, api }) => {
  api.connections = [connection()]
  api.choice = { can_go_live: false }
  const post = { ...POST, status: 'publish', link: 'https://example.com/clean-gutters/' }
  api.publications = [there({ ...asks('live'), post })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Choose what to do' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Only owners and admins')
  await expect(dialog.getByRole('button', { name: 'Update the live page' })).toHaveCount(0)
})

test('with several sites, one is picked in the pane', async ({ page, api }) => {
  api.connections = [connection(), connection({ id: 'c2', name: 'Staging' })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await (await openSection(page)).getByLabel('Send to').selectOption('Staging')
  await pressSend(page)
  await expect(page.getByRole('dialog')).toContainText('Staging')
  await expect.poll(() => api.publishing.at(-1)).toEqual({ method: 'POST', path: `/publishing/briefs/${BRIEF_ID}/send`, body: { connection: 'c2', shown: SHOWN, revision: 3, live: false } })
})

test('a slug WordPress changed is offered, and taken only when asked', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [publication('c1', { post: { ...POST, slug: 'how-to-clean-gutters-2' }, sent_at: WHEN })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  const section = await openSection(page)
  await expect(section).toContainText('WordPress changed the slug to how-to-clean-gutters-2')
  const slug = page.getByRole('textbox', { name: 'Slug' })
  await expect(slug).not.toHaveValue('how-to-clean-gutters-2')
  await section.getByRole('button', { name: 'Use this' }).click()
  await expect(slug).toHaveValue('how-to-clean-gutters-2')
  await expect(section).not.toContainText('WordPress changed the slug')
})

test('SEO fields the site can’t take can be copied', async ({ page, api, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  api.connections = [connection()]
  api.choice = { seo: 'no' }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Publishing', exact: true }).click()
  await page.getByTestId('properties-pane').getByRole('button', { name: /In search results/ }).click()
  await page.getByRole('textbox', { name: 'SEO title' }).fill('A title to copy')
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Copy SEO title' }).click()
  await expect(page.getByRole('dialog').getByText('Copied')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('A title to copy')
})

for (const width of [390, 1366]) {
  test(`at ${width} px the social fields are listed before they are sent, and named when the site can’t take them`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 844 })
    api.connections = [connection()]
    api.withImages = true
    await page.goto(`/briefs/${BRIEF_ID}`)
    // Left blank, they aren't sent, so they aren't listed.
    await page.getByRole('button', { name: 'Send to WordPress' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toContainText('Excerpt')
    await expect(dialog).not.toContainText('Social')
    await page.keyboard.press('Escape')

    if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await page.getByRole('button', { name: 'Publishing', exact: true }).click()
    const social = page.getByTestId('social-sharing')
    await social.getByRole('button', { name: 'Social sharing' }).click()
    await social.getByRole('textbox', { name: 'Social title' }).fill('Your gutters are full')
    await social.getByRole('radio', { name: 'Choose an image' }).check()
    await social.getByRole('button', { name: 'Use A clean downpipe' }).click()
    await expect.poll(() => api.savedDraft?.properties?.social.image.mode).toBe('chosen')
    if (width < 1024) await page.getByRole('button', { name: 'Hide brief' }).click()
    await page.getByRole('button', { name: 'Send to WordPress' }).click()
    await expect(dialog).toContainText('Social title')
    await expect(dialog).toContainText('Your gutters are full')
    await expect(dialog).not.toContainText('Social description')
    await expect(dialog.getByRole('img', { name: 'Social image' })).toBeVisible()
    await expectNoPageOverflow(page)
    await page.screenshot({ path: `test-results/send/social-${width}.png` })
    await page.keyboard.press('Escape')

    api.choice = { seo: 'no' }
    await page.reload()
    await page.getByRole('button', { name: 'Send to WordPress' }).click()
    await expect(dialog).toContainText('no SEO plugin that takes the social title and social image. Add them by hand.')
    await expect(dialog.getByRole('button', { name: 'Copy social title' })).toBeVisible()
    await expectNoPageOverflow(page)
    await page.screenshot({ path: `test-results/send/social-none-${width}.png` })
  })
}

test('a draft that is not saved is not sent', async ({ page, api }) => {
  api.connections = [connection()]
  api.failSaves = true
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.type('More words. ')
  await pressSend(page)
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('nothing was sent', { timeout: 20_000 })
  expect(api.publishing).toEqual([])
})

test('with no site connected, only owners and admins are told where to add one', async ({ page, api }) => {
  for (const [role, count] of [['owner', 1], ['member', 0]] as const) {
    api.role = role
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByRole('button', { name: 'Export' })).toBeVisible()
    await page.getByRole('button', { name: 'Publishing', exact: true }).click()
    await expect(page.getByTestId('properties-pane')).toBeVisible()
    await expect(page.getByTestId('wordpress-section')).toHaveCount(count)
    await expect(page.getByRole('button', { name: 'Send to WordPress' })).toHaveCount(0)
  }
})

test('a viewer sees the site, status and link only, and a guest nothing', async ({ page, api }) => {
  api.connections = [connection()]
  api.seen = [{ site: 'Live site', status: 'draft', link: POST.link }]
  api.role = 'viewer'
  await page.goto(`/briefs/${BRIEF_ID}`)
  const section = await openSection(page)
  await expect(section).toContainText('Live site · Draft')
  await expect(section.getByRole('link', { name: 'View the post' })).toHaveAttribute('href', POST.link)
  await expect(section.locator('input, select')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Send to WordPress' })).toHaveCount(0)

  api.role = 'guest'
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Publishing', exact: true }).click()
  await expect(page.getByTestId('properties-pane')).toBeVisible()
  await expect(page.getByTestId('wordpress-section')).toHaveCount(0)
})
