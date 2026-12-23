// @vitest-environment jsdom
import { act, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { score, type Block, type Brief } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { FactsEvidence, useFactTicks, type FactsControl, type TickFact } from '../src/components/Facts'
import { factsOf, tickedSummary } from '../src/lib/facts'
import { ApiError } from '../src/lib/api'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const FACTS = [
  { id: 'fact-1', text: 'Clean gutters twice a year.', samples: ['chat_gpt-1', 'perplexity-1', 'ai_overview'], sources: ['chat_gpt', 'perplexity', 'ai_overview'] },
  { id: 'fact-2', text: 'Use a sturdy ladder on firm ground.', samples: ['claude-2', 'ai_mode'], sources: ['claude', 'ai_mode'] },
]
const base: Brief = {
  schema: 1, builder: '0.9.0', keyword: 'gutter cleaning', keywordTokens: ['gutter', 'cleaning'],
  locale: { country: 'AU', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-18T00:00:00Z',
  weights: { coverage: 0.65, usage: 0.1, structure: 0.25 }, terms: [], checks: [],
  words: { min: 100, max: 200, median: 150 }, competitors: [], questions: [],
}
const withFacts = { ...base, ai: { facts: FACTS, samples: [{ id: 'chat_gpt-1' }], cost: 0 } } as Brief
const noneAgreed = { ...base, ai: { facts: [], samples: [{ id: 'chat_gpt-1' }], cost: 0 } } as Brief
const blocks: Block[] = [{ type: 'p', text: 'Clean the gutters twice a year.' }]
const control = (extra: Partial<FactsControl> = {}): FactsControl => ({ ticked: [], error: '', canRebuild: true, tick: () => {}, ...extra })

describe('the facts checklist', () => {
  it('reads the facts with who said them and how often', () => {
    expect(factsOf(withFacts)).toEqual({
      collected: true,
      answered: true,
      missing: [],
      facts: [
        { id: 'fact-1', text: FACTS[0].text, sources: ['chat_gpt', 'perplexity', 'ai_overview'], answers: 3 },
        { id: 'fact-2', text: FACTS[1].text, sources: ['claude', 'ai_mode'], answers: 2 },
      ],
    })
    const html = renderToStaticMarkup(<FactsEvidence brief={withFacts} control={control({ ticked: [FACTS[1].text] })} />)
    expect(html).toContain('ChatGPT, Perplexity, AI Overview · 3 answers')
    expect(html).toContain('Claude, AI Mode · 2 answers')
    expect(html).toContain('1 of 2 ticked')
  })

  it('counts ticks as a checklist, never as a score', () => {
    expect(tickedSummary(factsOf(withFacts).facts, [FACTS[0].text, 'A fact a rebuild dropped.'])).toBe('1 of 2 ticked')
    const html = renderToStaticMarkup(<FactsEvidence brief={withFacts} control={control()} />)
    // The one mention of a score says the list is not one.
    expect(html.toLowerCase().match(/score/g)).toHaveLength(1)
    expect(html).toContain('it never changes the score')
  })

  it('says why there are no facts and how to get them', () => {
    const older = renderToStaticMarkup(<FactsEvidence brief={base} control={control()} />)
    expect(older).toContain('built before AI answers were collected')
    expect(older).toContain('Rebuild the brief to get them')
    const shared = renderToStaticMarkup(<FactsEvidence brief={base} control={control({ canRebuild: false, tick: undefined })} />)
    expect(shared).toContain('Ask the person who shared this brief to rebuild it')
    expect(renderToStaticMarkup(<FactsEvidence brief={noneAgreed} control={control()} />)).toContain('No two AI answers said the same thing')
  })

  it('names an engine that gave no answer, and not one that gave some', () => {
    const failed = ['chat_gpt-1', 'chat_gpt-2', 'chat_gpt-3', 'claude-1'].map((id) => ({ id, error: 'DataForSEO refused the request (status 40501)' }))
    const ai = { facts: FACTS, samples: [{ id: 'claude-2' }, { id: 'perplexity-1' }], failed, cost: 0 }
    const note = 'ChatGPT gave no usable answer when this brief was built, so no facts come from it.'
    expect(renderToStaticMarkup(<FactsEvidence brief={{ ...base, ai } as Brief} control={control()} />)).toContain(note)
    expect(renderToStaticMarkup(<FactsEvidence brief={{ ...base, ai: { ...ai, facts: [] } } as Brief} control={control()} />)).toContain(note)
    expect(renderToStaticMarkup(<FactsEvidence brief={withFacts} control={control()} />)).not.toContain('no usable answer')
    const two = [...failed, { id: 'ai_mode', error: 'x' }]
    expect(renderToStaticMarkup(<FactsEvidence brief={{ ...base, ai: { ...ai, failed: two } } as Brief} control={control()} />)).toContain('ChatGPT and AI Mode gave no usable answer')
    // With no answers at all, it does not say that answers disagreed.
    for (const none of [failed, []]) {
      const html = renderToStaticMarkup(<FactsEvidence brief={{ ...base, ai: { facts: [], samples: [], failed: none, cost: 0 } } as Brief} control={control()} />)
      expect(html).toContain('No AI answers came back')
      expect(html).not.toContain('No two AI answers')
    }
  })

  it('shows the ticks but no way to change them where it can only see', () => {
    const html = renderToStaticMarkup(<FactsEvidence brief={withFacts} control={control({ ticked: [FACTS[0].text], tick: undefined })} />)
    expect(html.match(/disabled=""/g)).toHaveLength(2)
    expect(html.match(/checked=""/g)).toHaveLength(1)
    expect(html).toContain('You can see the ticks but not change them')
  })

  it('sits in the panel and leaves the score as it was', () => {
    const result = score(withFacts, blocks)
    expect(result).toEqual(score(base, blocks))
    const html = renderToStaticMarkup(<BriefPanel brief={withFacts} result={result} target={80} facts={control({ ticked: [FACTS[0].text] })} />)
    expect(html).toContain('What AI answers say')
    expect(html).toContain('1 of 2 ticked')
    expect(renderToStaticMarkup(<BriefPanel brief={base} result={score(base, blocks)} target={80} facts={control()} />)).toContain('None for this brief')
  })
})

describe('saving ticks', () => {
  let root: ReturnType<typeof createRoot> | null = null
  afterEach(() => { act(() => root?.unmount()); document.body.innerHTML = '' })

  type Hook = ReturnType<typeof useFactTicks>
  async function mount(initial: string[], send?: TickFact) {
    const seen: { now: Hook | null } = { now: null }
    function Probe() {
      const hook = useFactTicks(initial, send)
      useEffect(() => { seen.now = hook })
      return null
    }
    root = createRoot(document.body.appendChild(document.createElement('div')))
    await act(async () => root!.render(<Probe />))
    return seen
  }

  it('sends ticks one after another, in order, and shows the answer to the last', async () => {
    const sent: [string, boolean][] = []
    const waiting: (() => void)[] = []
    let server: string[] = []
    const send: TickFact = (fact, on) => {
      sent.push([fact, on])
      return new Promise((resolve) => waiting.push(() => {
        server = on ? [...server.filter((t) => t !== fact), fact] : server.filter((t) => t !== fact)
        resolve({ facts_ticked: server })
      }))
    }
    const seen = await mount([], send)
    await act(async () => { seen.now!.tick!('A', true); seen.now!.tick!('A', false); seen.now!.tick!('B', true) })
    // Shown at once, before any answer.
    expect(seen.now!.ticked).toEqual(['B'])
    // Only the first has gone: the next waits for its answer.
    expect(sent).toEqual([['A', true]])
    for (let i = 0; i < 3; i++) await act(async () => { waiting.shift()!() })
    expect(sent).toEqual([['A', true], ['A', false], ['B', true]])
    expect(seen.now!.ticked).toEqual(['B'])
    expect(seen.now!.error).toBe('')
  })

  it('puts back what the server last said when a tick fails', async () => {
    const send: TickFact = async (fact) => {
      if (fact === 'B') throw new ApiError(403, 'This link is view only')
      return { facts_ticked: ['A'] }
    }
    const seen = await mount([], send)
    await act(async () => { seen.now!.tick!('A', true) })
    await act(async () => { seen.now!.tick!('B', true) })
    expect(seen.now!.ticked).toEqual(['A'])
    expect(seen.now!.error).toBe('This link is view only')
  })

  it('cannot tick without a way to save', async () => {
    const seen = await mount(['A'])
    expect(seen.now!.tick).toBeUndefined()
    expect(seen.now!.ticked).toEqual(['A'])
  })
})
