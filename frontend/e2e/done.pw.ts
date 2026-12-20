import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectNoPageOverflow, PHONES, test } from './fixtures.ts'

test('a draft can be marked done, shows who and when, and can be undone', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const mark = page.getByRole('button', { name: 'Mark as done' })
  await expect(page.getByTestId('done-status')).toHaveCount(0)
  await mark.click()

  await expect.poll(() => api.done?.by).toBe('Sam Owner')
  const status = page.getByTestId('done-status')
  await expect(status).toContainText('Done · Sam Owner, Just now')
  await expect(status).not.toContainText('Edited since done')
  const done = page.getByRole('button', { name: 'Done', exact: true })
  await expect(done).toHaveAttribute('aria-pressed', 'true')

  // Writing in a done draft keeps it done, and says so.
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' More words.')
  await expect(status).toContainText('Edited since done')
  await expect(done).toHaveAttribute('aria-pressed', 'true')

  await done.click()
  await expect.poll(() => api.done).toBeNull()
  await expect(page.getByTestId('done-status')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Mark as done' })).toHaveAttribute('aria-pressed', 'false')
})

test('a draft with changes that did not save is not marked done', async ({ page, api }) => {
  api.failSaves = true
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' More words.')
  await page.getByRole('button', { name: 'Mark as done' }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'not saved yet' })).toBeVisible()
  expect(api.done).toBeNull()
  await expect(page.getByRole('button', { name: 'Mark as done' })).toHaveAttribute('aria-pressed', 'false')
})

test('a done draft is still there after a reload', async ({ page, api }) => {
  api.done = { at: new Date().toISOString(), by: 'Kim Writer', edited_since: true }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByTestId('done-status')).toContainText('Done · Kim Writer')
  await expect(page.getByTestId('done-status')).toContainText('Edited since done')
})

test('the list shows a Done pill and a Done tab that filters to done briefs', async ({ page, api }) => {
  api.done = { at: new Date().toISOString(), by: 'Sam Owner', edited_since: false }
  await page.goto('/briefs')
  const rows = page.getByRole('region', { name: 'Briefs list' })
  await expect(rows.locator('[data-col="status"].tag', { hasText: 'Done' })).toHaveCount(1)
  const tab = page.getByRole('button', { name: /^Done\s*1$/ })
  await tab.click()
  await expect(tab).toHaveAttribute('aria-pressed', 'true')
  await expect(rows.getByRole('link')).toHaveCount(1)
  await expect(page).toHaveURL(/state=done/)
})

test('a view-only link sees the status but has no button', async ({ page, api }) => {
  api.done = { at: new Date().toISOString(), by: 'Sam Owner', edited_since: false }
  await page.goto(`/s/${VIEW_TOKEN}`)
  await expect(page.getByTestId('done-status')).toContainText('Done · Sam Owner')
  await expect(page.getByRole('button', { name: /Mark as done|^Done$/ })).toHaveCount(0)
})

for (const width of PHONES) {
  test(`marked done at ${width} px nothing overflows`, async ({ page, api }) => {
    api.done = { at: new Date().toISOString(), by: 'Sam Owner', edited_since: true }
    await page.setViewportSize({ width, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(page.getByTestId('done-status')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Done', exact: true })).toBeVisible()
    await expectNoPageOverflow(page)
  })
}
