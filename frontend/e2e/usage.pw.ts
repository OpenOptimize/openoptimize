import { BRIEF_ID } from './mock-api.ts'
import { DESKTOPS, expect, expectControlsUnclipped, expectNoPageOverflow, PHONES, reachable, test, wheelUntilVisible } from './fixtures.ts'

const SIZES = [...PHONES.map((width) => ({ width, height: 740 })), ...DESKTOPS]

for (const size of SIZES) {
  test(`Usage fits the window and the budget can be set at ${size.width} × ${size.height}`, async ({ page, api }) => {
    await page.setViewportSize(size)
    await page.goto('/settings/usage')
    await expect(page.getByRole('heading', { name: 'Usage and budget', exact: true })).toBeVisible()
    await expect(page.getByText('December 2026 so far')).toBeVisible()
    await expect(page.getByText('US$18.72 left this month')).toBeVisible()
    await expectNoPageOverflow(page)

    const budget = page.getByRole('form', { name: 'Monthly budget' })
    await wheelUntilVisible(page, page.getByRole('region', { name: 'Usage details' }), budget)
    await budget.getByRole('textbox').fill('35')
    await budget.getByRole('button', { name: 'Save' }).click()
    await expect(page.getByText('Budget set to US$35.00 a month.')).toBeVisible()
    await budget.getByRole('button', { name: 'Turn off' }).click()
    await expect(page.getByText('Budget turned off.')).toBeVisible()
    // Every row of every list can be scrolled to and read, nothing cut off at the side.
    for (const name of ['By brief', 'By person', 'Earlier months']) {
      const list = page.getByRole('region', { name })
      const last = list.getByRole('listitem').last()
      await wheelUntilVisible(page, page.getByRole('region', { name: 'Usage details' }), last)
      expect(await reachable(last)).toBe(true)
      await expectControlsUnclipped(list)
    }
    await expect(page.getByText('how to replace a downpipe (deleted)')).toBeVisible()

    expect(api.budgets).toEqual([35, null])
  })
}

test('the brief’s cost shows in its More menu', async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
  await page.goto(`/briefs/${BRIEF_ID}`)
  // Opened from the editor's header, the brief's own menu.
  await page.locator('[data-slot="popover-trigger"][title="More"]').click()
  const cost = page.getByLabel('Cost of this brief')
  await expect(cost).toContainText('US$0.022')
  await expect(cost).toContainText('Search US$0.002 · AI answers US$0.017 · Pages US$0.003')
})

test('the More menu rebuilds the brief from the pages it reads now', async ({ page }) => {
  await page.setViewportSize(DESKTOPS[0])
  // Refused, so the brief stays on screen and the menu has to say why.
  let sent: { urls: string[] } | null = null
  await page.route(`**/api/briefs/${BRIEF_ID}/pages`, async (route) => {
    sent = route.request().postDataJSON() as { urls: string[] }
    await route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: 'This brief is already being built.' }) })
  })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('[data-slot="popover-trigger"][title="More"]').click()
  await page.getByRole('button', { name: 'Rebuild brief' }).click()
  await expect(page.getByRole('alert')).toHaveText('This brief is already being built.')
  expect(sent!.urls.length).toBeGreaterThanOrEqual(3)
  await expect(page.getByRole('button', { name: 'Rebuild brief' })).toBeEnabled()
})
