// The site, brief and draft the Links tests share (issue #73). Every page here is made up.
import type { Locator, Page } from '@playwright/test'
import { linkTargets, type Brief, type SitePage } from '../../packages/scorer/src/index.ts'
import { expect } from './fixtures.ts'
import { BRIEF_ID, longBrief, type MockApi } from './mock-api.ts'

export const HOME = 'https://gutters.example.com.au'
const WORDS = ['gutter guards', 'downpipe', 'roof ladder', 'leaf blower']
const terms = longBrief(4).terms.map((t, i) => ({ ...t, term: WORDS[i]!, variants: [WORDS[i]!] }))
const shape = (b: Brief): Brief => ({ ...b, terms })
export const page_ = (path: string, title: string, more: Partial<SitePage> = {}): SitePage => ({
  address: HOME + path, title, profile: { anchors: [{ text: title, sources: ['title', 'h1'] }], terms: [] }, ...more,
})
export const GUARDS = 'Gutter guards'
export const BLOWERS = 'Seven things to know before you buy a leaf blower today'
export const LADDERS = 'Roof ladder hire'
const pages: SitePage[] = [
  page_('/guards', GUARDS, { profile: { anchors: [{ text: GUARDS, sources: ['title', 'h1'] }, { text: 'gutter guards cost', sources: ['search'], impressions: 1200, clicks: 40 }], terms: [] } }),
  page_('/blowers', BLOWERS),
  page_('/ladders', LADDERS),
]
export const paragraph = (text: string, href?: string) => ({ type: 'paragraph', content: [{ type: 'text', text, ...(href ? { marks: [{ type: 'link', attrs: { href } }] } : {}) }] })

/** A brief whose site has these pages, and a draft that names the first twice, the second loosely and the third not at all. */
export function set(api: MockApi, more: SitePage[] = []) {
  api.shapeBrief = shape
  const targets = linkTargets(shape(longBrief(4)), [...pages, ...more]).targets
  api.linkPages = { state: 'ready', site: { id: 's1', name: 'Gutter People', home: HOME }, read: 40, related: targets.length, targets, own: [], page: null, skipped: [] }
  api.linkPagesAll = targets
  api.blocks = [
    paragraph('Fit gutter guards before autumn. They pay for themselves.'),
    ...Array.from({ length: 12 }, (_, i) => paragraph(`Filler paragraph ${i + 1} so that the page is long enough to scroll.`)),
    paragraph('Then use a leaf blower on the roof. Good gutter guards keep it clear.'),
  ]
}

export const panel = (page: Page) => page.locator('.brief-panel')
export const row = (page: Page, title: string) => panel(page).getByRole('listitem').filter({ hasText: title })
export const draft = (page: Page) => page.locator('.prose-draft').first()
export const inDraft = (page: Page, path: string): Locator => draft(page).locator(`a[href="${HOME}${path}"]`)
export const spot = (page: Page) => draft(page).locator('.found-current')

export async function open(page: Page, width: number, path = `/briefs/${BRIEF_ID}`) {
  await page.setViewportSize({ width, height: 844 })
  await page.goto(path)
  await expect(draft(page)).toBeVisible()
  if (width < 1024) await page.getByRole('button', { name: /Open the brief\.$/ }).click()
  await panel(page).getByRole('button', { name: /^Links: / }).press('Enter')
}
