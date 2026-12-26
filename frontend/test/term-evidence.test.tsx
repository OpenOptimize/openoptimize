// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'
import { score, type Brief, type Term } from '@openoptimize/scorer'
import { TermEvidence } from '../src/components/Evidence'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const old: Term = {
  id: 'yeast', term: 'yeast', variants: ['yeast'], tier: 'important', weight: 1.3, min: 1, max: 3,
  uses: [2, 0], usedBy: 1, inHeadings: 1, signals: { prevalence: 0.5, headings: 0.5, specificity: 0.9, relevance: 0 },
}
const page = { url: 'https://a.example/', domain: 'a.example', title: 'A', words: 100, subheadings: 1, excluded: null, score: 50 }

let root: ReturnType<typeof createRoot> | null = null
afterEach(() => { act(() => root?.unmount()); document.body.innerHTML = '' })

async function show(term: Term) {
  const brief: Brief = {
    schema: 1, builder: '0.0.0', keyword: 'starter', keywordTokens: ['starter'],
    locale: { country: 'AU', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-18T00:00:00Z',
    weights: { coverage: 0.65, usage: 0.1, structure: 0.25 }, terms: [term], checks: [],
    words: { min: 100, max: 200, median: 150 }, competitors: [{ ...page, rank: 1 }, { ...page, rank: 2, url: 'https://b.example/' }], questions: [],
  }
  const result = score(brief, [{ type: 'p', text: 'Wild yeast.' }])
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<TermEvidence brief={brief} term={{ ...term, ...result.terms[0]! }} />))
  return host
}

it('shows TF, IDF and headings for a brief weighed by TF-IDF, and explains each on a press', async () => {
  const host = await show({ ...old, tfidf: { tf: 0.0042, idf: 11.27, share: 0.1 } })
  expect(host.textContent).toContain('4.2 per 1,000 words')
  expect(host.textContent).toContain('11.3')
  expect(host.textContent).toContain('1 of 2 pages')
  expect(host.textContent).not.toContain('Close to the keyword')
  await act(async () => { host.querySelector<HTMLButtonElement>('button[aria-label="About IDF"]')!.click() })
  expect(document.body.textContent).toContain('how rare this term is in everyday English')
})

it('keeps the four signals for a brief built before TF-IDF', async () => {
  const host = await show(old)
  expect(host.textContent).toContain('Why it carries weight 1.3')
  expect(host.textContent).toContain('Close to the keyword')
  expect(host.textContent).not.toContain('IDF')
})
