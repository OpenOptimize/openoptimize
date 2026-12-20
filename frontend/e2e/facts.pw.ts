import { BRIEF_ID, FACTS, VIEW_TOKEN } from './mock-api.ts'
import { DESKTOPS, expect, expectControlsUnclipped, expectNoPageOverflow, PHONES, sidewaysShown, test, wheelUntilVisible } from './fixtures.ts'

const SIZES = [{ width: PHONES[0], height: 640 }, ...DESKTOPS]

for (const size of SIZES) {
  test(`the facts from AI answers can be ticked, and stay ticked after a reload, at ${size.width} × ${size.height}`, async ({ page, api }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    const narrow = size.width < 1024
    if (narrow) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    const brief = page.getByRole('complementary', { name: 'Brief' })

    const row = brief.getByRole('button', { name: /^What AI answers say: 0 of 4 ticked/ })
    await wheelUntilVisible(page, brief.locator('.brief-panel'), row)
    await row.click()
    const list = brief.getByRole('list', { name: 'Facts from AI answers' })
    await expect(list.getByRole('checkbox')).toHaveCount(4)
    // A long fact wraps inside the panel instead of running off its side.
    for (const fact of FACTS) expect(await sidewaysShown(list.getByText(fact.text))).toBe(true)
    await expect(brief.getByText('ChatGPT, Perplexity, AI Overview · 3 answers')).toBeVisible()
    await expectControlsUnclipped(brief)
    await expectNoPageOverflow(page)

    const second = list.getByRole('checkbox', { name: FACTS[1]!.text })
    await second.check()
    await expect(brief.getByText('1 of 4 ticked', { exact: false })).toBeVisible()
    await expect.poll(() => api.ticked).toEqual([FACTS[1]!.text])

    await page.reload()
    if (narrow) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    const again = brief.getByRole('button', { name: /^What AI answers say: 1 of 4 ticked/ })
    await wheelUntilVisible(page, brief.locator('.brief-panel'), again)
    await again.click()
    await expect(brief.getByRole('checkbox', { name: FACTS[1]!.text })).toBeChecked()
    await expect(brief.getByRole('checkbox', { name: FACTS[0]!.text })).not.toBeChecked()
  })
}

test('a view-only link shows the ticks but cannot change them, on a phone', async ({ page, api }) => {
  api.ticked = [FACTS[0]!.text]
  await page.setViewportSize({ width: PHONES[1], height: 700 })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  const row = brief.getByRole('button', { name: /^What AI answers say: 1 of 4 ticked/ })
  await wheelUntilVisible(page, brief.locator('.brief-panel'), row)
  await row.click()
  const boxes = brief.getByRole('checkbox')
  await expect(boxes).toHaveCount(4)
  for (const box of await boxes.all()) await expect(box).toBeDisabled()
  await expect(brief.getByRole('checkbox', { name: FACTS[0]!.text })).toBeChecked()
  await expect(brief.getByText('You can see the ticks but not change them', { exact: false })).toBeVisible()
})
