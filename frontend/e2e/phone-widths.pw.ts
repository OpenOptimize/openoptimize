import type { FoundPage } from '../src/lib/types.ts'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectNoPageOverflow, PHONES, sidewaysShown, test } from './fixtures.ts'

// Issue #111: every screen at phone widths. Most screens already fit; these check the ones that did not.

// A results page as search returns it: a title of about sixty characters and a long domain.
const found = (rank: number, note: string | null = null): FoundPage => ({
  keyword: 'how to clean gutters',
  rank,
  url: `https://www.a-rather-long-domain-name-example.com.au/guides/gutters-${rank}`,
  domain: 'www.a-rather-long-domain-name-example.com.au',
  title: `How to clean gutters safely: a step by step guide, part ${rank}`,
  note,
  suggested: rank <= 3,
  choosable: true,
})

for (const width of PHONES) {
  test(`at ${width} px choosing pages shows each title whole and keeps the note`, async ({ page, api }) => {
    api.choosing = [found(1, 'Forum thread'), found(2), found(3), found(4)]
    await page.setViewportSize({ width, height: 740 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const first = page.getByRole('listitem').first()
    const title = first.getByText(/^How to clean gutters safely/)
    await expect(title).toBeVisible()
    // Wraps rather than ending in an ellipsis, so two results can be told apart.
    expect(await title.evaluate((el) => el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1), 'the title is cut short').toBe(true)
    const note = first.getByText('· Forum thread')
    await expect(note).toBeVisible()
    expect(await sidewaysShown(note), 'the note is pushed off by the domain').toBe(true)
    await expectNoPageOverflow(page)
  })
}
