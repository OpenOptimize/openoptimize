import { QUOTES } from './ai-answers.ts'
import { BRIEF_ID, FACTS, VIEW_TOKEN } from './mock-api.ts'
import { DESKTOPS, expect, expectControlsUnclipped, expectNoPageOverflow, PHONES, test, wheelUntilVisible } from './fixtures.ts'
import type { Page } from '@playwright/test'

const panel = (page: Page) => page.getByRole('complementary', { name: 'Brief' })
const fact = FACTS[4]!.text

async function open(page: Page, name: RegExp) {
  if (page.viewportSize()!.width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  const row = panel(page).getByRole('button', { name })
  await wheelUntilVisible(page, panel(page).locator('.brief-panel'), row)
  await row.click()
}

for (const size of [{ width: PHONES[0], height: 640 }, { width: 375, height: 700 }, ...DESKTOPS]) {
  test(`a fact opens to the answers that said it, by keyboard, at ${size.width} × ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await open(page, /^AI search score/)
    const brief = panel(page)

    const how = brief.locator('summary').filter({ hasText: 'How these facts were found' })
    await how.focus()
    await page.keyboard.press('Enter')
    await expect(brief.getByText('3 of 4 answers came back')).toBeVisible()
    await expect(brief.getByText('9 answers came back. Only facts given by at least two answers are used.')).toBeVisible()

    const toggle = brief.getByRole('button', { name: `4 answers behind: ${fact}` })
    await toggle.focus()
    await page.keyboard.press('Enter')
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const answers = brief.getByRole('list', { name: `Answers that said: ${fact}` })
    for (const quote of Object.values(QUOTES)) await expect(answers.getByText(quote.exact ? `“${quote.text}”` : quote.text, { exact: true })).toBeVisible()
    await expect(answers.getByText('Not its exact words.')).toHaveCount(1)
    await expect(answers.getByRole('link', { name: /^Page 2/ })).toHaveAttribute('href', 'https://site2.example/?utm_source=chatgpt.com')
    await expect(answers.getByRole('link', { name: 'Not a page' })).toHaveCount(0)
    await expectControlsUnclipped(brief)
    await expectNoPageOverflow(page)

    await toggle.press('Enter')
    await expect(answers).toHaveCount(0)
    await expect(toggle).toBeFocused()
  })
}

test('a view-only link opens a fact to its answers too', async ({ page }) => {
  await page.goto(`/s/${VIEW_TOKEN}`)
  await open(page, /^AI search score/)
  await panel(page).getByRole('button', { name: `4 answers behind: ${fact}` }).click()
  await expect(panel(page).getByRole('list', { name: `Answers that said: ${fact}` }).getByText(`“${QUOTES['chat_gpt-1'].text}”`)).toBeVisible()
})

test('the Pages view marks the ranking pages AI answers cite, on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 700 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await open(page, /^Pages/)
  const row = (n: number) => panel(page).getByRole('listitem').filter({ hasText: `site${n}.example` })
  await expect(row(1)).toContainText('Cited by AI Overview and AI Mode')
  await expect(row(2)).toContainText('Cited by ChatGPT')
  await expect(row(3)).not.toContainText('Cited by')
  await expectNoPageOverflow(page)
})
