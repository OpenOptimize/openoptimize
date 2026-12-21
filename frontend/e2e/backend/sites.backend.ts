import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

// Written by scripts/e2e-backend.sh for this run's throwaway database.
const credentials = fileURLToPath(new URL('../../../.cache/e2e-backend/owner.json', import.meta.url))

test('editing a site keeps the title ending found from its pages', async ({ page }) => {
  const { email, password } = JSON.parse(readFileSync(credentials, 'utf-8')) as { email: string; password: string }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()

  const section = page.locator('section', { has: page.getByRole('heading', { name: 'Sites' }) })
  await section.getByRole('button', { name: 'Edit Example AU' }).click()
  let dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel('Title ending', { exact: true })).toHaveValue(' | Example')
  await dialog.getByLabel('Name').fill('Example Australia')
  await dialog.getByRole('button', { name: 'Save changes' }).click()
  await expect(dialog).toHaveCount(0)

  await page.reload()
  await section.getByRole('button', { name: 'Edit Example Australia' }).click()
  dialog = page.getByRole('dialog')
  const ending = dialog.getByLabel('Title ending', { exact: true })
  await expect(ending).toHaveValue(' | Example')
  // Still the found ending, not one the owner set.
  await expect(ending).toBeDisabled()
  await expect(dialog.getByLabel('Find the title ending from the page titles')).toBeChecked()
})
