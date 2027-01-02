import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { score, type Block, type Brief } from '@openoptimize/scorer'
import { CompareView } from '../src/components/Compare'
import { ScoreEvidence } from '../src/components/Evidence'
import { compareSummary, measuresOf, sitsText } from '../src/lib/compare'
import { originalText, rangesSet } from '../src/lib/targets'

const built = {
  schema: 1, builder: '0.20.0', keyword: 'sourdough starter', keywordTokens: ['sourdough', 'starter'], locale: { country: 'AU', language: 'en', device: 'desktop' },
  fetchedAt: '2026-12-01T00:00:00Z', terms: [], questions: [], weights: { coverage: 0.65, usage: 0.1, structure: 0.25 }, words: { min: 1500, max: 2500, median: 2000 },
  checks: [
    { id: 'title', kind: 'keyword_in_title', weight: 5 },
    { id: 'paragraphs', kind: 'paragraph_range', min: 18, max: 41, weight: 1.25 },
  ],
  competitors: [],
} as Brief
const own = {
  ...built, words: { ...built.words, goal: 8 },
  checks: [
    built.checks[0],
    { id: 'paragraphs', kind: 'paragraph_range', min: 1, max: 3, weight: 1.25, original: { min: 18, max: 41 } },
    { id: 'images', kind: 'image_range', min: 1, max: 2, weight: 1.25, original: null },
  ],
} as Brief
const draft: Block[] = [{ type: 'h1', text: 'A title' }, { type: 'p', text: 'We feed it every day.' }, { type: 'p', text: 'It is fed.' }]
const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
const compare = (b: Brief, change = false) => text(renderToStaticMarkup(<CompareView brief={b} result={score(b, draft)} setTargets={change ? async () => {} : undefined} />))
const evidence = (b: Brief, canChange: boolean) => text(renderToStaticMarkup(<MemoryRouter><ScoreEvidence brief={b} result={score(b, draft)} target={80} canChange={canChange} /></MemoryRouter>))

describe('your own targets', () => {
  it('are what the scorer reads, and a word goal moves nothing', () => {
    const passes = (b: Brief, id: string) => score(b, draft).checks.find((c) => c.id === id)?.pass
    expect(passes(built, 'paragraphs')).toBe(false)
    expect(passes(own, 'paragraphs')).toBe(true)
    expect(passes(own, 'images')).toBe(false)
    expect(score({ ...built, words: { ...built.words, goal: 8 } }, draft)).toEqual(score(built, draft))
  })

  it('are marked in the compare view with what they replaced', () => {
    const shown = Object.fromEntries(measuresOf(own, score(own, draft)).map((m) => [m.id, [m.range, sitsText(m), m.original]]))
    expect(shown).toMatchObject({
      words: [{ min: 8 }, 'Goal reached', { min: 1500, max: 2500 }],
      paragraphs: [{ min: 1, max: 3 }, 'In range', { min: 18, max: 41 }],
      images: [{ min: 1, max: 2 }, 'Below', null],
    })
    expect(compareSummary(own, score(own, draft))).toBe('2 of 3 in range')
    const html = compare(own, true)
    expect(html).toContain('Set by you. Ranking pages: 1,500 to 2,500')
    expect(html).toContain('Set by you. Ranking pages: 18 to 41')
    expect(html).toContain('Set by you. The ranking pages gave no range')
    expect(html.match(/Use the ranking pages’ range/g)).toHaveLength(3)
  })

  it('can be set for every figure, but only by someone who can change the brief', () => {
    // The brief has no range or count for headings or images, so a reader is shown neither.
    expect(compare(built, true).match(/Set your own/g)).toHaveLength(4)
    const reading = compare(built)
    expect(reading).not.toMatch(/Set your own|Headings (Scored|Guide)|Images/)
    const readingOwn = compare(own)
    expect(readingOwn).toContain('Set for this brief. Ranking pages: 18 to 41')
    expect(readingOwn).not.toMatch(/Set by you|Use the ranking pages|Change/)
  })

  it('are marked in the score view', () => {
    expect(evidence(own, true)).toMatch(/Paragraphs: 1 to 3 \(this draft has 2\) Set by you\. Ranking pages: 18 to 41/)
    expect(evidence(own, true)).toContain('the word goal you set is 8')
    expect(evidence(own, false)).toContain('Set for this brief. The ranking pages gave no range')
    expect(evidence(own, true)).toContain('they aren’t comparable')
    expect(evidence(built, true)).not.toMatch(/Set by you|goal|do not compare/)
    expect([rangesSet(built), rangesSet(own), rangesSet({ ...built, words: own.words })]).toEqual([false, true, false])
  })

  it('say what an older brief asked for', () => {
    expect(originalText({ min: 5 })).toBe('Ranking pages: 5 or more')
    expect(originalText({ min: 0, max: 4 })).toBe('Ranking pages: up to 4')
  })
})
