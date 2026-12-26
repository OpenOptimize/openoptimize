import { BRIEF_ID } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, PHONES, reachable, test } from './fixtures.ts'
import { withGoogle, withKeywords } from './brief-shapes.ts'

// The brief panel's order (decision 0079): score, small buttons, target keywords, Do next, then Terms
// with its tabs and the To do only switch.

const three = (b: Parameters<typeof withKeywords>[0]) => withGoogle(withKeywords(b, 'gutter guards', 'gutter cleaning tools'))

test('at 1366 × 768 with three target keywords the first terms show without scrolling, and the controls sit on one line', async ({ page, api }) => {
  api.shapeBrief = three
  // The writer's brief folded, as a writer leaves it once read.
  await page.addInitScript(() => localStorage.setItem('openoptimize.writer-brief', 'closed'))
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const brief = page.getByRole('complementary', { name: 'Brief' })

  await expect(brief.getByRole('heading', { name: 'Target keywords' })).toBeVisible()
  const first = brief.locator('.brief-terms .tag').first()
  await expect(first).toBeVisible()
  expect(await reachable(first)).toBe(true)
  expect(await brief.locator('.brief-body').evaluate((el) => el.scrollTop)).toBe(0)

  // The two scores sit side by side, each opening its own view.
  const content = brief.locator('[data-opens="score"]')
  const aiScore = brief.locator('[data-opens="ai"]')
  const [left, right] = [await content.boundingBox(), await aiScore.boundingBox()]
  expect(Math.abs(left!.y - right!.y)).toBeLessThan(1)
  expect(Math.abs(left!.width - right!.width)).toBeLessThan(2)
  expect(left!.x + left!.width).toBeLessThanOrEqual(right!.x)

  // The tabs and the switch share a line.
  const tabs = brief.getByRole('group', { name: 'Which terms' })
  const todo = brief.getByRole('switch', { name: 'To do only' })
  const [a, b] = [await tabs.boundingBox(), await todo.boundingBox()]
  expect(Math.abs(a!.y + a!.height / 2 - (b!.y + b!.height / 2))).toBeLessThan(4)
  expect(a!.x + a!.width).toBeLessThanOrEqual(b!.x)
  await page.screenshot({ path: 'test-results/brief-panel/three-keywords-1366.png' })
})

for (const width of [...PHONES, 768]) {
  test(`at ${width} px the keywords sit above the terms, and the tabs and switch can be reached`, async ({ page, api }) => {
    api.shapeBrief = three
    await page.setViewportSize({ width, height: 844 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
    const brief = page.getByRole('complementary', { name: 'Brief' })
    await expect(brief).toBeVisible()

    // Both scores fit on one line, with their names and what to do next in full.
    const content = brief.locator('[data-opens="score"]')
    const aiScore = brief.locator('[data-opens="ai"]')
    await expect(aiScore).toHaveAccessibleName('AI search score: Not checked yet')
    const [left, right] = [await content.boundingBox(), await aiScore.boundingBox()]
    expect(Math.abs(left!.y - right!.y)).toBeLessThan(1)
    for (const card of [content, aiScore]) {
      expect(await reachable(card)).toBe(true)
      expect(await card.locator('.truncate').evaluateAll((els) => els.every((el) => el.scrollWidth <= el.clientWidth))).toBe(true)
    }

    // The main keyword first, each with its count, and none of them among the terms.
    const rows = brief.locator('[data-opens^="keyword:"]')
    await expect(rows).toHaveText([/^how to clean gutters\d+\/1–3$/, /^gutter guards\d+\/1–3$/, /^gutter cleaning tools\d+\/1–3$/])
    await expect(brief.locator('.brief-terms .tag')).toHaveCount(80)
    await expect(brief.locator('.brief-terms')).not.toContainText('gutter guards')

    // The tabs with their counts and the switch fit on one line, and each can be tapped.
    const all = brief.getByRole('button', { name: 'All, 80 terms' })
    const nlp = brief.getByRole('button', { name: 'NLP, 40 terms' })
    const other = brief.getByRole('button', { name: 'Other, 40 terms' })
    const todo = brief.getByRole('switch', { name: 'To do only' })
    await todo.scrollIntoViewIfNeeded()
    for (const control of [all, nlp, other, todo]) expect(await reachable(control)).toBe(true)
    const tops = await Promise.all([all, other, todo].map(async (c) => { const r = (await c.boundingBox())!; return r.y + r.height / 2 }))
    expect(Math.max(...tops) - Math.min(...tops)).toBeLessThan(4)
    expect(await all.evaluate((el) => el.scrollHeight <= el.clientHeight + 1)).toBe(true)
    await expectNoPageOverflow(page)
    await page.screenshot({ path: `test-results/brief-panel/panel-${width}.png` })

    // Covered counts every coverage term, whichever tab is open.
    await expect(brief.getByText('0 of 80 covered')).toBeVisible()
    await nlp.click()
    await expect(nlp).toHaveAttribute('aria-pressed', 'true')
    await expect(brief.locator('.brief-terms .tag')).toHaveCount(40)
    await expect(brief.getByText('0 of 80 covered')).toBeVisible()

    // The switch works on the tab that is open, and stays on when the tab changes.
    await todo.click()
    await expect(todo).toHaveAttribute('aria-checked', 'true')
    await other.click()
    await expect(todo).toHaveAttribute('aria-checked', 'true')
    await expect(brief.locator('.brief-terms .tag')).toHaveCount(40)
    await todo.click()

    // A keyword opens its own view, and Back returns to the list.
    await rows.nth(1).scrollIntoViewIfNeeded()
    await rows.nth(1).click()
    await expect(brief.locator('.brief-panel .h-12')).toContainText('Target keyword')
    await expect(brief).toContainText('Also cover. Its search added 1 page.')
    await brief.getByRole('button', { name: 'Back' }).click()
    await expect(rows.nth(1)).toBeFocused()
  })
}

test('the entity list fits a phone, says why a word was left out and adds it as a term', async ({ page, api }) => {
  api.shapeBrief = three
  await page.setViewportSize({ width: 375, height: 760 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await brief.getByRole('button', { name: 'NLP, 40 terms' }).click()
  await brief.getByRole('button', { name: 'View all 43 entities' }).click()
  await expect(brief.getByRole('table')).toContainText('Everyday word')
  await expect(brief.getByRole('table')).toContainText('Part of another term')
  await expectControlsUnclipped(brief)
  await expectNoPageOverflow(page)
  await page.screenshot({ path: 'test-results/brief-panel/entities-375.png' })

  // Sorting by name puts the words in order.
  await brief.getByRole('button', { name: 'Entity', exact: true }).click()
  await expect(brief.getByRole('columnheader', { name: 'Entity' })).toHaveAttribute('aria-sort', 'ascending')

  await brief.getByRole('button', { name: 'roof', exact: true }).click()
  await expect(brief.locator('.brief-panel .h-12')).toContainText('Entity')
  await expect(brief).toContainText('Not in terms')
  // The explanation opens on a tap.
  await brief.getByRole('button', { name: 'About Everyday word' }).click()
  await expect(page.getByText('Too common in everyday English to be a useful target. You can still add it.')).toBeVisible()
  await page.keyboard.press('Escape')
  await brief.getByRole('button', { name: 'Add term' }).click()
  await expect.poll(() => api.writes.some((w) => w.startsWith('PUT') && w.endsWith('/terms'))).toBe(true)
})

test('a term Google recognises shows its NLP badge, Google NLP section and salience by page', async ({ page, api }) => {
  api.shapeBrief = three
  await page.addInitScript(() => localStorage.setItem('openoptimize.writer-brief', 'closed'))
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await brief.locator('[data-opens="term:term-1"]').click()
  await expect(brief.locator('.badge')).toHaveText('NLP')
  const google = brief.getByRole('region', { name: 'Google NLP' })
  await expect(google).toContainText('Salience')
  await expect(google).toContainText('Product')
  await expect(google.getByRole('link', { name: 'Rain gutter' })).toHaveAttribute('href', 'https://en.wikipedia.org/wiki/Rain_gutter')
  await expect(brief.getByRole('columnheader', { name: 'Salience' })).toBeVisible()
  await expect(brief.getByRole('row', { name: /site2\.example/ })).toContainText('–')
  await page.screenshot({ path: 'test-results/brief-panel/term-nlp-1366.png' })

  // A term only OpenOptimize picked has none of it.
  await brief.getByRole('button', { name: 'Back' }).click()
  await brief.locator('[data-opens="term:term-2"]').click()
  await expect(brief.locator('.badge')).toHaveCount(0)
  await expect(brief.getByRole('region', { name: 'Google NLP' })).toHaveCount(0)
  await expect(brief.getByRole('columnheader', { name: 'Salience' })).toHaveCount(0)
})

test('a brief with no Google data shows one keyword, no tabs and the switch beside the heading', async ({ page, api }) => {
  api.shapeBrief = (b) => withKeywords(b)
  await page.setViewportSize({ width: 375, height: 760 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await expect(brief.getByRole('heading', { name: 'Target keyword', exact: true })).toBeVisible()
  await expect(brief.getByRole('group', { name: 'Which terms' })).toHaveCount(0)
  const todo = brief.getByRole('switch', { name: 'To do only' })
  await todo.scrollIntoViewIfNeeded()
  expect(await reachable(todo)).toBe(true)
  await page.screenshot({ path: 'test-results/brief-panel/one-keyword-no-google-375.png' })
  // Nothing is in range yet, so every term is still to do.
  await todo.click()
  await expect(todo).toHaveAttribute('aria-checked', 'true')
  await expect(brief.locator('.brief-terms .tag')).toHaveCount(80)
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
  const row = brief.locator('[data-opens="keyword:1"]')
  await row.scrollIntoViewIfNeeded()
  expect(await reachable(row)).toBe(true)
  expect(await reachable(row.locator('b'))).toBe(true)
  await expectNoPageOverflow(page)
  await row.click()
  await expect(brief.locator('.ev-title')).toHaveText(long)
  expect(await brief.locator('.ev').evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
})

test('a long unbroken keyword left out wraps its explanation on a phone', async ({ page, api }) => {
  const id = 'XJ9000PROGUTTERVACATTACHMENTKITREPLACEMENTWANDEXTENSIONSETWITHHOSEADAPTERANDNOZZLE'
  api.shapeBrief = (b) => ({ ...b, keyword: id, keywordTokens: [id.toLowerCase()], off: [{ ...b.terms[0]!, id: 'kw', term: id, variants: [id], at: 0 }] })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  const row = brief.locator('[data-opens="keyword:0"]')
  await expect(row).toContainText('No count')
  expect(await reachable(row)).toBe(true)
  await row.click()
  await expect(brief.locator('.ev')).toContainText('No count: it was left out of the terms')
  expect(await brief.locator('.ev').evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await expectNoPageOverflow(page)
})

test('a brief built before keywords were kept as terms says why there is no count', async ({ page, api }) => {
  api.shapeBrief = (b) => ({ ...b, builder: '0.5.2' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
  const brief = page.getByRole('complementary', { name: 'Brief' })
  await brief.locator('[data-opens="keyword:0"]').click()
  await expect(brief.locator('.ev')).toContainText('No count: this brief was built before keywords were kept as terms.')
  await expect(brief.locator('.ev')).toContainText('The checks below still apply.')
})

test('opening a keyword or a term never scrolls the page itself', async ({ page, api }) => {
  api.shapeBrief = three
  await page.setViewportSize({ width: 1366, height: 768 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const brief = page.getByRole('complementary', { name: 'Brief' })
  const still = () => page.evaluate(() => ({ y: window.scrollY, taller: document.documentElement.scrollHeight - window.innerHeight }))
  // The view is longer than the panel, so its last lines sit below the window until it is scrolled.
  await brief.locator('[data-opens="keyword:0"]').click()
  await expect(brief.getByRole('heading', { name: 'Checks' })).toBeAttached()
  expect(await still()).toEqual({ y: 0, taller: 0 })
  await brief.getByRole('button', { name: 'Back' }).click()
  await brief.locator('.brief-terms .tag').first().click()
  await expect(brief.getByRole('heading', { name: 'Ranking pages' })).toBeAttached()
  expect(await still()).toEqual({ y: 0, taller: 0 })
})
