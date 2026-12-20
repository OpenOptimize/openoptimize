import type { Brief } from '@openoptimize/scorer'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectNoPageOverflow, reachable, test } from './fixtures.ts'

// The switch above the term list (decision 0057): Keywords, Terms and To do, on a phone and a tablet.

/** The long brief with the keyword as a term, and one "also cover" keyword found by its own search. */
function withKeywords(b: Brief, also = 'gutter guards'): Brief {
  const term = (id: string, text: string, added?: boolean) => ({ ...b.terms[0]!, id, term: text, variants: [text], tier: 'essential' as const, ...(added ? { added } : {}) })
  return {
    ...b,
    builder: '0.9.0',
    also: [also],
    terms: [term('how-to-clean-gutters', 'how to clean gutters'), term('gutter-guards', also, true), ...b.terms],
    checks: [...b.checks, { id: 'intro', kind: 'keyword_in_intro' }],
    competitors: b.competitors.map((c, i) => ({ ...c, keyword: i === b.competitors.length - 1 ? also : 'how to clean gutters' })),
  }
}

for (const width of [390, 768]) {
  test(`at ${width} px the target keywords are one tap away and kept apart from the terms`, async ({ page, api }) => {
    api.shapeBrief = withKeywords
    await page.setViewportSize({ width, height: 844 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
    const brief = page.getByRole('complementary', { name: 'Brief' })
    await expect(brief).toBeVisible()

    // Terms is the default, and lists the coverage terms only.
    const terms = brief.getByRole('button', { name: 'Terms', exact: true })
    const keywords = brief.getByRole('button', { name: 'Target keywords' })
    await expect(terms).toHaveAttribute('aria-pressed', 'true')
    await expect(brief.locator('.brief-terms .tag')).toHaveCount(80)
    await expect(brief.locator('.brief-terms')).not.toContainText('gutter guards')

    // The switch fits on one line, and every choice can be reached and tapped.
    const bar = brief.locator('.brief-filter .seg')
    expect(await bar.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
    await keywords.scrollIntoViewIfNeeded()
    for (const choice of [keywords, terms, brief.getByRole('button', { name: 'To do', exact: true })]) expect(await reachable(choice)).toBe(true)

    await keywords.click()
    await expect(keywords).toHaveAttribute('aria-pressed', 'true')
    const list = brief.locator('.brief-terms')
    await expect(list).toContainText('Target keywords, set when the brief was made, for Australia.')
    await expect(list.getByRole('button', { name: /^how to clean gutters\. / })).toBeVisible()
    await expect(list).toContainText('Keyword in the first 100 words')
    await expect(list).toContainText('Also cover')
    await expect(list).toContainText('2 pages listed under it.')
    await expect(list).toContainText('Its search added 1 page.')
    await expectNoPageOverflow(page)
    // Kept for the pull request's screenshots.
    await page.screenshot({ path: `test-results/target-keywords/keywords-${width}.png` })

    // A keyword opens the same view a term chip does, and Back returns to the keywords.
    const also = list.getByRole('button', { name: /^gutter guards\. / })
    await also.scrollIntoViewIfNeeded()
    await also.click()
    await expect(brief.getByText('Why this term')).toBeVisible()
    await brief.getByRole('button', { name: 'Back' }).click()
    await expect(keywords).toHaveAttribute('aria-pressed', 'true')

    await terms.click()
    await expect(brief.locator('.brief-terms .tag')).toHaveCount(80)
    await page.screenshot({ path: `test-results/target-keywords/terms-${width}.png` })
  })
}

test('on desktop the views share one scroller, so Keywords starts at its top after scrolling down Terms', async ({ page, api }) => {
  api.shapeBrief = withKeywords
  // With the writer's brief folded, the term list has the panel's height to scroll in.
  await page.addInitScript(() => localStorage.setItem('openoptimize.writer-brief', 'closed'))
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const brief = page.getByRole('complementary', { name: 'Brief' })
  const list = brief.locator('.brief-terms')
  await expect(list.locator('.tag').first()).toBeVisible()
  await list.evaluate((el) => { el.scrollTop = el.scrollHeight })
  expect(await list.evaluate((el) => el.scrollTop)).toBeGreaterThan(0)
  await brief.getByRole('button', { name: 'Target keywords' }).click()
  expect(await list.evaluate((el) => el.scrollTop)).toBe(0)
  await expect(list.getByText('Main keyword')).toBeInViewport()
})

test('a keyword as long as the form allows wraps inside the panel on a phone, count and all', async ({ page, api }) => {
  // 120 characters, the most the New brief screen takes.
  const long = 'best way to clean gutters on a two storey house without any ladder using a wet dry vacuum and gutter wand attachment kit'
  expect(long.length).toBe(120)
  api.shapeBrief = (b) => withKeywords(b, long)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await brief.getByRole('button', { name: 'Target keywords' }).click()
  const chip = brief.getByRole('button', { name: new RegExp(`^${long}\\. `) })
  await chip.scrollIntoViewIfNeeded()
  expect(await reachable(chip)).toBe(true)
  expect(await reachable(chip.locator('b'))).toBe(true)
  await expectNoPageOverflow(page)
})

test('a long unbroken keyword left out wraps its explanation on a phone', async ({ page, api }) => {
  const id = 'XJ9000PROGUTTERVACATTACHMENTKITREPLACEMENTWANDEXTENSIONSETWITHHOSEADAPTERANDNOZZLE'
  api.shapeBrief = (b) => ({ ...b, keyword: id, keywordTokens: [id.toLowerCase()], off: [{ ...b.terms[0]!, id: 'kw', term: id, variants: [id], at: 0 }] })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await brief.getByRole('button', { name: 'Target keywords' }).click()
  const list = brief.locator('.brief-terms')
  await expect(list).toContainText('No count: it was left out of the terms')
  expect(await list.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await expectNoPageOverflow(page)
})

test('a brief built before keywords were kept as terms says why there is no count', async ({ page, api }) => {
  api.shapeBrief = (b) => ({ ...b, builder: '0.5.2' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await brief.getByRole('button', { name: 'Target keywords' }).click()
  await expect(brief.locator('.brief-terms')).toContainText('No count: this brief was built before keywords were kept as terms.')
  await expect(brief.locator('.brief-terms')).toContainText('The keyword checks below still apply.')
})
