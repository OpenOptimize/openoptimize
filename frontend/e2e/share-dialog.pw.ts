import { BRIEF_ID } from './mock-api.ts'
import { box, expect, PHONES, reachable, test, wheelUntilVisible, within } from './fixtures.ts'

// A short phone screen: the dialog with 20 links is far taller than the window.
for (const width of PHONES) {
  test(`Share dialog with 20 links scrolls to the last End button at ${width} × 600`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 600 })
    await page.goto(`/briefs/${BRIEF_ID}`)

    // On a phone the Share button sits in the brief drawer.
    await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await page.getByRole('button', { name: 'Share', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Share with a writer' })
    await expect(dialog).toBeVisible()

    const ends = dialog.getByRole('button', { name: 'End', exact: true })
    await expect(ends).toHaveCount(20)
    const last = ends.last()
    // Taller than the window, so the last one starts out of reach.
    expect(await reachable(last)).toBe(false)

    await wheelUntilVisible(page, dialog, last)
    // The dialog stays inside the window while it scrolls.
    expect(within(await box(dialog), { x: 0, y: 0, width, height: 600 })).toBe(true)
    expect(within(await box(last), await box(dialog))).toBe(true)

    await last.click({ trial: true })
    await last.click()
    await expect(ends).toHaveCount(19)
    expect(api.ended).toEqual(['l20'])
  })
}
