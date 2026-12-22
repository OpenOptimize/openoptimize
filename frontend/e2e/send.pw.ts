import { BRIEF_ID, connection, publication } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'
import type { Page } from '@playwright/test'

// Sending a draft to WordPress from the editor (#263), and the section that says where it goes (#252).

const POST = { link: 'https://example.com/?p=41', edit_link: 'https://example.com/wp-admin/post.php?post=41&action=edit', status: 'draft', slug: 'how-to-clean-gutters', asked_slug: 'how-to-clean-gutters' }
const WHEN = '2026-12-22T09:00:00Z'

/** The WordPress section, in the drawer on a phone. */
async function openSection(page: Page) {
  if (page.viewportSize()!.width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await page.getByRole('button', { name: 'Properties', exact: true }).click()
  const section = page.getByTestId('wordpress-section')
  await section.scrollIntoViewIfNeeded()
  return section
}
const pressSend = async (page: Page) => {
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Send', exact: true }).click()
}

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
      // Sending it again is not offered: it is there.
      await expect(page.getByRole('button', { name: 'Send to WordPress' })).toHaveCount(0)
      expect(api.publishing).toEqual([{ method: 'POST', path: `/publishing/briefs/${BRIEF_ID}/send`, body: { connection: 'c1' } }])
      await expectNoPageOverflow(page)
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
      await section.getByRole('button', { name: 'Gutters' }).click()
      await section.getByLabel('Tags').fill('Rain')
      await section.getByRole('button', { name: 'Add “Rain” in WordPress' }).click()
      await expect(section.getByRole('button', { name: 'Remove Rain' })).toBeVisible()
      // This WordPress user may not make categories.
      await section.getByLabel('Categories').fill('Roofs')
      await expect(section.getByText('No other category matches.')).toBeVisible()
      await expectNoPageOverflow(page)
      expect(api.publications[0].settings).toEqual({ post_type: 'post', status: 'pending', categories: [{ id: 3, name: 'Gutters' }], tags: [{ id: 99, name: 'Rain' }] })
      await page.keyboard.press('Escape')
      if (width === 390) await page.getByRole('button', { name: 'Hide brief' }).click()
      await page.getByRole('button', { name: 'Send to WordPress' }).click()
      const dialog = page.getByRole('dialog', { name: 'Send to WordPress' })
      for (const text of ['Pending review', 'Gutters', 'Rain']) await expect(dialog.getByText(text, { exact: true })).toBeVisible()
      // Nothing is changed there: it leads back to the pane.
      await expect(dialog.locator('input, select, textarea')).toHaveCount(0)
      await dialog.getByRole('button', { name: 'Change in Properties' }).click()
      await expect(page.getByTestId('wordpress-section')).toBeVisible()
    })

    test('the history says who sent what', async ({ page, api }) => {
      api.publications = [publication('c1', { post: POST, sent_at: WHEN })]
      const row = { status: 'draft', link: POST.link, id: 'a1', at: WHEN, by: 'Sam Owner', site: 'Live site', action: 'create' as const, sending: false, error: '', left_out: {} }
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

test('with several sites, one is picked in the pane', async ({ page, api }) => {
  api.connections = [connection(), connection({ id: 'c2', name: 'Staging' })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await (await openSection(page)).getByLabel('Send to').selectOption('Staging')
  await pressSend(page)
  await expect(page.getByRole('dialog')).toContainText('Staging')
  await expect.poll(() => api.publishing.at(-1)).toEqual({ method: 'POST', path: `/publishing/briefs/${BRIEF_ID}/send`, body: { connection: 'c2' } })
})

test('a slug WordPress changed is offered, and taken only when asked', async ({ page, api }) => {
  api.connections = [connection()]
  api.publications = [publication('c1', { post: { ...POST, slug: 'how-to-clean-gutters-2' }, sent_at: WHEN })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  const section = await openSection(page)
  await expect(section).toContainText('WordPress made it how-to-clean-gutters-2')
  const slug = page.getByRole('textbox', { name: 'Slug' })
  await expect(slug).not.toHaveValue('how-to-clean-gutters-2')
  await section.getByRole('button', { name: 'Use this' }).click()
  await expect(slug).toHaveValue('how-to-clean-gutters-2')
  await expect(section).not.toContainText('WordPress made it')
})

test('SEO fields the site can’t take can be copied', async ({ page, api, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  api.connections = [connection()]
  api.choice = { seo: 'no' }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Properties', exact: true }).click()
  await page.getByTestId('properties-pane').getByRole('button', { name: /In search results/ }).click()
  await page.getByRole('textbox', { name: 'SEO title' }).fill('A title to copy')
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Copy SEO title' }).click()
  await expect(page.getByRole('dialog').getByText('Copied')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('A title to copy')
})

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
    await page.getByRole('button', { name: 'Properties', exact: true }).click()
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
  await page.getByRole('button', { name: 'Properties', exact: true }).click()
  await expect(page.getByTestId('properties-pane')).toBeVisible()
  await expect(page.getByTestId('wordpress-section')).toHaveCount(0)
})
