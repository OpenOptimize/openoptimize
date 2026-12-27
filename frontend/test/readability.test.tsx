import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { reading, score, type Block, type Brief, type Competitor, type Reading, type Result } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { gradeOf, ReadabilityEvidence, readabilitySummary, readingChecks } from '../src/components/Readability'

const page = (rank: number, average: number, long: number): Competitor => ({
  rank, url: `https://site${rank}.example/`, domain: `site${rank}.example`, title: 'A page', words: 1000, subheadings: 4,
  excluded: null, score: 60, reading: { sentences: 40, average, long, grade: rank + 5 },
})
const base = {
  keyword: 'sourdough starter', locale: { country: 'AU', language: 'en', device: 'desktop' }, keywordTokens: ['sourdough', 'starter'], terms: [], checks: [], questions: [],
  weights: { coverage: 0.65, usage: 0.1, structure: 0.25 }, words: { min: 900, max: 2000, median: 1200 },
  competitors: [page(1, 14.2, 5), page(2, 16, 10), page(3, 19.4, 20)],
} as unknown as Brief
const guided: Brief = { ...base, reading: { average: { min: 14, max: 19 }, long: { min: 5, max: 20 }, grade: { min: 6, max: 8 } } }
const older: Brief = base

const sentence = (n: number) => Array.from({ length: n }, (_, i) => (i === 0 ? 'Word' : 'word')).join(' ') + '.'
// Two sentences of 24 words: an average of 24, none long.
const draft: Block[] = [{ type: 'p', text: `${sentence(24)} ${sentence(24)}` }]
const r = reading(draft)

describe('the readability guide', () => {
  const names = (reading: Reading, brief: Brief) => readingChecks(reading, brief).map((c) => [c.name, c.pass])

  it('says each figure as a goal, met or not, at the top of the pages range', () => {
    expect(readingChecks(r, guided).map((c) => [c.name, c.found, c.fix, c.pass])).toEqual([
      ['Reading grade is 8 or lower', `Yours is grade ${gradeOf(r)}. Ranking pages: 6 to 8.`, '', true],
      ['Sentences average 19 words or fewer', 'Yours average 24. Ranking pages: 14 to 19.', 'Split some sentences in two', false],
      ['At most 20% of sentences are over 25 words', '0% of yours are. Ranking pages: 5% to 20%.', '', true],
    ].map((row, i) => (i === 0 ? [row[0], row[1], gradeOf(r) <= 8 ? '' : 'Use shorter sentences and plainer words', gradeOf(r) <= 8] : row)))
  })

  it('never faults a draft for being easier to read than the pages', () => {
    expect(names({ sentences: 10, words: 60, long: 0, average: 6, longShare: 0, grade: 2 }, guided).every(([, pass]) => pass)).toBe(true)
  })

  it('uses general goals, and says so, on a brief with no range', () => {
    expect(names(r, older).map(([name]) => name)).toEqual(['Reading grade is 9 or lower', 'Sentences average 20 words or fewer', 'At most 25% of sentences are over 25 words'])
    const html = renderToStaticMarkup(<ReadabilityEvidence brief={older} reading={r} />)
    expect(html).not.toContain('Ranking pages:')
    expect(html).toContain('These are general goals')
    const ungraded: Brief = { ...guided, reading: { average: { min: 14, max: 19 }, long: { min: 5, max: 20 } } }
    expect(renderToStaticMarkup(<ReadabilityEvidence brief={ungraded} reading={r} />)).toContain('The grade is a general goal')
  })

  it('never says no sentence is long when one is', () => {
    const none: Brief = { ...guided, reading: { ...guided.reading!, long: { min: 0, max: 0 } } }
    expect(readingChecks({ sentences: 250, words: 2500, long: 1, average: 10, longShare: 1 / 250, grade: 5 }, none)[2]).toMatchObject({ name: 'No sentence is over 25 words', pass: false })
  })

  it('gives no grade in another language', () => {
    const german: Brief = { ...guided, locale: { ...guided.locale, language: 'de' } }
    expect(readingChecks(r, german).map((c) => c.id)).toEqual(['average', 'long'])
    expect(readabilitySummary(r, german)).toBe('24 words a sentence · 1 of 2 met')
  })

  it('rounds an exact half percent up', () => {
    expect(readingChecks({ sentences: 40, words: 800, long: 23, average: 20, longShare: 23 / 40, grade: 8 }, older)[2]!.found).toBe('58% of yours are.')
  })

  it('has nothing to compare before the draft has a sentence', () => {
    const none = reading([])
    expect(readabilitySummary(none, guided)).toBe('No sentences yet')
    expect(readingChecks(none, guided)).toEqual([])
  })

  it('sits in the panel beside the score, which it never changes', () => {
    const result: Result = score(guided, draft)
    expect(result).toEqual({ ...score(older, draft) })
    const html = renderToStaticMarkup(<BriefPanel brief={guided} result={result} target={80} />)
    expect(html).toContain(`aria-label="Readability: ${readabilitySummary(r, guided)}"`)
  })

  it('lists only the pages that set the range', () => {
    const also: Brief = { ...guided, competitors: [...guided.competitors, { ...page(4, 30, 60), keyword: 'rye starter' }] }
    const html = renderToStaticMarkup(<ReadabilityEvidence brief={also} reading={r} />)
    expect(html).toContain('site3.example')
    expect(html).not.toContain('site4.example')
    // With no range the pages are still listed, with nothing said of a range.
    const html2 = renderToStaticMarkup(<ReadabilityEvidence brief={older} reading={r} />)
    expect(html2).toContain('site1.example')
    expect(html2).not.toContain('middle half')
  })

  it('lists each ranking page with its own figures', () => {
    const html = renderToStaticMarkup(<ReadabilityEvidence brief={guided} reading={r} />)
    for (const c of guided.competitors) {
      expect(html).toContain(c.domain)
      expect(html).toContain(`${c.reading!.average.toFixed(1)}<`)
    }
    expect(html).toContain('never changes a score')
  })
})
