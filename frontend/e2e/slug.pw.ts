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

    // Typing keeps to the rules: lower case, hyphens for spaces. A hyphen at the end is not saved.
    await slug.fill('')
    await slug.pressSequentially('Best Gutter Guards ')
    await expect(slug).toHaveValue('best-gutter-guards-')
    await expect.poll(() => api.savedDraft?.slug).toBe('best-gutter-guards')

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

test('the keyboard stays on the slug after Use the keyword, and editing mid-slug keeps the cursor', async ({ page }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  const slug = fields.getByRole('textbox', { name: 'Slug' })
  await fields.getByRole('button', { name: 'Use the keyword' }).click()
  await expect(slug).toBeFocused()
  await slug.fill('bestguards')
  await slug.evaluate((el: HTMLInputElement) => el.setSelectionRange(4, 4))
  await page.keyboard.type(' gutter ')
  await expect(slug).toHaveValue('best-gutter-guards')
  await page.keyboard.type('X')
  await expect(slug).toHaveValue('best-gutter-xguards')
})

test('a space typed mid-slug that changes nothing keeps the cursor', async ({ page }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const slug = page.getByRole('region', { name: 'SEO title and meta description' }).getByRole('textbox', { name: 'Slug' })
  await slug.fill('ab-cd')
  await slug.evaluate((el: HTMLInputElement) => el.setSelectionRange(2, 2))
  await page.keyboard.type(' ')
  await expect(slug).toHaveValue('ab-cd')
  await page.keyboard.type('X')
  await expect(slug).toHaveValue('ab-xcd')
})

test('at the length limit an insertion is refused, not taken from the end', async ({ page }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const slug = page.getByRole('region', { name: 'SEO title and meta description' }).getByRole('textbox', { name: 'Slug' })
  const full = `${'a'.repeat(199)}z`
  await slug.fill(full)
  await slug.evaluate((el: HTMLInputElement) => el.setSelectionRange(100, 100))
  await page.keyboard.type('x')
  await expect(slug).toHaveValue(full)
  // The cursor stays where it was, so Backspace takes the letter before it, not the end.
  await page.keyboard.press('Backspace')
  await expect(slug).toHaveValue(`${'a'.repeat(99)}${'a'.repeat(99)}z`)
})

test('text added at the end of a short slug is cut where it is added', async ({ page }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  const slug = page.getByRole('region', { name: 'SEO title and meta description' }).getByRole('textbox', { name: 'Slug' })
  await slug.fill('b'.repeat(250))
  await expect(slug).toHaveValue('b'.repeat(200))
})
