import { BRIEF_ID } from './mock-api.ts'
import { box, expect, PHONES, reachable, test, within } from './fixtures.ts'

for (const width of PHONES) {
  test(`a failed autosave at ${width} px keeps Export and the score inside the editor card`, async ({ page, api }) => {
    api.failSaves = true
    await page.setViewportSize({ width, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)

    const draft = page.getByRole('textbox', { name: 'Draft' })
    await draft.click()
    await page.keyboard.press('End')
    await page.keyboard.type(' More words.')

    const card = page.locator('.card.page')
    await expect(card.getByRole('status').filter({ hasText: 'Not saved. Trying again…' })).toBeVisible({ timeout: 5000 })

    const cardBox = await box(card)
    for (const [name, button] of [['Export', card.getByRole('button', { name: 'Export', exact: true })], ['The score', card.getByRole('button', { name: /Open the brief\.$/ })]] as const) {
      expect(within(await box(button), cardBox), `${name} sits inside the card`).toBe(true)
      expect(await reachable(button), `${name} can be pressed`).toBe(true)
    }
    // The failure message takes a line of its own, so the keyword is not squeezed to nothing.
    const keyword = card.locator('> div').first().getByText('how to clean gutters', { exact: true })
    expect((await box(keyword)).width, 'the keyword stays readable').toBeGreaterThanOrEqual(100)
    // The header itself is no wider than the card.
    const header = card.locator('> div').first()
    expect(await header.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)

    await card.getByRole('button', { name: 'Export', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Download Markdown' })).toBeVisible()
  })
}
