import { BRIEF_ID, FACTS, TICKS, VIEW_TOKEN } from './mock-api.ts'
import { DESKTOPS, expect, expectControlsUnclipped, expectNoPageOverflow, PHONES, sidewaysShown, test, wheelUntilVisible } from './fixtures.ts'
import type { Page } from '@playwright/test'

const SIZES = [{ width: PHONES[0], height: 640 }, ...DESKTOPS]
const panel = (page: Page) => page.getByRole('complementary', { name: 'Brief' })

async function open(page: Page, name: RegExp) {
  if (page.viewportSize()!.width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  const row = panel(page).getByRole('button', { name })
  await wheelUntilVisible(page, panel(page).locator('.brief-panel'), row)
  await row.click()
}

for (const size of SIZES) {
  test(`a draft can be checked and a tick changed, and both stay after a reload, at ${size.width} × ${size.height}`, async ({ page, api }) => {
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await open(page, /^AI search score: Not checked yet/)
    const brief = panel(page)
    // Opening the panel spends nothing.
    expect(api.checks).toEqual([])
    await brief.getByRole('button', { name: 'Check the draft' }).click()
    await expect(brief.getByText(/^AI search score \d+ of 100$/)).toBeVisible()
    expect(api.checks).toEqual([{ revision: 3 }])
    await expect(brief.getByText('Ranking pages average 50, from 3 of them.')).toBeVisible()
    await expect(brief.getByText('Your draft: “Start at the downpipe', { exact: false })).toBeVisible()
    for (const fact of FACTS) expect(await sidewaysShown(brief.getByRole('list', { name: /^Facts/ }).getByText(fact.text))).toBe(true)
    await expectControlsUnclipped(brief)
    await expectNoPageOverflow(page)

    await brief.getByRole('checkbox', { name: FACTS[4]!.text }).check()
    await brief.getByRole('checkbox', { name: FACTS[5]!.text }).uncheck()
    await expect.poll(() => [api.ticked, api.unticked]).toEqual([[FACTS[4]!.text], [FACTS[5]!.text]])

    await page.reload()
    await open(page, /^AI search score: \d+ of 100/)
    await expect(brief.getByRole('checkbox', { name: FACTS[4]!.text })).toBeChecked()
    await expect(brief.getByRole('checkbox', { name: FACTS[5]!.text })).not.toBeChecked()
  })
}

for (const size of SIZES) {
  test(`a fact can be ignored and brought back without the score moving, at ${size.width} × ${size.height}`, async ({ page, api }) => {
    api.check = { ticks: TICKS, model: 'test', revision: 3, at: '2026-12-26T00:00:00Z' }
    await page.setViewportSize(size)
    await page.goto(`/briefs/${BRIEF_ID}`)
    await open(page, /^AI search score: \d+ of 100/)
    const brief = panel(page)
    const title = brief.getByText(/^AI search score \d+ of 100$/)
    const before = await title.textContent()
    const fact = FACTS[4]!.text
    await brief.getByRole('button', { name: `Ignore: ${fact}` }).click()
    await expect(brief.getByRole('list', { name: 'Facts ignored' }).getByText(fact)).toBeVisible()
    await expect(brief.getByRole('list', { name: 'Facts to cover' }).getByText(fact)).toHaveCount(0)
    await expect(brief.getByRole('button', { name: `Bring back: ${fact}` })).toBeFocused()
    await expect(title).toHaveText(before!)
    await expect.poll(() => api.ignored).toEqual([fact])
    await expectControlsUnclipped(brief)
    await expectNoPageOverflow(page)

    await page.reload()
    await open(page, /^AI search score: \d+ of 100/)
    await brief.getByRole('button', { name: `Bring back: ${fact}` }).click()
    await expect(brief.getByRole('list', { name: 'Facts to cover' }).getByText(fact)).toBeVisible()
    await expect(brief.getByRole('list', { name: 'Facts ignored' })).toHaveCount(0)
    await expect.poll(() => api.ignored).toEqual([])
  })
}

test('writing after a check says the ticks are from an earlier version', async ({ page, api }) => {
  api.check = { ticks: TICKS, model: 'test', revision: 3, at: '2026-12-26T00:00:00Z' }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await open(page, /^AI search score: \d+ of 100/)
  await expect(panel(page).getByText('earlier version')).toHaveCount(0)
  await page.getByRole('textbox', { name: 'Draft' }).click()
  await page.keyboard.type('More. ')
  await expect(panel(page).getByText('The ticks are from an earlier version of this draft.')).toBeVisible()
})

test('a check that fails says why and leaves the button to try again', async ({ page, api }) => {
  api.checkError = 'The AI model did not answer. Try again.'
  await page.goto(`/briefs/${BRIEF_ID}`)
  await open(page, /^AI search score/)
  await panel(page).getByRole('button', { name: 'Check the draft' }).click()
  await expect(panel(page).getByRole('alert')).toHaveText(api.checkError)
  await expect(panel(page).getByRole('button', { name: 'Check the draft' })).toBeEnabled()
})

test('a view-only link shows the ticks but cannot change them or start a check, on a phone', async ({ page, api }) => {
  api.check = { ticks: TICKS, model: 'test', revision: 3, at: '2026-12-26T00:00:00Z' }
  await page.setViewportSize({ width: PHONES[1], height: 700 })
  await page.goto(`/s/${VIEW_TOKEN}`)
  await open(page, /^AI search score: \d+ of 100/)
  const boxes = panel(page).getByRole('checkbox')
  await expect(boxes).toHaveCount(FACTS.length)
  for (const box of await boxes.all()) await expect(box).toBeDisabled()
  await expect(panel(page).getByRole('button', { name: /^Check/ })).toHaveCount(0)
})
