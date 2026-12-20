// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'
import { score, type Block, type Brief, type Term } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'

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

async function mount() {
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<BriefPanel brief={brief} result={score(brief, blocks)} target={80} />))
  return host
}
// A keyboard press on a button focuses it, then clicks it.
const press = async (el: Element | null | undefined) => { await act(async () => { (el as HTMLElement).focus(); (el as HTMLElement).click() }) }
const back = (host: HTMLElement) => host.querySelector('button[aria-label="Back"]')

it('moves focus to Back when a keyword opens, and back to that keyword when it closes', async () => {
  const host = await mount()
  await press(host.querySelector('button[aria-label="Target keywords"]'))
  const chip = () => host.querySelector('[data-opens="keyword:gutter guards"]')
  await press(chip())
  expect(document.activeElement).toBe(back(host))
  await press(back(host))
  expect(host.querySelector('button[aria-label="Target keywords"]')?.getAttribute('aria-pressed')).toBe('true')
  expect(document.activeElement).toBe(chip())
})

it('returns focus to the term after Escape', async () => {
  const host = await mount()
  const chip = () => host.querySelector('[data-opens="term:ladder"]')
  await press(chip())
  expect(document.activeElement).toBe(back(host))
  await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })) })
  expect(document.activeElement).toBe(chip())
})

it('leaves focus alone when the view closes while you type elsewhere', async () => {
  const host = await mount()
  const outside = document.createElement('input')
  document.body.append(outside)
  await press(host.querySelector('[data-opens="term:ladder"]'))
  outside.focus()
  await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })) })
  expect(document.activeElement).toBe(outside)
})
