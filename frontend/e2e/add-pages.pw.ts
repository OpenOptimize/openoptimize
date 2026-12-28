import type { FoundPage } from '../src/lib/types.ts'
import { BRIEF_ID } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, test } from './fixtures.ts'

// Pages added to a brief by address (issue #454).
const found = (rank: number, more: Partial<FoundPage> = {}): FoundPage => ({
  keyword: 'gutters', rank, url: `https://site${rank}.example/`, domain: `site${rank}.example`, title: `Page ${rank}`, note: null, suggested: rank <= 2, choosable: true, ...more,
})
const LONG = `https://mine.example/${'a-very-long-address-'.repeat(8)}`

for (const width of [375, 1280]) {
  test(`at ${width} px addresses are added with the keyboard while the pages are chosen`, async ({ page, api }) => {
    api.choosing = [1, 2, 3].map((n) => found(n))
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const section = page.getByRole('region', { name: 'Add your own pages' })
    const box = section.getByRole('textbox', { name: 'Page addresses' })
    const build = page.getByRole('button', { name: 'Build brief' })
    await box.focus()
    // One new, one the search listed, and one that is not a public address.
    await page.keyboard.insertText(`${LONG}\nhttp://www.site3.example\nhttp://localhost/`)
    // Building now would leave out what was typed, so it waits.
    await expect(build).toBeDisabled()
    await page.keyboard.press('Tab')
    await page.keyboard.press('Enter')

    await expect(section.getByRole('status')).toHaveText('Not a public web address: http://localhost/')
    await expect(box).toHaveValue('http://localhost/')
    await expect(section.getByRole('checkbox', { name: /mine\.example · Added by you/ })).toBeChecked()
    await expect(page.getByRole('checkbox', { name: /Page 3/ })).toBeChecked()
    await expectControlsUnclipped(section)
    await expectNoPageOverflow(page)

    await box.fill('')
    await page.getByRole('checkbox', { name: /Page 1/ }).uncheck()
    await build.press('Enter')
    await expect.poll(() => api.choices).toEqual([{ to: 'pages', body: { urls: [2, 3].map((n) => found(n).url), added: [LONG] } }])
  })

  test(`at ${width} px a built brief shows its added pages and takes more`, async ({ page, api }) => {
    const row = (url: string, excluded: string | null) => ({ rank: 0, url, domain: new URL(url).hostname, title: '', words: 900, subheadings: 2, excluded, score: excluded ? null : 55, added: true })
    api.shapeBrief = (b) => ({ ...b, competitors: [...b.competitors, row('https://mine.example/a', null), row('https://closed.example/b', 'Could not be read (HTTP 403)')] })
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    if (width < 1024) await page.locator('.card.page').getByRole('button', { name: /^Score \d+ of 100\. Open the brief\.$/ }).click()
    const pages = page.getByRole('button', { name: /^Pages/ })
    await pages.scrollIntoViewIfNeeded()
    await expect(pages).toHaveAccessibleName('Pages: 4 of 5 read, 1 added by you')
    await pages.click()
    const section = page.getByRole('region', { name: 'Add your own pages' })
    await expect(section.getByRole('checkbox', { name: /mine\.example/ })).toBeChecked()
    await expect(section.getByText(/Could not be read \(HTTP 403\)/)).toBeVisible()

    await section.getByRole('checkbox', { name: /mine\.example/ }).press('Space')
    await section.getByRole('textbox', { name: 'Page addresses' }).fill('new.example/guide')
    await section.getByRole('button', { name: 'Add', exact: true }).press('Enter')
    await expect(section.getByRole('status')).toHaveText('1 added.')
    await expectControlsUnclipped(section)
    await expectNoPageOverflow(page)
    // The presets are for results: what is added keeps its tick.
    await page.getByRole('button', { name: 'Top 10' }).click()
    await page.getByRole('button', { name: 'Rebuild brief' }).press('Enter')
    await expect.poll(() => api.choices).toEqual([{ to: 'pages', body: {
      urls: [...[1, 2, 3].map((n) => `https://site${n}.example/`), 'https://closed.example/b'], added: ['https://new.example/guide'],
    } }])
  })
}
