import type { Locator, Page } from '@playwright/test'
import { linkTargets, type Brief, type SitePage } from '../../packages/scorer/src/index.ts'
import { BRIEF_ID, longBrief, VIEW_TOKEN } from './mock-api.ts'
import type { MockApi } from './mock-api.ts'
import { expect, expectControlsUnclipped, expectNoPageOverflow, test } from './fixtures.ts'

// Issue #73: the Links view, where the site's pages are offered to a draft. Every page here is made up.

const HOME = 'https://gutters.example.com.au'
const WORDS = ['gutter guards', 'downpipe', 'roof ladder', 'leaf blower']
const terms = longBrief(4).terms.map((t, i) => ({ ...t, term: WORDS[i]!, variants: [WORDS[i]!] }))
const shape = (b: Brief): Brief => ({ ...b, terms })
const page_ = (path: string, title: string, more: Partial<SitePage> = {}): SitePage => ({
  address: HOME + path, title, profile: { anchors: [{ text: title, sources: ['title', 'h1'] }], terms: [] }, ...more,
})
export const GUARDS = 'Gutter guards'
const BLOWERS = 'Seven things to know before you buy a leaf blower today'
const LADDERS = 'Roof ladder hire'
const pages: SitePage[] = [
  page_('/guards', GUARDS, { profile: { anchors: [{ text: GUARDS, sources: ['title', 'h1'] }, { text: 'gutter guards cost', sources: ['search'], impressions: 1200, clicks: 40 }], terms: [] } }),
  page_('/blowers', BLOWERS),
  page_('/ladders', LADDERS),
]
const paragraph = (text: string, href?: string) => ({ type: 'paragraph', content: [{ type: 'text', text, ...(href ? { marks: [{ type: 'link', attrs: { href } }] } : {}) }] })

/** A brief whose site has these pages, and a draft that names the first twice, the second loosely and the third not at all. */
export function set(api: MockApi, more: SitePage[] = []) {
  api.shapeBrief = shape
  const targets = linkTargets(shape(longBrief(4)), [...pages, ...more]).targets
  api.linkPages = { state: 'ready', site: { id: 's1', name: 'Gutter People', home: HOME }, read: 40, related: targets.length, targets, own: [], skipped: [] }
  api.blocks = [
    paragraph('Fit gutter guards before autumn. They pay for themselves.'),
    ...Array.from({ length: 12 }, (_, i) => paragraph(`Filler paragraph ${i + 1} so that the page is long enough to scroll.`)),
    paragraph('Then use a leaf blower on the roof. Good gutter guards keep it clear.'),
  ]
}

export const panel = (page: Page) => page.locator('.brief-panel')
export const row = (page: Page, title: string) => panel(page).getByRole('listitem').filter({ hasText: title })
const draft = (page: Page) => page.locator('.prose-draft').first()
const inDraft = (page: Page, path: string): Locator => draft(page).locator(`a[href="${HOME}${path}"]`)
export const spot = (page: Page) => draft(page).locator('.found-current')

export async function open(page: Page, width: number, path = `/briefs/${BRIEF_ID}`) {
  await page.setViewportSize({ width, height: 844 })
  await page.goto(path)
  await expect(draft(page)).toBeVisible()
  if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await panel(page).getByRole('button', { name: /^Links: / }).press('Enter')
}

for (const width of [390, 1440]) {
  test(`at ${width} px pages are suggested, linked, undone and skipped`, async ({ page, api }) => {
    set(api)
    await open(page, width)
    await expect(panel(page).getByRole('button', { name: 'Back' })).toBeVisible()
    await expect(panel(page)).toContainText('Gutter People40 pages read')
    for (const [group, title] of [['Good matches', GUARDS], ['Check the fit', BLOWERS], ['No words yet', LADDERS]] as const) {
      await expect(panel(page).getByRole('region', { name: group }).getByRole('listitem')).toHaveCount(1)
      await expect(panel(page).getByRole('region', { name: group })).toContainText(title)
    }
    await expect(row(page, LADDERS)).toContainText('Try writing “Roof ladder hire”')
    await expect(row(page, LADDERS).getByRole('button', { name: /^Add link/ })).toHaveCount(0)
    await expect(row(page, GUARDS)).toContainText('Fit gutter guards before autumn.')
    await expectControlsUnclipped(panel(page))
    await expectNoPageOverflow(page)

    // Through its places, from the keyboard.
    await expect(row(page, GUARDS)).toContainText('1 of 2')
    await row(page, GUARDS).getByRole('button', { name: `Next place: ${GUARDS}` }).press('Enter')
    await expect(row(page, GUARDS)).toContainText('Good gutter guards keep it clear.')
    await expect(row(page, GUARDS)).toContainText('2 of 2')
    await expect(spot(page)).toHaveText('gutter guards')

    // Added where it was shown, and the row stays put.
    await row(page, GUARDS).getByRole('button', { name: `Add link: ${GUARDS}` }).press('Enter')
    await expect(inDraft(page, '/guards')).toHaveCount(1)
    await expect(draft(page).locator('p').last().locator('a')).toHaveText('gutter guards')
    await expect(row(page, GUARDS)).toContainText('Linked')
    await expect(row(page, GUARDS).getByRole('button', { name: `Undo link: ${GUARDS}` })).toBeFocused()
    await expect(panel(page).getByRole('button', { name: 'Suggested 2' })).toBeVisible()
    await expect(panel(page).getByRole('button', { name: 'In draft 1' })).toBeVisible()

    // Taken out by the button, and by the keyboard.
    await page.keyboard.press('Enter')
    await expect(inDraft(page, '/guards')).toHaveCount(0)
    await expect(row(page, GUARDS).getByRole('button', { name: `Add link: ${GUARDS}` })).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(inDraft(page, '/guards')).toHaveCount(1)
    await page.keyboard.press('ControlOrMeta+z')
    await expect(inDraft(page, '/guards')).toHaveCount(0)
    await page.keyboard.press('ControlOrMeta+Shift+z')
    await expect(inDraft(page, '/guards')).toHaveCount(1)

    await row(page, BLOWERS).getByRole('button', { name: `Skip: ${BLOWERS}` }).press('Enter')
    await expect(row(page, BLOWERS)).toHaveCount(0)
    expect(api.linkPages.skipped).toEqual([`${HOME}/blowers`])
    await expect(panel(page).locator(':focus')).toHaveCount(1)
    await panel(page).getByRole('button', { name: 'Skipped 1' }).press('Enter')
    await panel(page).getByRole('button', { name: `Bring back: ${BLOWERS}` }).press('Enter')
    await expect(panel(page)).toContainText('Nothing skipped.')
    await expect.poll(() => api.linkPages.skipped).toEqual([])
  })
}

test('on a phone, a sentence shows its words in the draft, and the panel comes back to the same row', async ({ page, api }) => {
  set(api)
  await open(page, 390)
  await row(page, GUARDS).getByRole('button', { name: `Next place: ${GUARDS}` }).click()
  await row(page, GUARDS).getByTitle('Show in the draft').click()
  await expect(panel(page)).toHaveCount(0)
  await expect(spot(page)).toBeInViewport()
  await expect(spot(page)).toHaveText('gutter guards')
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await expect(panel(page).getByRole('button', { name: 'Back' })).toBeVisible()
  await expect(row(page, GUARDS)).toBeInViewport()
  await expect(row(page, GUARDS).getByTitle('Show in the draft')).toBeFocused()
  // Only that once: the next time it opens on the scores.
  await panel(page).getByRole('button', { name: 'Back' }).click()
  await page.getByRole('button', { name: 'Hide brief' }).click()
  await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await expect(panel(page).getByRole('button', { name: /^Links: / })).toBeVisible()
})

test('a link never moves the score, and is saved with the draft', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  await expect(panel(page)).toContainText('not scored')
  await panel(page).getByRole('button', { name: 'Back' }).click()
  const scores = await panel(page).textContent()
  await panel(page).getByRole('button', { name: /^Links: / }).click()
  await row(page, GUARDS).getByRole('button', { name: /^Add link/ }).click()
  await expect.poll(() => JSON.stringify(api.savedDraft?.doc ?? '')).toContain(`${HOME}/guards`)
  await panel(page).getByRole('button', { name: 'Back' }).click()
  await expect.poll(() => panel(page).textContent()).toBe(scores)
})

test('the view follows the draft as it is written, and links already there are listed', async ({ page, api }) => {
  set(api)
  api.blocks.push(paragraph('Our services', '/services'), paragraph('A council page', 'https://council.example.org/'), paragraph('blowers explained', `${HOME}/blowers/`))
  await open(page, 1440)
  await panel(page).getByRole('button', { name: 'In draft 2' }).click()
  await expect(panel(page).getByRole('listitem')).toHaveCount(2)
  await expect(row(page, '/services')).toContainText('Our services')
  await row(page, BLOWERS).getByRole('button', { name: `Remove link: ${BLOWERS}` }).click()
  await expect(draft(page).locator('a', { hasText: 'blowers explained' })).toHaveCount(0)
  await panel(page).getByRole('button', { name: /^Suggested/ }).click()
  await draft(page).getByText('Our services').click()
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  await page.keyboard.type('We do roof ladder hire too. ')
  await expect(panel(page).getByRole('region', { name: 'Good matches' })).toContainText('We do roof ladder hire too.')
})

test('what was found is explained, with figures only where the server sent them', async ({ page, api }) => {
  set(api)
  api.blocks = [paragraph('See what gutter guards cost here.')]
  await open(page, 1440)
  await row(page, GUARDS).getByRole('button', { name: GUARDS, exact: true }).press('Enter')
  await expect(row(page, GUARDS)).toContainText('Address/guards')
  await expect(row(page, GUARDS)).toContainText('Shared termsgutter guards')
  await expect(row(page, GUARDS)).toContainText('A search the page is found for, shown 1,200 times')
})

test('a large site shows a few at a time, and says how many there are', async ({ page, api }) => {
  set(api, Array.from({ length: 700 }, (_, i) => page_(`/area-${i}`, `Gutter guards in area ${i}`)))
  api.linkPages.read = 12_000
  api.linkPages.targets = api.linkPages.targets.slice(0, 500)
  await open(page, 1440)
  const none = panel(page).getByRole('region', { name: 'No words yet' })
  await expect(none.getByRole('listitem')).toHaveCount(10)
  await none.getByRole('button', { name: 'Show more: No words yet' }).click()
  await expect(none.getByRole('listitem')).toHaveCount(30)
  await expect(panel(page)).toContainText('These are the 500 most related of 703 pages.')
  await expect(panel(page)).toContainText('12,000 pages read')
})

test('someone who can only view sees the lists and no way to change them', async ({ page, api }) => {
  set(api)
  api.linkPages.site = { id: null, name: 'Gutter People', home: HOME }
  api.linkPages.skipped = [`${HOME}/ladders`]
  await open(page, 1440, `/s/${VIEW_TOKEN}`)
  await expect(row(page, GUARDS)).toContainText('Fit gutter guards before autumn.')
  await expect(panel(page).getByRole('button', { name: /^(Add link|Skip|Undo|Remove)/ }).filter({ hasNotText: 'Skipped' })).toHaveCount(0)
  await row(page, GUARDS).getByRole('button', { name: `Next place: ${GUARDS}` }).click()
  await expect(row(page, GUARDS)).toContainText('2 of 2')
  await panel(page).getByRole('button', { name: 'Skipped 1' }).click()
  await expect(panel(page).getByRole('button', { name: /^Bring back/ })).toHaveCount(0)
  expect(api.writes).toEqual([])
})

test('a guest writer adds and skips, and is told who reads the pages', async ({ page, api }) => {
  set(api)
  api.role = 'guest'
  await open(page, 1440)
  await row(page, GUARDS).getByRole('button', { name: /^Skip/ }).click()
  await expect.poll(() => api.linkPages.skipped).toEqual([`${HOME}/guards`])
  api.linkPages = { ...api.linkPages, state: 'unread', site: { id: null, name: 'Gutter People', home: HOME }, read: 0, related: 0, targets: [], skipped: [] }
  await open(page, 1440)
  await expect(panel(page)).toContainText('Ask an owner or admin to read them.')
  await expect(panel(page).getByRole('link', { name: /Pages screen/ })).toHaveCount(0)
  api.role = 'owner'
  api.linkPages.site = { id: 's1', name: 'Gutter People', home: HOME }
  await open(page, 1440)
  await expect(panel(page).getByRole('link', { name: /Pages screen/ })).toHaveAttribute('href', '/sites/s1/pages')
})

test('no site means no button, and a failure can be tried again', async ({ page, api }) => {
  await page.goto(`/briefs/${BRIEF_ID}`)
  await expect(panel(page).getByRole('button', { name: /^Compare: / })).toBeVisible()
  await expect(panel(page).getByRole('button', { name: /^Links: / })).toHaveCount(0)
  set(api)
  api.linkPagesFail = 'The pages to link to could not be worked out. Try again.'
  await open(page, 1440)
  await expect(panel(page).getByRole('alert')).toHaveText(api.linkPagesFail)
  api.linkPagesFail = ''
  await panel(page).getByRole('button', { name: 'Try again' }).click()
  await expect(row(page, GUARDS)).toBeVisible()

  // A skip the server refuses is put back.
  api.skipRefused = 'That page is not one this draft could link to now.'
  await row(page, GUARDS).getByRole('button', { name: /^Skip/ }).click()
  await expect(panel(page).getByRole('alert')).toHaveText(api.skipRefused)
  await expect(row(page, GUARDS)).toBeVisible()
})

test('no related page says so', async ({ page, api }) => {
  set(api)
  api.linkPages = { ...api.linkPages, related: 0, targets: [] }
  await open(page, 1440)
  await expect(panel(page)).toContainText('No page read on this site shares this brief’s terms.')
})

test('undo takes out the link put in from the row, not another to the same page', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  await row(page, GUARDS).getByRole('button', { name: `Next place: ${GUARDS}` }).click()
  await row(page, GUARDS).getByRole('button', { name: /^Add link/ }).click()
  // The writer links the page themselves, higher up.
  await draft(page).locator('p', { hasText: 'Filler paragraph 5 ' }).dblclick({ position: { x: 12, y: 12 } })
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await page.getByLabel('Page or address').fill(`${HOME}/guards`)
  await page.getByRole('button', { name: 'Add link', exact: true }).click()
  await expect(inDraft(page, '/guards')).toHaveText(['Filler', 'gutter guards'])
  await expect(row(page, GUARDS)).toContainText('Good gutter guards keep it clear.')
  await row(page, GUARDS).getByRole('button', { name: /^Undo link/ }).click()
  await expect(inDraft(page, '/guards')).toHaveText(['Filler'])
  // What is left was not put in from here.
  await expect(row(page, GUARDS)).toContainText('Linked')
  await expect(row(page, GUARDS).getByRole('button', { name: /^Undo link/ })).toHaveCount(0)
})

test('undo takes out a link whose address was spelt another way since', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  await row(page, GUARDS).getByRole('button', { name: /^Add link/ }).click()
  await inDraft(page, '/guards').click()
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await page.getByLabel('Page or address').fill(`${HOME}/guards/`)
  await page.getByRole('button', { name: 'Update link' }).click()
  await expect(inDraft(page, '/guards/')).toHaveCount(1)
  await page.keyboard.press('ArrowRight')
  await row(page, GUARDS).getByRole('button', { name: /^Undo link/ }).click()
  await expect(draft(page).locator('a')).toHaveCount(0)
})

test('a place chosen stays chosen when the same words are written above it', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  await row(page, GUARDS).getByRole('button', { name: `Next place: ${GUARDS}` }).click()
  await draft(page).locator('p', { hasText: 'Filler paragraph 5 ' }).click()
  await page.keyboard.press('End')
  await page.keyboard.type(' New gutter guards here.')
  await expect(row(page, GUARDS)).toContainText('3 of 3')
  await expect(row(page, GUARDS)).toContainText('Good gutter guards keep it clear.')
  // Or when paragraphs are added above it.
  await page.keyboard.press('Enter')
  await page.keyboard.type('Some other line with gutter guards in it. ')
  await expect(row(page, GUARDS)).toContainText('4 of 4')
  await expect(row(page, GUARDS)).toContainText('Good gutter guards keep it clear.')
})

test('undo takes out a link split over two paragraphs, and one made after it is the writer’s own', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  await row(page, GUARDS).getByRole('button', { name: `Next place: ${GUARDS}` }).click()
  await row(page, GUARDS).getByRole('button', { name: /^Add link/ }).click()
  await inDraft(page, '/guards').click({ position: { x: 2, y: 8 } })
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('Enter')
  await expect(inDraft(page, '/guards')).toHaveCount(2)
  // A link of the writer's own to another page, among them.
  await inDraft(page, '/guards').last().dblclick({ position: { x: 45, y: 8 } })
  await page.getByRole('button', { name: 'Link', exact: true }).click()
  await page.getByLabel('Page or address').fill('https://council.example.org/')
  await page.getByRole('button', { name: /^(Add|Save|Change|Update) link$/ }).click()
  await expect(draft(page).locator('a[href="https://council.example.org/"]')).toHaveCount(1)
  await page.keyboard.press('ArrowRight')
  await row(page, GUARDS).getByRole('button', { name: /^Undo link/ }).click()
  await expect(inDraft(page, '/guards')).toHaveCount(0)
  await expect(draft(page).locator('a[href="https://council.example.org/"]')).toHaveCount(1)
})

test('a skip is kept when an older list of pages arrives after it', async ({ page, api }) => {
  set(api)
  await open(page, 1440)
  await expect(row(page, GUARDS)).toBeVisible()
  api.skipDelay = 300
  api.linkPagesDelay = 900
  await row(page, GUARDS).getByRole('button', { name: /^Skip/ }).click()
  await panel(page).getByRole('button', { name: 'Back' }).click()
  const late = page.waitForResponse((r) => r.url().includes('/link-targets'))
  await panel(page).getByRole('button', { name: /^Links: / }).click()
  await late
  await expect(panel(page).getByRole('button', { name: 'Skipped 1' })).toBeVisible()
  await expect(row(page, GUARDS)).toHaveCount(0)
})

test('a sentence is scrolled to while Find is open, and the draft’s own page is a whole address', async ({ page, api }) => {
  set(api)
  api.linkPages.own = ['gutters.example.com.au/mine', `${HOME}/mine`]
  await open(page, 1440)
  await expect(panel(page).getByRole('link', { name: '/mine' })).toHaveAttribute('href', `${HOME}/mine`)
  await page.getByRole('button', { name: 'Find and replace' }).click()
  await page.getByRole('search').getByRole('textbox').first().fill('autumn')
  await row(page, GUARDS).getByRole('button', { name: `Next place: ${GUARDS}` }).click()
  await row(page, GUARDS).getByTitle('Show in the draft').click()
  await expect(draft(page).locator('.link-spot')).toBeInViewport()
  // Still marked once the pointer has left the row.
  await page.mouse.move(5, 5)
  await expect(draft(page).locator('.link-spot')).toHaveText('gutter guards')
})
