// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'
import { AI_WEIGHTS, aiScore, readiness, score, type Block, type Brief, type Term } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import type { AiControl } from '../src/components/AiScore'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

// Term IDs are slugs, so a term can share its ID with one of the panel's own views.
const term = (id: string): Term => ({
  id, term: id, variants: [id], tier: 'essential', weight: 1, min: 1, max: 3,
  uses: [1], usedBy: 1, inHeadings: 0, signals: { prevalence: 1, headings: 0, specificity: 1, relevance: 1 },
})
const brief: Brief = {
  schema: 1, builder: 'test', keyword: 'answer readiness', keywordTokens: ['answer', 'readiness'],
  locale: { country: 'AU', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-18T00:00:00Z',
  weights: { coverage: 0.65, usage: 0.1, structure: 0.25 },
  terms: ['ai', 'pages', 'outline', 'score'].map(term), checks: [],
  words: { min: 100, max: 200, median: 150 },
  competitors: [{ rank: 1, url: 'https://a.example/', domain: 'a.example', title: 'A', words: 100, subheadings: 1, excluded: null, score: 50 }],
  questions: [],
}
const blocks: Block[] = [{ type: 'p', text: 'Readiness is how ready a page is to be quoted in an answer.' }]

const control: AiControl = {
  score: aiScore({ keyword: brief.keyword, language: 'en', facts: [], answers: 0, ticks: null }, blocks),
  check: null, pages: null, weights: AI_WEIGHTS, stale: false, progress: null, error: '', choiceError: '', choices: {}, canRebuild: true,
}

let root: ReturnType<typeof createRoot> | null = null
afterEach(() => { act(() => root?.unmount()); document.body.innerHTML = '' })

async function mount() {
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<BriefPanel brief={brief} result={score(brief, blocks)} readiness={readiness(brief, blocks)} ai={control} target={80} />))
  return host
}
const title = (host: HTMLElement) => host.querySelector('.h-12 .font-semibold')?.textContent
const click = async (el: Element | null | undefined) => { await act(async () => (el as HTMLElement).click()) }

it('opens the AI search score from its row even when a term is called "ai"', async () => {
  const host = await mount()
  await click(host.querySelector('[aria-label^="AI search score"]'))
  expect(title(host)).toBe('AI search score')
  expect(host.querySelector('.ev-title')?.textContent).toBe('AI search score')
})

it('opens the term, not the view, when a term shares a view\'s name', async () => {
  const host = await mount()
  for (const id of ['ai', 'pages', 'outline', 'score']) {
    await click([...host.querySelectorAll('.tag')].find((t) => t.textContent?.startsWith(id)))
    expect(title(host), id).toBe('Why this term')
    expect(host.querySelector('.ev-title')?.textContent).toBe(id)
    await click(host.querySelector('[aria-label="Back"]'))
  }
})
