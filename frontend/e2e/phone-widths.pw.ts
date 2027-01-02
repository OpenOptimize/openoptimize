import type { FoundPage } from '../src/lib/types.ts'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectNoPageOverflow, PHONES, sidewaysShown, test } from './fixtures.ts'

// Issue #111: every screen at phone widths. Most screens already fit; these check the ones that did not.

// A results page as search returns it: a title of about sixty characters and a long domain.
const found = (rank: number, note: string | null = null, choosable = true): FoundPage => ({
  keyword: 'how to clean gutters',
  rank,
  url: `https://www.a-rather-long-domain-name-example.com.au/guides/gutters-${rank}`,
  domain: 'www.a-rather-long-domain-name-example.com.au',
  title: `How to clean gutters safely: a step by step guide, part ${rank}`,
  note,
  suggested: rank <= 3,
  choosable,
})

// The longest notes the build writes: one fixed, one that names another keyword.
const NOT_AN_ARTICLE = 'Not an article (video, social, forum or shop)'
const LISTED = 'Already listed under "how to clean gutters without a ladder from the ground"'

for (const width of [...PHONES, 640, 1024, 1440]) {
  test(`at ${width} px choosing pages shows each title whole and each note in full beside Open`, async ({ page, api }) => {
    // A result already listed under another keyword cannot be chosen, so it has no Open link.
    api.choosing = [found(1, NOT_AN_ARTICLE), found(2, LISTED, false), found(3), found(4)]
    await page.setViewportSize({ width, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const rows = page.getByRole('listitem')
    await expect(rows.first().getByText(/^How to clean gutters safely/)).toBeVisible()
    // Below 640 px every title wraps rather than ending in an ellipsis, so results can be told apart.
    if (width < 640) {
      for (const title of await rows.getByText(/^How to clean gutters safely/).all()) {
        expect(await title.evaluate((el) => el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1), 'a title is cut short').toBe(true)
      }
    }
    for (const [i, text] of [[0, NOT_AN_ARTICLE], [1, LISTED]] as const) {
      const note = rows.nth(i).getByText(`· ${text}`)
      await expect(note).toBeVisible()
      expect(await sidewaysShown(note), `"${text}" is cut off`).toBe(true)
      expect(await note.evaluate((el) => el.scrollWidth <= el.clientWidth + 1), `"${text}" runs past its box`).toBe(true)
      const noteBox = (await note.boundingBox())!
      const open = rows.nth(i).getByRole('link', { name: 'Open' })
      // Up to Open where there is one, or the row's own edge where there is not.
      const limit = (await open.count()) ? (await open.boundingBox())!.x : await rows.nth(i).evaluate((el) => el.getBoundingClientRect().right)
      expect(noteBox.x + noteBox.width, `"${text}" runs into Open or past the row`).toBeLessThanOrEqual(limit + 1)
    }
    await expectNoPageOverflow(page)
  })
}

test('at 390 px the whole of the search box’s hint can be read', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto('/briefs')
  const search = page.getByRole('searchbox', { name: 'Search briefs and keywords' }).or(page.getByRole('textbox', { name: 'Search briefs and keywords' }))
  await expect(search).toHaveAttribute('placeholder', 'Search briefs')
  await page.evaluate(() => document.fonts.ready)
  const fits = await search.evaluate((el: HTMLInputElement) => {
    const pen = document.createElement('canvas').getContext('2d')!
    pen.font = getComputedStyle(el).font
    return pen.measureText(el.placeholder).width <= el.clientWidth
  })
  expect(fits).toBe(true)
})

for (const width of [360, 390, 640, 1024, 1440]) {
  test(`at ${width} px the Rebuild brief bar sits on the bottom edge of Pages, with no rows showing below it`, async ({ page, api }) => {
    api.shapeBrief = (b) => ({
      ...b,
      competitors: Array.from({ length: 20 }, (_, i) => ({ rank: i + 1, url: `https://site${i + 1}.example/`, domain: `site${i + 1}.example`, title: `Page ${i + 1}`, words: 1500, subheadings: 5, excluded: null, score: 60 })),
    })
    await page.setViewportSize({ width, height: width < 640 ? 740 : 900 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const brief = page.getByRole('complementary', { name: 'Brief' })
    // Below 1024 px the brief is a drawer, opened by the score.
    if (width < 1024) await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
    await brief.getByRole('button', { name: /^Pages/ }).click()
    const rebuild = brief.getByRole('button', { name: 'Rebuild brief' })
    await expect(rebuild).toBeVisible()
    // Measured at the top and part way down, so a bar that only lines up at the very end does not pass.
    const gaps = await rebuild.evaluate((button) => {
      const bar = button.parentElement!
      let scroller = bar.parentElement!
      while (getComputedStyle(scroller).overflowY !== 'auto') scroller = scroller.parentElement!
      const gap = () => scroller.getBoundingClientRect().bottom - bar.getBoundingClientRect().bottom
      const room = scroller.scrollHeight - scroller.clientHeight
      const top = gap()
      scroller.scrollTop = Math.round(room / 2)
      const at = scroller.scrollTop
      const middle = gap()
      scroller.scrollTop = room
      // At the very end the bar is the last thing in the panel, with no padding left showing under it.
      const end = gap()
      return { room, at, top, middle, end }
    })
    expect(gaps.room, 'the list is long enough to scroll').toBeGreaterThan(100)
    expect(gaps.at, 'scrolled part way, not to either end').toBeGreaterThan(0)
    expect(gaps.at).toBeLessThan(gaps.room)
    expect(Math.abs(gaps.top), 'space under the bar before scrolling').toBeLessThanOrEqual(1)
    expect(Math.abs(gaps.middle), 'space under the bar part way down').toBeLessThanOrEqual(1)
    expect(Math.abs(gaps.end), 'space under the bar at the end').toBeLessThanOrEqual(1)
  })
}

test.describe('on a touch screen', () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 740 } })

  // Safari on iPhone zooms the page into any field with text under 16px, and leaves it zoomed.
  for (const path of ['/briefs', '/briefs/new', `/briefs/${BRIEF_ID}`, '/settings/scoring', '/settings/people', '/account']) {
    test(`no field on ${path} is small enough for Safari to zoom into`, async ({ page }) => {
      await page.goto(path)
      await expect(page.locator('main h1, main [role="textbox"]').first()).toBeVisible()
      const small = await page.locator('input:not([type="checkbox"], [type="radio"]), select, textarea, [contenteditable="true"]').evaluateAll((fields) =>
        fields.filter((f) => parseFloat(getComputedStyle(f).fontSize) < 16).map((f) => f.getAttribute('aria-label') ?? f.outerHTML.slice(0, 80)))
      expect(small).toEqual([])
    })
  }

  test('nor is one in Social sharing', async ({ page }) => {
    await page.goto(`/briefs/${BRIEF_ID}`)
    await page.getByRole('button', { name: /Open the brief\.$/ }).click()
    await page.getByRole('group', { name: 'Show in the side panel' }).getByRole('button', { name: 'Publishing' }).click()
    await page.getByRole('button', { name: 'Social sharing' }).click()
    for (const name of ['Social title', 'Social description']) await expect(page.getByRole('textbox', { name })).toHaveCSS('font-size', '16px')
  })
})

for (const width of [...PHONES, 640, 1024]) {
  test(`at ${width} px every shared link shows all it says and can be copied and ended`, async ({ page }) => {
    await page.setViewportSize({ width, height: 740 })
    await page.goto('/links')
    const list = page.getByRole('region', { name: 'Shared links' })
    await expect(list.getByRole('button', { name: 'Copy link' }).first()).toBeVisible()
    await expectNoPageOverflow(page)
    expect(await list.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    for (const part of [list.getByText('Last opened:').locator('visible=true').first(), list.getByRole('button', { name: 'End', exact: true }).first()]) {
      expect(await sidewaysShown(part), 'it runs off the side').toBe(true)
    }
  })
}
