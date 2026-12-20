import type { Brief } from '@openoptimize/scorer'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectNoPageOverflow, reachable, test } from './fixtures.ts'

// The switch above the term list (decision 0057): Keywords, Terms and To do, on a phone and a tablet.

/** The long brief with the keyword as a term, and one "also cover" keyword found by its own search. */
function withKeywords(b: Brief): Brief {
  const term = (id: string, text: string, added?: boolean) => ({ ...b.terms[0]!, id, term: text, variants: [text], tier: 'essential' as const, ...(added ? { added } : {}) })
  return {
    ...b,
    builder: '0.9.0',
    also: ['gutter guards'],
    terms: [term('how-to-clean-gutters', 'how to clean gutters'), term('gutter-guards', 'gutter guards', true), ...b.terms],
    checks: [...b.checks, { id: 'intro', kind: 'keyword_in_intro' }],
    competitors: b.competitors.map((c, i) => ({ ...c, keyword: i === b.competitors.length - 1 ? 'gutter guards' : 'how to clean gutters' })),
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
    await expect(list).toContainText('Target keywords, set when the brief was made. Searched in Australia.')
    await expect(list.getByRole('button', { name: /^how to clean gutters\. / })).toBeVisible()
    await expect(list).toContainText('Keyword in the first 100 words')
    await expect(list).toContainText('Also cover')
    await expect(list).toContainText('2 pages read from its search.')
    await expect(list).toContainText('1 page read from its search.')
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

test('a brief built before keywords were kept as terms says why there is no count', async ({ page, api }) => {
  api.shapeBrief = (b) => ({ ...b, builder: '0.5.2' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await brief.getByRole('button', { name: 'Target keywords' }).click()
  await expect(brief.locator('.brief-terms')).toContainText('No count: this brief was built before keywords were kept as terms.')
  await expect(brief.locator('.brief-terms')).toContainText('The checks below still look for all its words.')
})
