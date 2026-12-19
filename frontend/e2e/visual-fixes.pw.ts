import { BRIEF_ID } from './mock-api.ts'
import { box, DESKTOPS, expect, test } from './fixtures.ts'

// Where the text itself starts and ends, not the box around it: a pill's padding or a ring
// before a name would otherwise hide a heading that sits off from its values.
function textEdges(el: Element) {
  const range = document.createRange()
  range.selectNodeContents(el)
  const r = range.getBoundingClientRect()
  return { left: r.left, right: r.right }
}

const COLUMNS = [
  { col: 'keyword', side: 'left' },
  { col: 'status', side: 'left' },
  { col: 'writer', side: 'left' },
  { col: 'words', side: 'right' },
  { col: 'score', side: 'left' },
  { col: 'updated', side: 'right' },
] as const

for (const size of DESKTOPS) {
  test(`at ${size.width} px each briefs heading lines up with the values under it`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto('/briefs')
    const list = page.getByRole('region', { name: 'Briefs list' })
    const [heading, row] = [list.locator('> div > div').first(), list.locator('> div > div').nth(1)]
    await expect(row.getByRole('link')).toBeVisible()
    for (const { col, side } of COLUMNS) {
      const edges = await heading.locator(`[data-col="${col}"]`).evaluate(textEdges)
      const value = await row.locator(`[data-col="${col}"]`).first().evaluate(textEdges)
      expect(Math.abs(edges[side] - value[side]), `${col} heading and value share a ${side} edge`).toBeLessThanOrEqual(1)
    }
    // The score is one line: no badge under it.
    await expect(list.getByText('Custom weights')).toHaveCount(0)
  })
}

test('the search box shows one focus ring, on the pill', async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
  await page.goto('/briefs')
  const input = page.getByRole('textbox', { name: 'Search briefs and keywords' })
  await expect(input).toBeVisible()
  // From the keyboard, so the browser draws its focus ring.
  await page.keyboard.press('ControlOrMeta+k')
  await expect(input).toBeFocused()
  expect(await input.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('none')
  const pill = page.locator('label.search')
  expect(await pill.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('solid')
})

test('the SEO fields fold to one line, and stay folded after a reload', async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
  await page.goto(`/briefs/${BRIEF_ID}`)
  const fields = page.getByRole('region', { name: 'SEO title and meta description' })
  await expect(fields.getByRole('textbox', { name: 'SEO title' })).toBeVisible()

  await fields.getByRole('button', { name: 'Hide SEO title and meta description' }).click()
  const line = fields.getByRole('button', { name: /Show SEO title and meta description/ })
  await expect(line).toBeFocused()
  await expect(fields.getByRole('textbox')).toHaveCount(0)
  await expect(line).toContainText(/SEO title\s*0 of/)
  await expect(line).toContainText(/Meta description\s*0 of/)
  // One line of text, not the two fields' height.
  expect((await box(fields)).height).toBeLessThanOrEqual(40)

  await page.reload()
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  await expect(line).toBeVisible()
  await expect(fields.getByRole('textbox')).toHaveCount(0)

  await line.click()
  await expect(fields.getByRole('textbox', { name: 'SEO title' })).toBeVisible()
  await expect(fields.getByRole('button', { name: 'Hide SEO title and meta description' })).toBeFocused()
})
