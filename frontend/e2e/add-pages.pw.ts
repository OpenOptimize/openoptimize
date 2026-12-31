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
    await expect.poll(() => api.choices).toEqual([{ to: 'pages', body: { urls: [2, 3].map((n) => found(n).url), added: [LONG], unticked: [] } }])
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
    await section.getByRole('textbox', { name: 'Page addresses' }).fill('new.example/guide spare.example')
    await section.getByRole('button', { name: 'Add', exact: true }).press('Enter')
    await expect(section.getByRole('status')).toHaveText('2 added.')
    // Added, then cleared: it is still sent, so it stays in the list.
    await section.getByRole('checkbox', { name: /spare\.example/ }).uncheck()
    await expectControlsUnclipped(section)
    await expectNoPageOverflow(page)
    // The presets are for results: what is added keeps its selection.
    await page.getByRole('button', { name: 'Top 10' }).click()
    await page.getByRole('button', { name: 'Rebuild brief' }).press('Enter')
    await expect.poll(() => api.choices).toEqual([{ to: 'pages', body: {
      urls: [...[1, 2, 3].map((n) => `https://site${n}.example/`), 'https://closed.example/b'], added: ['https://new.example/guide'], unticked: ['https://spare.example/'],
    } }])
  })
}

for (const width of [375, 1280]) {
  test(`at ${width} px a search with too few results asks for pages of your own`, async ({ page, api }) => {
    api.choosing = [found(1)]
    await page.setViewportSize({ width, height: 800 })
    await page.goto(`/briefs/${BRIEF_ID}`)
    const few = page.getByText('The search found only 1 page to read. A brief needs at least 3, so add pages of your own below.')
    await expect(few).toBeVisible()
    await page.getByRole('textbox', { name: 'Page addresses' }).fill('one.example two.example')
    await page.getByRole('button', { name: 'Add', exact: true }).press('Enter')
    await expect(few).toHaveCount(0)
    await expectNoPageOverflow(page)
    await expect(page.getByRole('button', { name: 'Build brief' })).toBeEnabled()
  })
}

test('an extra search waits for an address still in the box', async ({ page, api }) => {
  api.choosing = [1, 2, 3].map((n) => found(n))
  api.choosingWith = { related: ['gutter guard'] }
  await page.goto(`/briefs/${BRIEF_ID}`)
  const box = page.getByRole('textbox', { name: 'Page addresses' })
  await box.fill('mine.example')
  await page.getByRole('button', { name: 'gutter guard' }).click()
  const search = page.getByRole('button', { name: 'Search for 1 more keyword' })
  await expect(search).toBeDisabled()
  await expect(page.getByText('Add the address you typed below first, or clear it.')).toBeVisible()
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await search.click()
  await expect.poll(() => api.choices.map((c) => c.body.added)).toEqual([['https://mine.example/']])
})

test('an address too long to send is refused when it is added', async ({ page, api }) => {
  api.choosing = [1, 2, 3].map((n) => found(n, { suggested: true }))
  await page.setViewportSize({ width: 375, height: 800 })
  await page.goto(`/briefs/${BRIEF_ID}`)
  const section = page.getByRole('region', { name: 'Add your own pages' })
  const box = section.getByRole('textbox', { name: 'Page addresses' })
  await box.fill(`https://mine.example/${'x'.repeat(2048)}`)
  await section.getByRole('button', { name: 'Add', exact: true }).press('Enter')
  await expect(section.getByRole('status')).toHaveText(/^Too long, at more than 2,048 characters: https:\/\/mine\.example\/x+…$/)
  await expect(section.getByRole('checkbox')).toHaveCount(0)
  await expectNoPageOverflow(page)
  await box.fill('')
  await expect(page.getByRole('button', { name: 'Build brief' })).toBeEnabled()
})

test('pages a build could not read are changed, with why beside each', async ({ page, api }) => {
  const own = { url: 'https://mine.example/gone', domain: 'mine.example', title: '', rank: 0, added: true, ticked: true, note: 'Could not be read (HTTP 404)' }
  api.choosing = [found(1, { ticked: true }), found(2, { ticked: true }), found(3, { ticked: false }), found(0, own)]
  api.choosingWith = { error: 'Only 2 of the chosen pages could be read. A brief needs at least 3.' }
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(page.getByText('Only 2 of the chosen pages could be read. A brief needs at least 3.', { exact: true })).toBeVisible()
  const gone = page.getByRole('checkbox', { name: /mine\.example.*Could not be read \(HTTP 404\)/ })
  await expect(gone).toBeChecked()
  await gone.uncheck()
  await page.getByRole('checkbox', { name: /Page 3/ }).check()
  await page.getByRole('button', { name: 'Build brief' }).click()
  await expect.poll(() => api.choices.map((c) => c.body.urls)).toEqual([[1, 2, 3].map((n) => found(n).url)])
})
