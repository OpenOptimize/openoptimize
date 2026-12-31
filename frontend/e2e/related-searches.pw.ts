import type { FoundPage } from '../src/lib/types.ts'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, test } from './fixtures.ts'

// Related searches offered while the pages are chosen (issue #450).
const found = (keyword: string, rank: number, more: Partial<FoundPage> = {}): FoundPage => ({
  keyword, rank, url: `https://${keyword.replaceAll(' ', '-')}${rank}.example/`, domain: `${keyword.replaceAll(' ', '-')}${rank}.example`,
  title: `${keyword}, page ${rank}`, note: null, suggested: rank <= 3, choosable: true, ...more,
})
const MAIN = 'how to clean gutters'
const RELATED = ['how to clean gutters from the ground without a ladder', 'gutter cleaning cost', 'gutter guard']

for (const width of [375, 1280]) {
  test(`at ${width} px related searches are picked with the keyboard, searched and added, and the selections stay`, async ({ page, api }) => {
    api.choosing = [1, 2, 3, 4].map((n) => found(MAIN, n))
    api.choosingWith = { related: RELATED }
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const section = page.getByRole('region', { name: 'Also cover related searches' })
    await expect(section.getByText(/costs one more search/)).toBeVisible()
    // One page cleared and one selected by hand, before any search.
    await page.getByRole('checkbox', { name: /page 1/ }).uncheck()
    await page.getByRole('checkbox', { name: /page 4/ }).check()

    const cost = section.getByRole('button', { name: 'gutter cleaning cost' })
    await cost.focus()
    await page.keyboard.press('Space')
    await expect(cost).toHaveAttribute('aria-pressed', 'true')
    await section.getByRole('button', { name: RELATED[0]! }).click()
    // Building now would drop what was picked, so it waits.
    await expect(page.getByRole('button', { name: 'Build brief' })).toBeDisabled()
    await section.getByRole('button', { name: RELATED[0]! }).click()
    await expectControlsUnclipped(section)
    await expectNoPageOverflow(page)
    await section.getByRole('button', { name: 'Search for 1 more keyword' }).press('Enter')

    await expect.poll(() => api.choices).toEqual([{ to: 'also', body: { also: ['gutter cleaning cost'], urls: [2, 3, 4].map((n) => found(MAIN, n).url), added: [], unticked: [] } }])

    api.choosing = [...[1, 2, 3, 4].map((n) => found(MAIN, n, { ticked: n > 1 })), ...[1, 2].map((n) => found('gutter cleaning cost', n, { ticked: true }))]
    api.choosingWith = { related: [RELATED[0]!, 'gutter guard'], also: ['gutter cleaning cost'] }
    api.building = false
    await expect(page.getByRole('heading', { name: 'gutter cleaning cost' })).toBeVisible({ timeout: 6000 })
    await expect(page.getByRole('checkbox', { name: `${MAIN}, page 1` })).not.toBeChecked()
    await expect(page.getByRole('checkbox', { name: `${MAIN}, page 4` })).toBeChecked()
    await expect(page.getByText('5 chosen. Pick at least 3.')).toBeVisible()
    await expect(section.getByRole('button', { name: 'gutter cleaning cost' })).toHaveCount(0)
  })
}

test('selections wait while the search is being asked for, so none is lost', async ({ page, api }) => {
  api.choosing = [1, 2, 3, 4].map((n) => found(MAIN, n))
  api.choosingWith = { related: RELATED }
  let answer = () => {}
  const held = new Promise<void>((done) => { answer = done })
  await page.route(`**/api/briefs/${BRIEF_ID}/also`, async (route) => {
    await held
    await route.fulfill({ status: 409, json: { detail: 'The brief is being built.' } })
  })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.getByRole('button', { name: 'gutter guard' }).click()
  await page.getByRole('button', { name: 'Search for 1 more keyword' }).click()
  await expect(page.getByRole('checkbox', { name: /page 4/ })).toBeDisabled()
  answer()
  await expect(page.getByText('The brief is being built.')).toBeVisible()
  await page.getByRole('checkbox', { name: /page 4/ }).check()
  await expect(page.getByRole('checkbox', { name: /page 4/ })).toBeChecked()
})

test('a search that failed says so above the pages that were there', async ({ page, api }) => {
  api.choosing = [1, 2, 3].map((n) => found(MAIN, n, { ticked: n < 3 }))
  api.choosingWith = { related: RELATED, error: 'The extra search did not work, so no pages were added. The search service did not answer.' }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByText('The extra search did not work, so no pages were added. The search service did not answer.')).toBeVisible()
  await expect(page.getByText('2 chosen. Pick at least 3.')).toBeVisible()
})

test('with no related searches nothing is offered', async ({ page, api }) => {
  api.choosing = [1, 2, 3].map((n) => found(MAIN, n))
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByRole('button', { name: 'Build brief' })).toBeVisible()
  await expect(page.getByText('Also cover related searches')).toHaveCount(0)
})
