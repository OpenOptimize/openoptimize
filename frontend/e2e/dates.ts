import type { Page } from '@playwright/test'

/** Opens the dates of a site screen, changes them, and applies. */
export async function chooseDates(page: Page, { range, compare }: { range?: string; compare?: string }) {
  await page.getByRole('button', { name: /^Dates: / }).click()
  const box = page.getByRole('dialog', { name: 'Dates' })
  if (range) await box.getByRole('button', { name: range, exact: true }).click()
  if (compare) await box.getByLabel('Compare with').selectOption(compare)
  await box.getByRole('button', { name: 'Apply' }).click()
}
