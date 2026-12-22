import type { Locator, Page } from '@playwright/test'
import type { Brief } from '../../packages/scorer/src/index.ts'
import { BRIEF_ID } from './mock-api.ts'
import { expect, test } from './fixtures.ts'

// Issue #222: opening a view in the score panel by keyboard moves focus into it, and Back or Escape
// puts focus back on the row that opened it, wherever the panel is shown.

const panel = (page: Page) => page.locator('.brief-panel')
const back = (page: Page) => panel(page).getByRole('button', { name: 'Back', exact: true })

/** Each view: the row that opens it, the heading it opens under, and any tab to be on first. */
const VIEWS: [string, (page: Page) => Locator, string, string?][] = [
  ['the score', (p) => panel(p).locator('[data-opens="score"]'), 'How the score adds up'],
  ['AI search advice', (p) => panel(p).locator('[data-opens="readiness"]'), 'AI search advice'],
  ['Readability', (p) => panel(p).locator('[data-opens="readability"]'), 'Readability'],
  ['What AI answers say', (p) => panel(p).locator('[data-opens="facts"]'), 'What AI answers say'],
  ['Pages', (p) => panel(p).locator('[data-opens="pages"]'), 'Pages'],
  ['Outline', (p) => panel(p).locator('[data-opens="outline"]'), 'Outline'],
  ['a Do next row', (p) => panel(p).locator('[data-opens^="do:"]').first(), ''],
  ['a term', (p) => panel(p).locator('[data-opens="term:term-7"]'), 'Why this term'],
  ['a target keyword', (p) => panel(p).locator('[data-opens^="keyword:"]').first(), 'Why this term', 'Target keywords'],
]

const PLACES = [
  ['beside the page', 1440, false],
  ['in the phone drawer', 390, false],
  ['in focus mode', 1440, true],
] as const

// The mock brief has no term for its keyword; one is added so the Keywords tab has a row to press.
const withKeyword = (b: Brief): Brief => ({ ...b, terms: [...b.terms, { ...b.terms[0]!, id: 'keyword', term: b.keyword, variants: [b.keyword] }] })

async function openPanel(page: Page, width: number, focus: boolean) {
  await page.setViewportSize({ width, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByRole('textbox', { name: 'Draft' })).toBeVisible()
  if (focus) await page.getByRole('button', { name: 'Focus mode', exact: true }).click()
  if (focus || width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await expect(panel(page)).toBeVisible()
}

for (const [place, width, focus] of PLACES) {
  test.describe(place, () => {
    for (const [name, row, heading, tab] of VIEWS) {
      test(`${name} takes focus when opened and hands it back`, async ({ page, api }) => {
        api.shapeBrief = withKeyword
        await openPanel(page, width, focus)
        if (tab) await panel(page).getByRole('button', { name: tab }).press('Enter')
        const opener = row(page)
        for (const close of ['Back', 'Escape']) {
          // In the Tab order, not only focusable from a script.
          await expect(opener).not.toHaveAttribute('tabindex', '-1')
          await opener.focus()
          await page.keyboard.press('Enter')
          await expect(back(page)).toBeFocused()
          if (heading) await expect(panel(page).getByText(heading, { exact: true }).first()).toBeVisible()
          await page.keyboard.press(close === 'Back' ? 'Enter' : 'Escape')
          await expect(back(page)).toHaveCount(0)
          await expect(opener).toBeFocused()
        }
      })
    }

    test('Escape from further inside a view still hands focus back', async ({ page }) => {
      await openPanel(page, width, focus)
      const opener = panel(page).locator('[data-opens="pages"]')
      await opener.press('Enter')
      await page.keyboard.press('Tab')
      await expect(back(page)).not.toBeFocused()
      await page.keyboard.press('Escape')
      await expect(opener).toBeFocused()
    })

    test('when the row has gone, focus stays in the panel', async ({ page }) => {
      await openPanel(page, width, focus)
      await panel(page).locator('[data-opens="term:term-7"]').press('Enter')
      await panel(page).getByRole('button', { name: 'Leave this term out' }).press('Enter')
      await expect(back(page)).toHaveCount(0)
      await expect(panel(page).getByRole('button', { name: 'Terms', exact: true })).toBeFocused()
    })

    // A Do next row goes only once the draft has been scored again, after the view has closed.
    test('when a Do next row goes a moment later, focus stays in the panel', async ({ page }) => {
      await openPanel(page, width, focus)
      const row = panel(page).locator('[data-opens^="do:term"]').first()
      const id = await row.getAttribute('data-opens')
      await row.press('Enter')
      await panel(page).getByRole('button', { name: 'Leave this term out' }).press('Enter')
      await expect(panel(page).locator(`[data-opens="${id}"]`)).toHaveCount(0)
      await expect(panel(page).getByRole('button', { name: 'Terms', exact: true })).toBeFocused()
    })

    test('when the view is closed before the row goes, focus stays in the panel', async ({ page, api }) => {
      api.termsDelay = 1000
      await openPanel(page, width, focus)
      const row = panel(page).locator('[data-opens="term:term-7"]')
      await row.press('Enter')
      await panel(page).getByRole('button', { name: 'Leave this term out' }).press('Enter')
      await page.keyboard.press('Escape')
      await expect(row).toBeFocused()
      await expect(row).toHaveCount(0)
      await expect(panel(page).getByRole('button', { name: 'Terms', exact: true })).toBeFocused()
    })

    test('after tabbing away and back, a row that goes still leaves focus in the panel', async ({ page, api }) => {
      api.termsDelay = 1500
      await openPanel(page, width, focus)
      const row = panel(page).locator('[data-opens="term:term-7"]')
      await row.press('Enter')
      await panel(page).getByRole('button', { name: 'Leave this term out' }).press('Enter')
      await page.keyboard.press('Escape')
      await expect(row).toBeFocused()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      await expect(row).toBeFocused()
      await expect(row).toHaveCount(0)
      await expect(panel(page).getByRole('button', { name: 'Terms', exact: true })).toBeFocused()
    })

    test('a row that goes later does not take focus from somewhere else', async ({ page, api }) => {
      api.termsDelay = 1000
      await openPanel(page, width, focus)
      const row = panel(page).locator('[data-opens="term:term-7"]')
      await row.press('Enter')
      await panel(page).getByRole('button', { name: 'Leave this term out' }).press('Enter')
      await page.keyboard.press('Escape')
      const elsewhere = panel(page).locator('[data-opens="outline"]')
      await elsewhere.focus()
      await expect(row).toHaveCount(0)
      await expect(elsewhere).toBeFocused()
    })

    test('Escape with nothing focused still hands focus back', async ({ page }) => {
      await openPanel(page, width, focus)
      const opener = panel(page).locator('[data-opens="outline"]')
      await opener.press('Enter')
      await expect(back(page)).toBeFocused()
      await page.evaluate(() => (document.activeElement as HTMLElement).blur())
      await page.keyboard.press('Escape')
      await expect(opener).toBeFocused()
    })
  })
}
