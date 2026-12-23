import { BRIEF_ID, connection } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Sending a draft to WordPress from the editor (#263).

const POST = { link: 'https://example.com/?p=41', edit_link: 'https://example.com/wp-admin/post.php?post=41&action=edit', status: 'draft', slug: 'a-post' }

for (const width of [390, 1366]) {
  test.describe(`at ${width} px`, () => {
    test.beforeEach(async ({ page, api }) => {
      await page.setViewportSize({ width, height: 844 })
      api.connections = [connection()]
    })

    test('a draft is sent, and each step shows', async ({ page, api }) => {
      api.sends = [{ progress: 'Uploading 1 of 3 images' }, { sending: false, progress: '', post: POST, left_out: { seo: ['title', 'description'] } }]
      await page.goto(`/briefs/${BRIEF_ID}`)
      await page.getByRole('button', { name: 'Send to WordPress' }).click()
      const said = page.getByTestId('send-status')
      await expect(said).toContainText('Sending to Live site · Uploading 1 of 3 images')
      await expectNoPageOverflow(page)
      await expect(said).toContainText('Sent to Live site as a draft')
      await expect(said).toContainText('did not keep the SEO title and meta description')
      await expect(said.getByRole('link', { name: 'Open in WordPress' })).toHaveAttribute('href', POST.edit_link)
      // Sending it again is not offered: it is there.
      await expect(page.getByRole('button', { name: 'Send to WordPress' })).toHaveCount(0)
      expect(api.publishing).toEqual([{ method: 'POST', path: `/publishing/briefs/${BRIEF_ID}/send`, body: { connection: 'c1' } }])
      await expectNoPageOverflow(page)
    })

    test('what went wrong is shown, and can be tried again', async ({ page, api }) => {
      api.sends = [{ sending: false, progress: '', error: 'The WordPress site took too long to answer. OpenOptimize tried 3 times. Try again later.' }]
      await page.goto(`/briefs/${BRIEF_ID}`)
      await page.getByRole('button', { name: 'Send to WordPress' }).click()
      const said = page.getByTestId('send-status')
      await expect(said).toContainText('Not sent to Live site. The WordPress site took too long to answer.')
      await expectNoPageOverflow(page)
      api.sends = [{ sending: false, progress: '', post: POST }]
      await said.getByRole('button', { name: 'Try again' }).click()
      await expect(said).toContainText('Sent to Live site as a draft')
    })
  })
}

test('with several sites, one is chosen', async ({ page, api }) => {
  api.connections = [connection(), connection({ id: 'c2', name: 'Staging' })]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await page.getByRole('button', { name: 'Staging' }).click()
  await expect(page.getByTestId('send-status')).toContainText('Sending to Staging')
  expect(api.publishing[0].body).toEqual({ connection: 'c2' })
})

test('a draft that is not saved is not sent', async ({ page, api }) => {
  api.connections = [connection()]
  api.failSaves = true
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.tiptap').first().click()
  await page.keyboard.type('More words. ')
  await page.getByRole('button', { name: 'Send to WordPress' }).click()
  await expect(page.getByText('nothing was sent')).toBeVisible({ timeout: 20_000 })
  expect(api.publishing).toEqual([])
})

test('there is no button with nowhere to send to, nor for people who can’t', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByRole('button', { name: 'Export' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Send to WordPress' })).toHaveCount(0)
  api.connections = [connection()]
  for (const role of ['viewer', 'guest'] as const) {
    api.role = role
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByRole('button', { name: 'Export' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Send to WordPress' })).toHaveCount(0)
  }
})
