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
  await press(host.querySelector('button[aria-label="Target keywords"]'))
  const chip = () => host.querySelector('[data-opens="keyword:gutter guards:gutter-guards"]')
  await press(chip())
  expect(document.activeElement).toBe(back(host))
  await press(back(host))
  expect(host.querySelector('button[aria-label="Target keywords"]')?.getAttribute('aria-pressed')).toBe('true')
  expect(document.activeElement).toBe(chip())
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
  await press(host.querySelector('button[aria-label="Target keywords"]'))
  await press(host.querySelector('[data-opens="keyword:gutter guards:gutter-guards"]'))
  await act(async () => { back(host)!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(back(host)).toBeNull()
  expect(closed).toBe(0)
  expect(host.querySelector('button[aria-label="Target keywords"]')?.getAttribute('aria-pressed')).toBe('true')
  // With no view open, Escape is the drawer's again.
  await act(async () => { (document.activeElement as HTMLElement).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(closed).toBe(1)
})

it('puts focus on the switch when the keyword that opened the view is left out', async () => {
  const left: Brief = { ...brief, terms: brief.terms.filter((t) => t.id !== 'gutter-guards'), off: [{ ...brief.terms[1]!, at: 1 }] }
  let ctl: Awaited<ReturnType<typeof mount>> | null = null
  ctl = await mount({ added: [], set: async () => { ctl!.show(left) } })
  const host = ctl.host
  await press(host.querySelector('button[aria-label="Target keywords"]'))
  await press(host.querySelector('[data-opens="keyword:gutter guards:gutter-guards"]'))
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Leave this term out'))
  expect(host.querySelector('[data-opens="keyword:gutter guards:gutter-guards"]')).toBeNull()
  expect(document.activeElement).toBe(host.querySelector('button[aria-label="Target keywords"]'))
})

it('finds the opener from the click when the browser does not focus a clicked button', async () => {
  const { host } = await mount()
  await press(host.querySelector('button[aria-label="Target keywords"]'))
  ;(document.activeElement as HTMLElement).blur()
  // Safari leaves focus where it was when a button is clicked with the mouse.
  await act(async () => { host.querySelector<HTMLElement>('[data-opens="keyword:gutter guards:gutter-guards"]')!.click() })
  expect(document.activeElement).toBe(back(host))
  await press(back(host))
  expect(document.activeElement).toBe(host.querySelector('[data-opens="keyword:gutter guards:gutter-guards"]'))
})

it('shows a failed edit under Keywords when the view was closed while it ran', async () => {
  let fail: (e: Error) => void = () => {}
  const { host } = await mount({ added: [], set: () => new Promise<void>((_, reject) => { fail = reject }) })
  await press(host.querySelector('button[aria-label="Target keywords"]'))
  await press(host.querySelector('[data-opens="keyword:gutter guards:gutter-guards"]'))
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Leave this term out'))
  await act(async () => { back(host)!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(back(host)).toBeNull()
  await act(async () => { fail(new Error('down')) })
  expect(host.querySelector('[role="alert"]')?.textContent).toBe('Something went wrong. Try again.')
})

it('puts focus on the switch, not on the other twin, when the first of two twin terms is left out', async () => {
  const twins: Brief = { ...brief, builder: '0.7.0', also: ['gutter guard'], terms: [...brief.terms, term('gutter-guard', 'gutter guard')] }
  const left: Brief = { ...twins, terms: twins.terms.filter((t) => t.id !== 'gutter-guards'), off: [{ ...twins.terms[1]!, at: 1 }] }
  let ctl: Awaited<ReturnType<typeof mount>> | null = null
  ctl = await mount({ added: [], set: async () => { ctl!.show(left) } })
  await act(async () => ctl!.show(twins))
  const host = ctl.host
  await press(host.querySelector('button[aria-label="Target keywords"]'))
  await press(host.querySelector('[data-opens="keyword:gutter guard:gutter-guards"]'))
  await press([...host.querySelectorAll('button')].find((b) => b.textContent === 'Leave this term out'))
  expect(host.querySelector('[data-opens="keyword:gutter guard:gutter-guard"]')).not.toBeNull()
  expect(document.activeElement).toBe(host.querySelector('button[aria-label="Target keywords"]'))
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
