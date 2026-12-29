import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// Phone, tablet and desktop (decision 0045).
const SIZES = [
  { name: 'phone', width: 390, height: 844 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'desktop', width: 1366, height: 768 },
] as const

for (const size of SIZES) {
  test(`at ${size.name} width the slug is set from the keyword, saved, and shown when the fields fold`, async ({ page, api }) => {
    await page.setViewportSize({ width: size.width, height: size.height })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const fields = page.getByRole('region', { name: 'SEO title and meta description' })
    const slug = fields.getByRole('textbox', { name: 'Slug' })
    await expect(slug).toHaveValue('')
    // The keyword's slug is the placeholder, and the button fills it in.
    await expect(slug).toHaveAttribute('placeholder', 'how-to-clean-gutters')
    await fields.getByRole('button', { name: 'Use the keyword' }).click()
    await expect(slug).toHaveValue('how-to-clean-gutters')
    await expect(fields.getByRole('button', { name: 'Use the keyword' })).toHaveCount(0)
    await expect.poll(() => api.savedDraft?.slug).toBe('how-to-clean-gutters')

    // What is typed stays as typed, and is saved as a slug. It is made into one when the field loses focus.
    await slug.fill('')
    await slug.pressSequentially('Best Gutter Guards ')
    await expect(slug).toHaveValue('Best Gutter Guards ')
    await expect.poll(() => api.savedDraft?.slug).toBe('best-gutter-guards')
    await slug.blur()
    await expect(slug).toHaveValue('best-gutter-guards')

    await expectNoPageOverflow(page)
    await page.screenshot({ path: `test-results/slug/open-${size.name}.png` })

    // Folded, the summary shows the slug and it is read with the lengths.
    await fields.getByRole('button', { name: 'Hide SEO title and meta description' }).click()
    const line = fields.getByRole('button', { name: 'Show SEO title and meta description' })
    await expect(line).toContainText('/best-gutter-guards')
    await expect(line).toHaveAccessibleDescription(/\/best-gutter-guards/)
    await expectNoPageOverflow(page)
    await page.screenshot({ path: `test-results/slug/folded-${size.name}.png` })

    // It is still there after a reload.
    await page.reload()
    await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
    await expect(fields.getByRole('button', { name: 'Show SEO title and meta description' })).toContainText('/best-gutter-guards')
  })
}

test('the slug field is reachable and usable from the keyboard', async ({ page }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  await fields.getByRole('textbox', { name: 'Meta description' }).focus()
  // The button sits beside the label, ahead of the field it fills.
  await page.keyboard.press('Tab')
  await expect(fields.getByRole('button', { name: 'Use the keyword' })).toBeFocused()
  await page.keyboard.press('Enter')
  const slug = fields.getByRole('textbox', { name: 'Slug' })
  await expect(slug).toHaveValue('how-to-clean-gutters')
  // The button is gone once it has done its job, and Tab goes on to the field.
  await expect(fields.getByRole('button', { name: 'Use the keyword' })).toHaveCount(0)
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Tab')
  await expect(slug).toBeFocused()
})

test('a view-only link shows the slug and cannot change it', async ({ page }) => {
  await page.goto(`/s/${VIEW_TOKEN}`)
  const slug = page.getByRole('textbox', { name: 'Slug' })
  await expect(slug).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Use the keyword' })).toHaveCount(0)
})

test('the keyboard stays on the slug after Use the keyword, and editing mid-slug leaves the cursor alone', async ({ page }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  const slug = fields.getByRole('textbox', { name: 'Slug' })
  await fields.getByRole('button', { name: 'Use the keyword' }).click()
  await expect(slug).toBeFocused()
  await slug.fill('best-guards')
  await slug.evaluate((el: HTMLInputElement) => el.setSelectionRange(5, 5))
  await page.keyboard.type('Gutter ')
  await expect(slug).toHaveValue('best-Gutter guards')
  await page.keyboard.type('X')
  await expect(slug).toHaveValue('best-Gutter Xguards')
})

test('a slug that cannot be made from what was typed is named and not saved', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  const slug = fields.getByRole('textbox', { name: 'Slug' })
  await slug.fill('good-one')
  await expect.poll(() => api.savedDraft?.slug).toBe('good-one')
  await slug.fill('!!!')
  await expect(fields).toContainText('at least one letter or number')
  await expect(slug).toHaveAttribute('aria-invalid', 'true')
  // Something else changed in the draft goes up without it, so the saved slug stays.
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' More.')
  await expect.poll(() => api.savedDraft?.doc && JSON.stringify(api.savedDraft.doc)).toContain('More.')
  expect(api.savedDraft?.slug).toBeUndefined()
  await slug.fill('fixed')
  await expect(fields).not.toContainText('at least one letter or number')
  await expect.poll(() => api.savedDraft?.slug).toBe('fixed')
})

test('a long slug is cut at 200 characters when it is made into one', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const slug = page.getByRole('region', { name: 'SEO title and meta description' }).getByRole('textbox', { name: 'Slug' })
  await slug.fill('b'.repeat(250))
  await slug.blur()
  await expect(slug).toHaveValue('b'.repeat(200))
  await expect.poll(() => api.savedDraft?.slug).toBe('b'.repeat(200))
})

test('a slug of only spaces or a hyphen keeps the last saved slug, and only an empty field clears it', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  const slug = fields.getByRole('textbox', { name: 'Slug' })
  await slug.fill('keep-me')
  await expect.poll(() => api.savedDraft?.slug).toBe('keep-me')
  for (const bad of ['   ', '-']) {
    await slug.fill(bad)
    await expect(fields).toContainText('at least one letter or number')
  }
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' Later.')
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc)).toContain('Later.')
  expect(api.savedDraft?.slug).toBeUndefined()
  await slug.fill('')
  await expect(fields).not.toContainText('at least one letter or number')
  await expect.poll(() => api.savedDraft?.slug).toBe('')
})

test('a slug the server will not take does not stop the rest saving, and the field says why', async ({ page, api }) => {
  api.slugRefusal = 'The slug can use lower case letters, digits and hyphens only, with no hyphen at either end or doubled'
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  const slug = fields.getByRole('textbox', { name: 'Slug' })
  await slug.fill('a\u0378b')
  await fields.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning')
  // The title was saved, the slug was not, and the writer is told in the slug's own note.
  await expect.poll(() => api.savedDraft?.slug).toBe('')
  const note = fields.getByRole('alert')
  await expect(note).toContainText('The slug can use lower case letters')
  await expect(note).toContainText('This slug was not saved, so the last saved slug stays.')
  await expect(slug).toHaveAttribute('aria-invalid', 'true')
  // Folded, the line still says the slug was not saved.
  await fields.getByRole('button', { name: 'Hide SEO title and meta description' }).click()
  await expect(fields.getByRole('button', { name: 'Show SEO title and meta description' })).toContainText('Slug not saved')
  await fields.getByRole('button', { name: 'Show SEO title and meta description' }).click()
  await expect(page.getByRole('status').filter({ hasText: /^Saved · \d/ })).toBeVisible()
  // Typing again takes the note away until the next save answers.
  api.slugRefusal = null
  await slug.fill('gutter-cleaning')
  await expect.poll(() => api.savedDraft?.slug).toBe('gutter-cleaning')
  await expect(fields.getByRole('alert')).toHaveCount(0)
})

test('a save the server refuses outright is sent once, and the page says why', async ({ page, api }) => {
  api.refuseDrafts = 'The draft is too long'
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  await fields.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning')
  await expect(page.getByRole('status').filter({ hasText: 'Not saved: The draft is too long' })).toBeVisible()
  const sent = api.draftSaves
  await page.waitForTimeout(7000)
  expect(api.draftSaves).toBe(sent)
  // The next change tries again, and a draft that is accepted shows as saved.
  api.refuseDrafts = null
  await fields.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning guide')
  await expect(page.getByRole('status').filter({ hasText: /^Saved · \d/ })).toBeVisible()
})

test('a refusal that arrives after the slug was changed is not shown under the new slug', async ({ page, api }) => {
  api.slugRefusal = 'The slug can use lower case letters, digits and hyphens only'
  api.draftDelay = 1500
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  const slug = fields.getByRole('textbox', { name: 'Slug' })
  await slug.fill('a\u0378b')
  await expect.poll(() => api.draftSaves).toBe(1)
  // The save is on its way: the slug is corrected before its answer comes back.
  await slug.fill('gutter')
  // The second save only goes once the first is answered, and the server would take this one.
  await expect.poll(() => api.draftSaves).toBe(2)
  api.slugRefusal = null
  // Looked at once: a wrong note would go again when the second save is answered.
  await page.waitForTimeout(300)
  expect(await fields.getByRole('alert').count()).toBe(0)
})
