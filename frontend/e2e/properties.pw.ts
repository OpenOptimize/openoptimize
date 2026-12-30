import type { Page } from '@playwright/test'
import { BRIEF_ID, IMAGE_NEW, IMAGE_ONE, IMAGE_TWO, VIEW_TOKEN, connection } from './mock-api.ts'
import { box, expect, expectNoPageOverflow, reachable, test, within } from './fixtures.ts'

// Phone, tablet and desktop (decision 0045). Under 1024 px the side panel is a drawer.
const SIZES = [
  { name: 'phone', width: 390, height: 844 },
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'desktop', width: 1366, height: 768 },
] as const

/** The side panel, opened where it is a drawer. */
async function openPanel(page: Page, width: number) {
  if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
}

for (const size of SIZES) {
  test(`at ${size.name} width the Publishing pane shows the preview, the featured image and the excerpt, and saves them`, async ({ page, api }) => {
    api.withImages = true
    api.siteHost = 'example.com.au'
    await page.setViewportSize({ width: size.width, height: size.height })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await openPanel(page, size.width)

    // The switch starts on Brief.
    const switcher = page.getByRole('group', { name: 'Show in the side panel' })
    await expect(switcher.getByRole('button', { name: 'Brief' })).toHaveAttribute('aria-pressed', 'true')
    await switcher.getByRole('button', { name: 'Publishing' }).click()
    const pane = page.getByRole('complementary', { name: 'Publishing' })
    await expect(pane.getByTestId('properties-pane')).toBeVisible()

    // In search results: the site's host, the slug, the title and the description as they stand.
    const fields = page.getByRole('region', { name: 'SEO title and meta description' })
    await expect(pane.getByRole('button', { name: /In search results/ })).toContainText('example.com.au')
    const preview = pane.getByRole('button', { name: /In search results/ })
    // Until a title is written, the keyword stands in for it.
    await expect(preview).toContainText('how to clean gutters')
    await fields.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning, step by step')
    await fields.getByRole('textbox', { name: 'Meta description' }).fill('Clear a gutter safely.')
    await fields.getByRole('textbox', { name: 'Slug' }).fill('gutter-cleaning')
    await expect(preview).toContainText('example.com.au › gutter-cleaning')
    await expect(preview).toContainText('Gutter cleaning, step by step')
    await expect(preview).toContainText('Clear a gutter safely.')
    // Past the length to aim for, both are cut as Google cuts them.
    await fields.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning step by step '.repeat(4))
    await fields.getByRole('textbox', { name: 'Meta description' }).fill('Clear a gutter safely from the ground. '.repeat(8))
    await expect(preview.getByText(/^Gutter cleaning.* \.\.\.$/)).toBeVisible()
    await expect(preview.getByText(/^Clear a gutter.* \.\.\.$/)).toBeVisible()
    await fields.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning, step by step')
    await fields.getByRole('textbox', { name: 'Meta description' }).fill('Clear a gutter safely.')

    // The featured image is the draft's first, and its alt text comes from the draft.
    await expect(pane.getByRole('radio', { name: 'First image in the draft (automatic)' })).toBeChecked()
    await expect(pane.getByTestId('featured-image')).toHaveAttribute('src', `/api/uploads/${IMAGE_ONE}`)
    const alt = pane.getByRole('textbox', { name: 'Alt text' })
    await expect(alt).toHaveValue('A gutter full of leaves')

    // Editing the alt text and the excerpt saves with the draft, in one save.
    await alt.fill('Leaves in a gutter')
    const excerpt = pane.getByRole('textbox', { name: 'Excerpt' })
    await excerpt.fill('Clear a gutter safely, from the downpipe back.')
    await expect(pane.getByText('46 characters')).toBeVisible()
    await expect.poll(() => api.savedDraft?.properties).toEqual({ excerpt: 'Clear a gutter safely, from the downpipe back.', featured: { mode: 'first', alt: 'Leaves in a gutter' }, social: { title: '', description: '', image: { mode: 'featured' } } })

    // Choosing another image of the draft, and then one uploaded just now.
    await pane.getByRole('radio', { name: 'Choose an image' }).check()
    await pane.getByRole('button', { name: 'Use A clean downpipe' }).click()
    await expect(pane.getByTestId('featured-image')).toHaveAttribute('src', `/api/uploads/${IMAGE_TWO}`)
    await expect.poll(() => api.savedDraft?.properties?.featured).toEqual({ mode: 'chosen', image: IMAGE_TWO, alt: 'Leaves in a gutter' })
    await pane.locator('input[type=file]').setInputFiles({ name: 'header.png', mimeType: 'image/png', buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64') })
    await expect(pane.getByTestId('featured-image')).toHaveAttribute('src', `/api/uploads/${IMAGE_NEW}`)
    await expect.poll(() => api.savedDraft?.properties?.featured.image).toBe(IMAGE_NEW)

    // None keeps the choice out of the save, and the image goes.
    await pane.getByRole('radio', { name: 'None' }).check()
    await expect(pane.getByTestId('featured-image')).toHaveCount(0)
    await expect.poll(() => api.savedDraft?.properties?.featured).toEqual({ mode: 'none', alt: 'Leaves in a gutter' })
    await pane.getByRole('radio', { name: 'First image in the draft (automatic)' }).check()

    await expectNoPageOverflow(page)
    await page.screenshot({ path: `test-results/properties/pane-${size.name}.png` })

    // The preview takes the person to the SEO fields above the draft, which are open and have the cursor.
    await pane.getByRole('button', { name: /In search results/ }).click()
    await expect(fields.getByRole('textbox', { name: 'SEO title' })).toBeFocused()
  })
}

for (const size of [SIZES[0], SIZES[2]]) {
  for (const colorScheme of ['light', 'dark'] as const) {
    test(`at ${size.name} width, ${colorScheme}, what a shared link shows can be previewed and changed`, async ({ page, api }) => {
      api.withImages = true
      api.siteHost = 'example.com.au'
      await page.emulateMedia({ colorScheme })
      await page.setViewportSize({ width: size.width, height: size.height })
      await page.goto(`/briefs/${BRIEF_ID}`)
      const seo = page.getByRole('region', { name: 'SEO title and meta description' })
      await seo.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning, step by step')
      await seo.getByRole('textbox', { name: 'Meta description' }).fill('Clear a gutter safely.')
      await openPanel(page, size.width)
      await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
      const social = page.getByRole('region', { name: 'Social sharing' })
      const fold = social.getByRole('button', { name: 'Social sharing' })
      await expect(fold).toHaveAttribute('aria-expanded', 'false')
      await fold.focus()
      await page.keyboard.press('Enter')
      await expect(fold).toHaveAttribute('aria-expanded', 'true')

      // Blank, it is the page's own title, description and featured image.
      const preview = social.getByRole('figure', { name: 'When shared' })
      await expect(preview).toContainText('example.com.au')
      await expect(preview).toContainText('Gutter cleaning, step by step')
      await expect(preview).toContainText('Clear a gutter safely.')
      await expect(preview.getByRole('img')).toHaveAttribute('src', `/api/uploads/${IMAGE_ONE}`)
      const shape = await box(preview.getByRole('img'))
      expect(shape.width / shape.height).toBeCloseTo(1.91, 1)
      await social.scrollIntoViewIfNeeded()
      await page.screenshot({ path: `test-results/properties/social-blank-${size.name}-${colorScheme}.png` })

      const title = social.getByRole('textbox', { name: 'Social title' })
      await expect(title).toHaveAttribute('placeholder', 'Gutter cleaning, step by step')
      await page.keyboard.press('Tab')
      await expect(title).toBeFocused()
      await page.keyboard.type('Your gutters are full')
      await social.getByRole('textbox', { name: 'Social description' }).fill('Clear them from the ground, one downpipe at a time. '.repeat(4))
      await expect(preview).toContainText('Your gutters are full')
      await expect(preview.getByText(/^Clear them.* \.\.\.$/)).toBeVisible()

      await social.getByRole('radio', { name: 'Choose an image' }).check()
      await social.getByRole('button', { name: 'Use A clean downpipe' }).click()
      await expect(preview.getByRole('img')).toHaveAttribute('src', `/api/uploads/${IMAGE_TWO}`)
      await expect.poll(() => api.savedDraft?.properties?.social.image).toEqual({ mode: 'chosen', image: IMAGE_TWO })
      expect(api.savedDraft?.properties?.social.title).toBe('Your gutters are full')
      expect(api.savedDraft?.properties?.featured.mode).toBe('first')
      await expectNoPageOverflow(page)
      await preview.scrollIntoViewIfNeeded()
      await page.screenshot({ path: `test-results/properties/social-set-${size.name}-${colorScheme}.png` })

      await social.getByRole('radio', { name: 'Same as the featured image' }).check()
      await expect.poll(() => api.savedDraft?.properties?.social.image).toEqual({ mode: 'featured' })

      // Used, it is open the next time.
      await page.reload()
      await openPanel(page, size.width)
      // The score opens the drawer on the brief.
      if (size.width < 1024) await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
      await expect(title).toHaveValue('Your gutters are full')
    })
  }
}

test('focus at the foot of Publishing scrolls the panel, and never the whole app', async ({ page, api }) => {
  api.withImages = true
  api.connections = [connection()]
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
  await page.getByRole('button', { name: 'Social sharing' }).click()
  const tag = page.getByRole('combobox', { name: 'Tags' })
  await expect(tag).toBeAttached()
  await expectNoPageOverflow(page)
  await tag.focus()
  await expect(tag).toBeInViewport()
  expect(await page.evaluate(() => window.scrollY)).toBe(0)
})

test('the choice of Brief or Properties is remembered, and the score chip always opens the brief', async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
  await expect(page.getByRole('complementary', { name: 'Publishing' })).toBeVisible()
  await page.getByRole('button', { name: 'Hide brief' }).click()

  // A tap on the score wants the score.
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await expect(page.getByRole('complementary', { name: 'Brief' })).toBeVisible()
  await page.getByRole('button', { name: 'Hide brief' }).click()

  // The choice itself stands: wide, the panel is open on Properties after a reload.
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.reload()
  await expect(page.getByRole('complementary', { name: 'Publishing' })).toBeVisible()
})

test('the preview opens the SEO fields from folded and leaves the cursor in them', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.addInitScript(() => localStorage.setItem('openoptimize.seo-fields', 'closed'))
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
  await page.getByRole('button', { name: /In search results/ }).click()
  const title = page.getByRole('textbox', { name: 'SEO title' })
  await expect(title).toBeVisible()
  await expect(title).toBeFocused()
})

test('on a short screen the pane scrolls as one, so the excerpt can be reached', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 420 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
  const pane = page.getByTestId('properties-pane')
  const excerpt = pane.getByRole('textbox', { name: 'Excerpt' })
  await excerpt.scrollIntoViewIfNeeded()
  expect(await reachable(excerpt)).toBe(true)
  expect(within(await box(pane), { x: 0, y: 0, width: 1366, height: 420 })).toBe(true)
  await page.screenshot({ path: 'test-results/properties/short-desktop.png' })
})

test('a viewer sees no switch while nothing is set, and sends nothing', async ({ page, api }) => {
  api.role = 'viewer'
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  // Nothing set: no switch at all, as with an empty writer's brief.
  await expect(page.getByRole('group', { name: 'Show in the side panel' })).toHaveCount(0)
  expect(api.writes).toEqual([])
})

test('a view-only link sees the pane, read only, when a property is set, and nothing when none is', async ({ page, api }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  await expect(page.getByRole('group', { name: 'Show in the side panel' })).toHaveCount(0)

  api.viewProperties = { excerpt: 'Set by the writer.', featured: { mode: 'none', image: null, alt: '', resolved: null }, social: { title: 'Shared as this.', description: '', image: { mode: 'featured', image: null, resolved: null } } }
  await page.reload()
  await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
  const pane = page.getByTestId('properties-pane')
  const excerpt = pane.getByRole('textbox', { name: 'Excerpt' })
  await expect(excerpt).toHaveValue('Set by the writer.')
  await expect(excerpt).toBeDisabled()
  await expect(pane.getByRole('radio', { name: 'None' })).toBeChecked()
  await expect(pane.getByRole('radio', { name: 'None' })).toBeDisabled()
  await expect(pane.getByRole('textbox', { name: 'Social title' })).toHaveValue('Shared as this.')
  await expect(pane.getByRole('textbox', { name: 'Social title' })).toBeDisabled()
  await expect(pane.getByRole('radio', { name: 'Same as the featured image' })).toBeDisabled()
  await expect(pane.getByRole('button', { name: 'Upload a new image' })).toHaveCount(0)
  expect(api.writes).toEqual([])
})

test('the Markdown and HTML downloads carry the page properties outside the text', async ({ page, api }) => {
  api.withImages = true
  api.siteHost = 'example.com.au'
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  await fields.getByRole('textbox', { name: 'SEO title' }).fill('Gutter cleaning, step by step')
  await fields.getByRole('textbox', { name: 'Meta description' }).fill('Clear a gutter safely.')
  await fields.getByRole('textbox', { name: 'Slug' }).fill('gutter-cleaning')
  await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
  await page.getByRole('complementary', { name: 'Publishing' }).getByRole('textbox', { name: 'Excerpt' }).fill('Clear a gutter safely.')
  await expect.poll(() => api.savedDraft?.properties?.excerpt).toBe('Clear a gutter safely.')

  const saved = async (name: string) => {
    // The menu stays open after a download.
    if (!(await page.getByRole('button', { name }).isVisible())) await page.getByRole('button', { name: 'Export' }).click()
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name }).click()])
    return (await import('node:fs/promises')).readFile((await download.path())!, 'utf8')
  }
  // Text that can't be a slug is not exported either: the last good slug is.
  await fields.getByRole('textbox', { name: 'Slug' }).fill('???')
  await fields.getByRole('textbox', { name: 'Slug' }).blur()
  const markdown = await saved('Download Markdown')
  const front = markdown.split('---\n')[1]!
  expect(front).toContain('title: "Gutter cleaning, step by step"')
  expect(front).toContain('slug: "gutter-cleaning"')
  expect(front).toContain('excerpt: "Clear a gutter safely."')
  // The address outside the app, never the one that needs a session.
  expect(front).toMatch(/image: "https?:\/\/[^"]+\/api\/uploads\/[^"]+"/)
  expect(front).toContain('image_alt: "A gutter full of leaves"')
  expect(markdown.split('---\n').slice(2).join('---\n')).not.toMatch(/gutter-cleaning|image_alt|excerpt:/)

  // Emptied and then given text that can't be a slug before a save is sent: the save keeps the old slug, so does the export.
  // Both in one tick, so no save is sent between them.
  await fields.getByRole('textbox', { name: 'Slug' }).evaluate((input: HTMLInputElement) => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    for (const value of ['', '!']) {
      set.call(input, value)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    }
  })
  expect(await saved('Download Markdown')).toContain('slug: "gutter-cleaning"')

  const html = await saved('Download HTML')
  expect(html).toContain('<meta property="og:title" content="Gutter cleaning, step by step">')
  expect(html).toContain('<meta property="og:url" content="https://example.com.au/gutter-cleaning">')
  expect(html).toContain('<meta name="openoptimize:slug" content="gutter-cleaning">')
  expect(html).toContain('<meta name="openoptimize:excerpt" content="Clear a gutter safely.">')
  expect(html.slice(html.indexOf('<body>'))).not.toContain('openoptimize:')
})
