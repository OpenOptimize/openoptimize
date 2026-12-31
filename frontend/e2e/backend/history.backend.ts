import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

// Written by scripts/e2e-backend.sh for this run's throwaway database.
const credentials = fileURLToPath(new URL('../../../.cache/e2e-backend/owner.json', import.meta.url))

test('a named version is put back over a cleared draft, and what it replaced is kept', async ({ page }) => {
  const { email, password } = JSON.parse(readFileSync(credentials, 'utf-8')) as { email: string; password: string }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/briefs')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  const { items } = await (await page.waitForResponse((r) => r.url().includes('/api/briefs') && r.ok())).json() as { items: { id: string }[] }
  await page.goto(`/briefs/${items[0]!.id}`)

  const draft = page.getByRole('textbox', { name: 'Draft' })
  const history = page.getByRole('complementary', { name: 'History' })
  const opener = page.getByRole('button', { name: 'Saved. Open history' })
  const before = await draft.innerText()
  await opener.click()
  await history.getByRole('button', { name: 'Name this version' }).click()
  await page.getByLabel('Name for the draft as it is now').fill('First draft')
  await page.getByRole('button', { name: 'Save name' }).click()
  await expect(history.getByText('First draft')).toBeVisible()
  await history.getByRole('button', { name: 'Close' }).click()

  await draft.click()
  await page.keyboard.press('ControlOrMeta+A')
  await page.keyboard.type('Gone.')
  await expect(draft).toHaveText('Gone.')
  await opener.click()
  await history.getByRole('button', { name: /First draft/ }).click()
  // The scorer in the browser and the one on the server agree, so there is no "at the time".
  await expect(page.getByTestId('version-score')).toHaveText(/^Score \d+\.$/)
  await page.getByRole('button', { name: 'Restore…' }).click()
  await expect(page.getByRole('dialog').getByRole('checkbox')).toHaveCount(1)
  await page.getByRole('dialog').getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(page.getByText('is back in your draft.')).toBeVisible()
  expect(await draft.innerText()).toBe(before)

  // What the browser holds is what the server kept.
  await page.reload()
  await expect(draft).toContainText(before.split('\n')[0]!)
  await opener.click()
  await history.getByRole('button', { name: /Before a restore/ }).click()
  await expect(page.getByTestId('version-page')).toContainText('Gone.')
  // The version before it is the one that was named.
  await page.getByRole('button', { name: 'What it changed' }).click()
  await expect(page.getByTestId('changes-summary')).toHaveText(/^1 word added, [\d,]+ words removed/)
  await expect(page.getByRole('document', { name: 'What changed in the draft' }).locator('del').first()).toBeVisible()
  await page.getByRole('button', { name: 'Changed since' }).click()
  await expect(page.getByTestId('changes-summary')).toHaveText(/^[\d,]+ words added, 1 word removed/)
})
