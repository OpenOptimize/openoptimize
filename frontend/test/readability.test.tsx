import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { reading, score, type Block, type Brief, type Competitor, type Result } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { averageText, longText, ReadabilityEvidence, readabilitySummary, withinRange } from '../src/components/Readability'

const page = (rank: number, average: number, long: number): Competitor => ({
  rank, url: `https://site${rank}.example/`, domain: `site${rank}.example`, title: 'A page', words: 1000, subheadings: 4,
  excluded: null, score: 60, reading: { sentences: 40, average, long },
})
const base = {
  keyword: 'sourdough starter', keywordTokens: ['sourdough', 'starter'], terms: [], checks: [], questions: [],
  weights: { coverage: 0.65, usage: 0.1, structure: 0.25 }, words: { min: 900, max: 2000, median: 1200 },
  competitors: [page(1, 14.2, 5), page(2, 16, 10), page(3, 19.4, 20)],
} as unknown as Brief
const guided: Brief = { ...base, reading: { average: { min: 14, max: 19 }, long: { min: 5, max: 20 } } }
const older: Brief = base

const sentence = (n: number) => Array.from({ length: n }, (_, i) => (i === 0 ? 'Word' : 'word')).join(' ') + '.'
// Two sentences of 24 words: an average of 24, none long.
const draft: Block[] = [{ type: 'p', text: `${sentence(24)} ${sentence(24)}` }]
const r = reading(draft)

describe('the readability guide', () => {
  it('says the draft figures beside the pages range in plain words', () => {
    expect(averageText(r, guided)).toBe('Your sentences average 24 words; ranking pages 14 to 19')
    expect(longText(r, guided)).toBe('Long sentences (over 25 words): 0% of yours; ranking pages 5% to 20%')
    expect(withinRange(r, guided)).toBe(false)
  })

  it('shows no range on a brief built before the guide, not a wrong one', () => {
    expect(averageText(r, older)).toBe('Your sentences average 24 words')
    expect(longText(r, older)).toBe('Long sentences (over 25 words): 0% of yours')
    expect(withinRange(r, older)).toBeNull()
    const html = renderToStaticMarkup(<ReadabilityEvidence brief={older} reading={r} />)
    expect(html).not.toContain('ranking pages 1')
    expect(html).toContain('This brief has no range from the ranking pages')
  })

  it('names the long share in the row when that is what is off', () => {
    const mixed = { sentences: 2, words: 28, long: 1, average: 14, longShare: 0.5 }
    expect(readabilitySummary(mixed, guided)).toBe('50% long sentences · pages 5% to 20%')
  })

  it('rounds an exact half percent up', () => {
    expect(longText({ sentences: 40, words: 800, long: 23, average: 20, longShare: 23 / 40 }, older)).toContain('58% of yours')
  })

  it('has nothing to compare before the draft has a sentence', () => {
    const none = reading([])
    expect(readabilitySummary(none, guided)).toBe('No sentences yet')
    expect(withinRange(none, guided)).toBeNull()
  })

  it('sits in the panel beside the score, which it never changes', () => {
    const result: Result = score(guided, draft)
    expect(result).toEqual({ ...score(older, draft) })
    const html = renderToStaticMarkup(<BriefPanel brief={guided} result={result} target={80} />)
    expect(html).toContain('Readability')
    expect(html).toContain('24 words a sentence · pages 14 to 19')
    expect(html).toContain('A guide only, never scored')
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
    expect(html).toContain('never changes the content score')
  })
})
