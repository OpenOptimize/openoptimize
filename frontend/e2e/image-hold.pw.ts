import { BRIEF_ID, IMAGE_ONE, IMAGE_TWO } from './mock-api.ts'
import { box, expect, test } from './fixtures.ts'

const text = (n: number) => ({ type: 'paragraph', content: [{ type: 'text', text: `Paragraph ${n}. ${'Clear the gutter from the downpipe back. '.repeat(6)}` }] })
const image = (id: string) => ({ type: 'image', attrs: { src: `/api/uploads/${id}`, alt: 'A gutter', width: 50 } })

for (const width of [390, 1366]) {
  test(`at ${width} px a pressed image stays where it is, whatever closes above it or scrolls the page`, async ({ page, api }) => {
    api.blocks = [...[1, 2, 3, 4, 5, 6].map(text), image(IMAGE_ONE), text(7), image(IMAGE_TWO), ...[8, 9, 10, 11, 12, 13].map(text)]
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const pictures = page.getByRole('textbox', { name: 'Draft' }).locator('.image-block img')
    await expect(pictures).toHaveCount(2)
    await pictures.first().click()
    await expect(page.locator('.image-panel')).toHaveCount(1)
    // The first press has to settle before the page is scrolled for it.
    await page.waitForTimeout(500)

    // Some browsers bring the start of the text into view when a picture is selected. This stands in for them.
    await page.evaluate(() => {
      const draft = document.querySelector<HTMLElement>('.prose-draft')!
      let up = draft.parentElement!
      while (!(/auto|scroll/.test(getComputedStyle(up).overflowY) && up.scrollHeight > up.clientHeight)) up = up.parentElement!
      up.style.overflowAnchor = 'none'
      draft.addEventListener('mousedown', () => { up.scrollTop = 0 })
    })
    const second = page.locator('.image-block').nth(1).locator('figure img')
    await second.evaluate((el) => el.scrollIntoView({ block: 'center' }))
    const was = await box(second)
    await page.mouse.click(was.x + was.width / 2, was.y + was.height / 2, { delay: 80 })
    await expect(page.locator('.image-block').nth(1).locator('.image-panel')).toBeVisible()
    await page.waitForTimeout(500)
    expect(Math.abs((await box(second)).y - was.y)).toBeLessThanOrEqual(2)

    // Once it has settled the page is the person's to scroll.
    await page.mouse.wheel(0, -300)
    await expect.poll(async () => (await box(second)).y - was.y).toBeGreaterThan(100)
  })
}
