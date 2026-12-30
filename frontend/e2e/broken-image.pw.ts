import type { Page } from '@playwright/test'
import { BRIEF_ID, IMAGE_GONE, IMAGE_ONE, VIEW_TOKEN } from './mock-api.ts'
import { box, expect, expectNoPageOverflow, reachable, test, within, type Box } from './fixtures.ts'

// Issue #318: an image that cannot load keeps a place in the draft, and no label covers the blocks around it.

const image = (id: string, attrs: Record<string, unknown> = {}) => ({ type: 'image', attrs: { src: `/api/uploads/${id}`, ...attrs } })
const heading = { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: 'After the image' }] }
const MESSAGE = 'This image could not be loaded'

const draft = (page: Page) => page.getByRole('textbox', { name: 'Draft' })
const figure = (page: Page) => draft(page).locator('.image-block figure')
const flag = (page: Page) => figure(page).getByText('No description')
const bottom = (b: Box) => b.y + b.height

/** The label is one line, inside the image's own box, and the next block starts below that box. */
async function expectLabelContained(page: Page) {
  const [f, l, h] = [await box(figure(page)), await box(flag(page)), await box(page.getByRole('heading', { name: 'After the image' }))]
  expect(within(l, f), 'the label sits outside the image').toBe(true)
  expect(l.height, 'the label wraps').toBeLessThanOrEqual(22)
  expect(h.y, 'the next block is covered').toBeGreaterThanOrEqual(bottom(f) - 1)
  await expectNoPageOverflow(page)
}

for (const width of [390, 1440]) {
  for (const [name, attrs] of [['at its own size', {}], ['sized to 10%', { width: 10 }], ['aligned right', { align: 'right', width: 10 }]] as const) {
    test(`at ${width} px a missing image ${name} keeps its place and its label`, async ({ page, api }) => {
      api.blocks = [image(IMAGE_GONE, attrs), heading]
      await page.setViewportSize({ width, height: 800 })
      await page.goto(`/briefs/${BRIEF_ID}`)
      const message = figure(page).getByText(MESSAGE)
      await expect(message).toBeVisible()
      await expectLabelContained(page)
      const [m, l, f] = [await box(message), await box(flag(page)), await box(figure(page))]
      expect(within(m, f)).toBe(true)
      expect(m.y, 'the label covers the message').toBeGreaterThanOrEqual(bottom(l) - 1)
    })
  }

  test(`at ${width} px a tiny image without a description keeps its label inside it`, async ({ page, api }) => {
    api.blocks = [image(IMAGE_ONE), heading]
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await expect(flag(page)).toBeVisible()
    await expectLabelContained(page)
    // The picture keeps its own size; only the room around it grows.
    expect((await box(figure(page).locator('img'))).width).toBeLessThanOrEqual(1)
  })
}

const cell = (content: unknown[]) => ({ type: 'tableCell', content })
const words = { type: 'paragraph', content: [{ type: 'text', text: 'Downpipe' }] }

test('in a narrow table cell the label stays in the cell', async ({ page, api }) => {
  api.blocks = [{ type: 'table', content: [{ type: 'tableRow', content: [cell([image(IMAGE_GONE)]), ...Array.from({ length: 5 }, () => cell([words]))] }] }]
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(figure(page).getByText(MESSAGE)).toBeAttached()
  const [l, c] = [await box(flag(page)), await box(draft(page).getByRole('cell').first())]
  expect(within(l, c), 'the label leaves the cell').toBe(true)
  expect(l.height).toBeLessThanOrEqual(22)
})

test('in a narrow table cell the message stays in the box, and there is nothing to drag', async ({ page, api }) => {
  api.blocks = [{ type: 'table', content: [{ type: 'tableRow', content: [cell([image(IMAGE_GONE)]), ...Array.from({ length: 5 }, () => cell([words]))] }] }]
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const message = figure(page).getByText(MESSAGE)
  await expect(message).toBeAttached()
  const [m, f] = [await box(message), await box(figure(page))]
  expect(m.x).toBeGreaterThanOrEqual(f.x - 1)
  expect(m.x + m.width, 'the message leaves the box').toBeLessThanOrEqual(f.x + f.width + 1)
  await figure(page).locator('.image-broken').click()
  await expect(page.getByRole('button', { name: 'Remove', exact: true })).toBeAttached()
  await expect(page.getByRole('button', { name: 'Drag to resize' })).toHaveCount(0)
})

test('a small right-aligned picture without a description stays on the right', async ({ page, api }) => {
  api.blocks = [image(IMAGE_ONE, { align: 'right' }), heading]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(flag(page)).toBeVisible()
  const [i, f] = [await box(figure(page).locator('img')), await box(figure(page))]
  expect(i.x + i.width).toBeGreaterThanOrEqual(f.x + f.width - 1)
})

test('a small picture keeps its label after its size is set and cleared, and resizes from its own width', async ({ page, api }) => {
  api.blocks = [image(IMAGE_ONE), heading]
  await page.goto(`/briefs/${BRIEF_ID}`)
  await figure(page).locator('img').click()
  const small = page.getByRole('button', { name: 'Small', exact: true })
  await small.click()
  await small.click()
  expect((await box(flag(page))).width, 'the label is cut short').toBeGreaterThan(80)
  // A drag of one pixel on a one-pixel picture stays at the smallest size, not the width of the room around it.
  const grip = await box(page.getByRole('button', { name: 'Drag to resize' }))
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2)
  await page.mouse.down()
  await page.mouse.move(grip.x + grip.width / 2 + 1, grip.y + grip.height / 2)
  await page.mouse.up()
  const [i, d] = [await box(figure(page).locator('img')), await box(draft(page))]
  expect(i.width).toBeLessThanOrEqual(d.width * 0.11)
})

test('a picture sized to 10% is not stretched while it has no description', async ({ page, api }) => {
  api.blocks = [image(IMAGE_ONE, { width: 10 }), heading]
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(flag(page)).toBeVisible()
  const [i, d] = [await box(figure(page).locator('img')), await box(draft(page))]
  expect(i.width).toBeLessThanOrEqual(d.width * 0.1 + 1)
  await expectLabelContained(page)
})

test('a missing image can still be selected, described and removed', async ({ page, api }) => {
  api.blocks = [image(IMAGE_GONE), heading]
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await figure(page).getByText(MESSAGE).click()
  await page.getByLabel('Description', { exact: true }).fill('A ladder against a gutter')
  await expect(flag(page)).toHaveCount(0)
  await expect(figure(page).getByText('A ladder against a gutter')).toBeAttached()
  const remove = page.getByRole('button', { name: 'Remove', exact: true })
  // A pressed image is held in place for a moment (lib/hold.ts), which undoes a scroll made by a script.
  await page.waitForTimeout(500)
  await remove.scrollIntoViewIfNeeded()
  expect(await reachable(remove)).toBe(true)
  await remove.click()
  await expect(page.getByText(MESSAGE)).toHaveCount(0)
})

test('a view-only link shows that an image could not be loaded', async ({ page, api }) => {
  api.blocks = [image(IMAGE_GONE), heading]
  await page.goto(`/s/${VIEW_TOKEN}`)
  await expect(page.getByText(MESSAGE)).toBeVisible()
})
