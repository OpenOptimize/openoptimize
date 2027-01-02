// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'
import { score, type Block, type Brief, type Term } from '@openoptimize/scorer'
import { BriefPanel, type TermsControl } from '../src/components/BriefPanel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const term = (id: string, text: string): Term => ({
  id, term: text, variants: [text], tier: 'essential', weight: 1, min: 1, max: 3,
  uses: [1], usedBy: 1, inHeadings: 0, signals: { prevalence: 1, headings: 0, specificity: 1, relevance: 1 },
})
const brief: Brief = {
  schema: 1, builder: '0.9.0', keyword: 'clean gutters', keywordTokens: ['clean', 'gutters'], also: ['gutter guards'],
  locale: { country: 'AU', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-18T00:00:00Z',
  weights: { coverage: 0.65, usage: 0.1, structure: 0.25 },
  terms: [term('clean-gutters', 'clean gutters'), term('gutter-guards', 'gutter guards'), term('ladder', 'ladder')], checks: [],
  words: { min: 100, max: 200, median: 150 },
  competitors: [{ rank: 1, url: 'https://a.example/', domain: 'a.example', title: 'A', words: 100, subheadings: 1, excluded: null, score: 50 }],
  questions: [],
}
const blocks: Block[] = [{ type: 'p', text: 'Clean gutters with a ladder.' }]

let root: ReturnType<typeof createRoot> | null = null
afterEach(() => { act(() => root?.unmount()); document.body.innerHTML = '' })

async function mount(edit?: TermsControl, onDrawerEscape?: () => void) {
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  // Stands in for the phone drawer, which closes on an Escape nothing inside the panel has handled.
  // (Workbench's drawer also goes back a step for a key pressed outside the panel; that is a browser test.)
  const drawer = (b: Brief) => (
    <aside onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) onDrawerEscape?.() }}>
      <BriefPanel brief={b} result={score(b, blocks)} target={80} edit={edit} />
    </aside>
  )
  await act(async () => root!.render(drawer(brief)))
  return { host, show: (b: Brief) => root!.render(drawer(b)) }
}
// A keyboard press on a button focuses it, then clicks it.
const press = async (el: Element | null | undefined) => { await act(async () => { (el as HTMLElement).focus(); (el as HTMLElement).click() }) }
const back = (host: HTMLElement) => host.querySelector('button[aria-label="Back"]')

it('moves focus to Back when a keyword opens, and back to that keyword when it closes', async () => {
  const { host } = await mount()
  const row = () => host.querySelector('[data-opens="keyword:1"]')
  await press(row())
  expect(host.textContent).toContain('Target keyword')
  expect(document.activeElement).toBe(back(host))
  await press(back(host))
  expect(document.activeElement).toBe(row())
})

it('returns focus to the term after Escape', async () => {
  const { host } = await mount()
  const chip = () => host.querySelector('[data-opens="term:ladder"]')
  await press(chip())
  expect(document.activeElement).toBe(back(host))
  await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })) })
  expect(document.activeElement).toBe(chip())
})

it('leaves focus alone when the view closes while you type elsewhere', async () => {
  const { host } = await mount()
  const outside = document.createElement('input')
  document.body.append(outside)
  await press(host.querySelector('[data-opens="term:ladder"]'))
  outside.focus()
  await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })) })
  expect(document.activeElement).toBe(outside)
})

it('takes Escape on Back as one step back, not as closing the drawer', async () => {
  let closed = 0
  const { host } = await mount(undefined, () => { closed += 1 })
  await press(host.querySelector('[data-opens="keyword:1"]'))
  await act(async () => { back(host)!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })) })
  expect(back(host)).toBeNull()
  expect(closed).toBe(0)
  // With no view open, Escape is the drawer's again.
  await act(async () => { (document.activeElement as HTMLElement).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(closed).toBe(1)
})

it('puts focus back on the keyword when its term is left out, as its row stays', async () => {
  const left: Brief = { ...brief, terms: brief.terms.filter((t) => t.id !== 'gutter-guards'), off: [{ ...brief.terms[1]!, at: 1 }] }
  let ctl: Awaited<ReturnType<typeof mount>> | null = null
  ctl = await mount({ added: [], set: async () => { ctl!.show(left) } })
  const host = ctl.host
  await press(host.querySelector('[data-opens="keyword:1"]'))
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Exclude term'))
  expect(host.querySelector('[data-opens="keyword:1"]')?.textContent).toContain('No count')
  expect(document.activeElement).toBe(host.querySelector('[data-opens="keyword:1"]'))
})

it('puts focus on the To do only switch when the term that opened the view is left out', async () => {
  const left: Brief = { ...brief, terms: brief.terms.filter((t) => t.id !== 'ladder'), off: [{ ...brief.terms[2]!, at: 2 }] }
  let ctl: Awaited<ReturnType<typeof mount>> | null = null
  ctl = await mount({ added: [], set: async () => { ctl!.show(left) } })
  const host = ctl.host
  await press(host.querySelector('[data-opens="term:ladder"]'))
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Exclude term'))
  expect(host.querySelector('[data-opens="term:ladder"]')).toBeNull()
  expect(document.activeElement).toBe(host.querySelector('.brief-filter [role="switch"]'))
})

it('finds the opener from the click when the browser does not focus a clicked button', async () => {
  const { host } = await mount()
  // Safari leaves focus where it was when a button is clicked with the mouse.
  await act(async () => { host.querySelector<HTMLElement>('[data-opens="keyword:1"]')!.click() })
  expect(document.activeElement).toBe(back(host))
  await press(back(host))
  expect(document.activeElement).toBe(host.querySelector('[data-opens="keyword:1"]'))
})

it('shows a failed edit under the terms when the view was closed while it ran', async () => {
  let fail: (e: Error) => void = () => {}
  const { host } = await mount({ added: [], set: () => new Promise<void>((_, reject) => { fail = reject }) })
  await press(host.querySelector('[data-opens="keyword:1"]'))
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Exclude term'))
  await act(async () => { back(host)!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })) })
  expect(back(host)).toBeNull()
  await act(async () => { fail(new Error('down')) })
  expect(host.querySelector('[role="alert"]')?.textContent).toBe('Couldn’t save that change. Try again.')
})

it('keeps the keyword counting with its other twin when the first of two twin terms is left out', async () => {
  const twins: Brief = { ...brief, builder: '0.7.0', also: ['gutter guard'], terms: [...brief.terms, term('gutter-guard', 'gutter guard')] }
  const left: Brief = { ...twins, terms: twins.terms.filter((t) => t.id !== 'gutter-guards'), off: [{ ...twins.terms[1]!, at: 1 }] }
  let ctl: Awaited<ReturnType<typeof mount>> | null = null
  ctl = await mount({ added: [], set: async () => { ctl!.show(left) } })
  await act(async () => ctl!.show(twins))
  const host = ctl.host
  await press(host.querySelector('[data-opens="keyword:1"]'))
  expect(host.textContent).toContain('Also counted as')
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Exclude term'))
  expect(host.querySelector('[data-opens="keyword:1"]')?.textContent).not.toContain('No count')
  expect(document.activeElement).toBe(host.querySelector('[data-opens="keyword:1"]'))
})

it('closes an open explanation before the term, wherever the focus is', async () => {
  const { host, show } = await mount()
  await act(async () => show({ ...brief, terms: brief.terms.map((t) => ({ ...t, tfidf: { tf: 0.004, idf: 11, share: 0.3 } })) }))
  await press(host.querySelector('[data-opens="term:ladder"]'))
  const escape = () => act(async () => { back(host)!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })); await new Promise((r) => setTimeout(r, 50)) })
  await press(host.querySelector('button[aria-label="About TF"]'))
  expect(document.querySelector('[data-explains]')).not.toBeNull()
  await escape()
  expect(document.querySelector('[data-explains]')).toBeNull()
  expect(back(host)).not.toBeNull()
  await escape()
  expect(back(host)).toBeNull()
})

const google = (): Brief => ({ ...brief, google: { entities: [{ name: 'ladder', type: 'OTHER', salience: 0.03, pages: [{ page: 0, salience: 0.03 }], term: 'ladder' }, { name: 'roof', type: 'OTHER', salience: 0.02, pages: [{ page: 0, salience: 0.02 }], out: 'common' }] } } as Brief)

it('goes back a step at a time from a word in the entity list', async () => {
  const { host, show } = await mount()
  await act(async () => show(google()))
  await press(host.querySelector('button[aria-label^="NLP"]'))
  await press(host.querySelector('[data-opens="entities"]'))
  expect(host.textContent).toContain('2 entities')
  await press(host.querySelector('[data-opens="entity:1"]'))
  expect(host.textContent).toContain('Not in terms')
  expect(document.activeElement).toBe(back(host))
  await press(back(host))
  expect(host.textContent).toContain('2 entities')
  // Back lands on the row it came from, not at the top of the list.
  expect(document.activeElement).toBe(host.querySelector('[data-opens="entity:1"]'))
  await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })) })
  expect(back(host)).toBeNull()
  expect(document.activeElement).toBe(host.querySelector('[data-opens="entities"]'))
})

it('opens the term from the entity list when the word is one', async () => {
  const { host, show } = await mount()
  await act(async () => show(google()))
  await press(host.querySelector('button[aria-label^="NLP"]'))
  await press(host.querySelector('[data-opens="entities"]'))
  await press(host.querySelector('[data-opens="entity:0"]'))
  expect(host.querySelector('.badge')?.textContent).toBe('NLP')
  expect(host.textContent).toContain('Google NLP')
  expect(host.textContent).not.toContain('Not in terms')
})

it('says a term the person left out was left out by them, with nothing to add', async () => {
  const { host, show } = await mount({ added: [], set: async () => {} })
  const b = google()
  await act(async () => show({ ...b, terms: b.terms.filter((t) => t.id !== 'ladder'), off: b.terms.filter((t) => t.id === 'ladder') }))
  await press(host.querySelector('button[aria-label^="NLP"]'))
  await press(host.querySelector('[data-opens="entities"]'))
  const row = host.querySelector('[data-opens="entity:0"]')!.closest('tr')!
  expect(row.textContent).toContain('Excluded by you')
  expect(row.lastElementChild?.textContent).toBe('No')
  await press(host.querySelector('[data-opens="entity:0"]'))
  expect(host.textContent).toContain('Excluded by you')
  expect([...host.querySelectorAll('button')].some((x) => x.textContent === 'Add term')).toBe(false)
})

it('steps back when a rebuild takes the open word away', async () => {
  const { host, show } = await mount()
  await act(async () => show(google()))
  await press(host.querySelector('button[aria-label^="NLP"]'))
  await press(host.querySelector('[data-opens="entities"]'))
  await press(host.querySelector('[data-opens="entity:1"]'))
  expect(host.textContent).toContain('Not in terms')
  const b = google() as Brief & { google: { entities: unknown[] } }
  await act(async () => show({ ...b, google: { entities: b.google.entities.slice(0, 1) } } as Brief))
  expect(host.textContent).toContain('1 entity')
  expect(host.textContent).not.toContain('How the score adds up')
})

it('adds a left-out word as a term from its own view', async () => {
  const sent: string[][] = []
  const { host, show } = await mount({ added: ['gutter guards'], set: async (_off, added) => { sent.push(added) } })
  await act(async () => show(google()))
  await press(host.querySelector('button[aria-label^="NLP"]'))
  await press(host.querySelector('[data-opens="entities"]'))
  await press(host.querySelector('[data-opens="entity:1"]'))
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Add term'))
  expect(sent).toEqual([['gutter guards', 'roof']])
  expect(back(host)).toBeNull()
})

it('lists only the terms still to do on whichever tab is open', async () => {
  const { host, show } = await mount()
  await act(async () => show(google()))
  const chips = () => [...host.querySelectorAll('.brief-terms .tag')].map((c) => c.getAttribute('data-opens'))
  expect(chips()).toEqual(['term:ladder'])
  await press(host.querySelector('.brief-filter [role="switch"]'))
  // "ladder" is in range in the draft, so nothing is left to do.
  expect(chips()).toEqual([])
  expect(host.textContent).toContain('All in range.')
  await press(host.querySelector('button[aria-label^="Other"]'))
  expect(host.querySelector('.brief-filter [role="switch"]')?.getAttribute('aria-checked')).toBe('true')
  expect(host.textContent).toContain('No terms here.')
})
