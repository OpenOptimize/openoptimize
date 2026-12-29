import { readFileSync } from 'node:fs'
import type { Locator, Page } from '@playwright/test'
import { BRIEF_ID, VIEW_TOKEN } from './mock-api.ts'
import { expect, expectNoPageOverflow, reachable, test } from './fixtures.ts'

// Taking the brief away as Markdown, from the More menu (#453).

const more = (page: Page) => page.getByRole('button', { name: 'More', exact: true })
const copy = (page: Page) => page.getByRole('button', { name: /^(Copy brief|Copied)$/ })
const save = (page: Page) => page.getByRole('button', { name: 'Download brief (.md)' })
// Reached as a person reaches it: an action Tab passes over is one a keyboard can't use.
async function tabTo(page: Page, target: Locator) {
  for (let i = 0; i < 12; i++) {
    // A menu opened from the keyboard already stands on its first action.
    if (await target.evaluate((el) => el === document.activeElement)) return
    await page.keyboard.press('Tab')
  }
  await expect(target).toBeFocused()
}
const clipboard = (page: Page) => page.evaluate(() => navigator.clipboard.readText())

test.beforeEach(async ({ context }) => { await context.grantPermissions(['clipboard-read', 'clipboard-write']) })

test('the owner copies the brief with words that are not saved yet, and downloads it', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('[data-opens="writer"]').click()
  await page.getByRole('textbox', { name: 'Instructions' }).click()
  await page.keyboard.press('ControlOrMeta+A')
  await page.keyboard.type('Due Friday.')
  // Copied before the autosave has had its wait.
  await more(page).click()
  await copy(page).click()
  await expect(page.getByRole('status').filter({ hasText: 'Brief copied' })).toHaveCount(1)
  const text = await clipboard(page)
  expect(text).toContain('# Brief: how to clean gutters')
  expect(text).toContain('## Instructions\n\nDue Friday.')
  expect(text).toContain('- gutter term 1: 1–3 uses')
  await page.screenshot({ path: 'test-results/brief-markdown/menu-1280.png' })

  const [file] = await Promise.all([page.waitForEvent('download'), save(page).click()])
  expect(file.suggestedFilename()).toBe('how-to-clean-gutters-brief.md')
  expect(readFileSync(await file.path(), 'utf8')).toBe(text)
})

test('a view-only link takes it on a phone, from the keyboard', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 740 })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await more(page).focus()
  await page.keyboard.press('Enter')
  await expect(copy(page)).toBeVisible()
  expect(await reachable(save(page))).toBe(true)
  await expect(page.getByRole('button', { name: /Rebuild|Delete/ })).toHaveCount(0)
  await tabTo(page, copy(page))
  await page.keyboard.press('Enter')
  await expect(copy(page)).toHaveText('Copied')
  await expect(copy(page)).toBeFocused()
  const copied = await clipboard(page)
  expect(copied).toContain('## Target keywords')
  await tabTo(page, save(page))
  const [file] = await Promise.all([page.waitForEvent('download'), page.keyboard.press('Enter')])
  expect(file.suggestedFilename()).toBe('how-to-clean-gutters-brief.md')
  expect(readFileSync(await file.path(), 'utf8')).toBe(copied)
  await expectNoPageOverflow(page)
  await page.screenshot({ path: 'test-results/brief-markdown/menu-375.png' })
})

test('the owner’s menu fits on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 640 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await more(page).click()
  await expect(copy(page)).toBeVisible()
  expect(await reachable(copy(page))).toBe(true)
  await expectNoPageOverflow(page)
  await page.screenshot({ path: 'test-results/brief-markdown/owner-375.png' })
})
