import { BRIEF_ID } from './mock-api.ts'
import { expect, expectNoPageOverflow, test } from './fixtures.ts'

// A key can change a draft's score, so Settings and the places that rebuild a brief say so (decision 0078).

for (const size of [{ width: 390, height: 844 }, { width: 1366, height: 768 }]) {
  test(`Settings and Pages say a Google key can change the score at ${size.width} px`, async ({ page, api }) => {
    api.languageReady = true
    await page.setViewportSize(size)
    await page.goto('/settings/scoring')
    const section = page.getByRole('region', { name: 'Google language data' })
    await section.scrollIntoViewIfNeeded()
    await expect(section.getByText('On', { exact: true })).toBeVisible()
    await expect(section.getByText(/can change a draft's score/)).toBeVisible()
    await expectNoPageOverflow(page)

    await page.goto(`/briefs/${BRIEF_ID}`)
    if (size.width < 640) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await page.locator('[data-opens="pages"]').first().click()
    await expect(page.getByText(/Rebuilding can add terms, so your draft's score can change/)).toBeVisible()
    await expect(page.getByRole('button', { name: 'Rebuild brief' })).toBeEnabled()
    await expectNoPageOverflow(page)
  })
}
