import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { score, type Block, type Brief, type Competitor } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { CompareView } from '../src/components/Compare'
import { compareSummary, measuresOf, pagesOf, sitsText, sortPages, usualText } from '../src/lib/compare'

const page = (rank: number, more: Partial<Competitor> = {}): Competitor => ({
  rank, url: `https://site${rank}.example/`, domain: `site${rank}.example`, title: 'A page', words: 1000 * rank, subheadings: 4 + rank, paragraphs: 20 - rank, images: rank - 1,
  excluded: null, score: 60 + rank, reading: { sentences: 40, average: 15, long: 10, grade: 6 + rank }, ...more,
})
const brief = {
  schema: 1, builder: '0.20.0', keyword: 'sourdough starter', keywordTokens: ['sourdough', 'starter'], locale: { country: 'AU', language: 'en', device: 'desktop' },
  fetchedAt: '2026-12-01T00:00:00Z', terms: [], questions: [], weights: { coverage: 0.65, usage: 0.1, structure: 0.25 }, words: { min: 1500, max: 2500, median: 2000 },
  checks: [
    { id: 'subheadings', kind: 'subheading_range', min: 1, max: 3 },
    { id: 'paragraphs', kind: 'paragraph_range', min: 0, max: 1 },
    { id: 'images', kind: 'image_range', min: 1, max: 1 },
  ],
  competitors: [page(1), page(2), page(3), { ...page(4), excluded: 'Not needed: enough pages were read' }],
  reading: { average: { min: 14, max: 19 }, long: { min: 5, max: 20 }, grade: { min: 7, max: 8 } },
} as Brief
// Two paragraphs, one subheading and no image: one figure in range, one over and one under.
const draft: Block[] = [{ type: 'h1', text: 'A title' }, { type: 'h2', text: 'Feed it' }, { type: 'p', text: 'We feed it.' }, { type: 'p', text: 'It is fed.' }]
const sits = (b: Brief, blocks = draft) => Object.fromEntries(measuresOf(b, score(b, blocks)).map((m) => [m.id, [m.yours, m.range && usualText(m.range), sitsText(m), m.scored]]))
const html = (b: Brief, blocks = draft) => renderToStaticMarkup(<CompareView brief={b} result={score(b, blocks)} />)

describe('the compare view', () => {
  it('puts the draft’s own figures beside the ranges the brief holds', () => {
    const result = score(brief, draft)
    const grade = Math.round(result.reading.grade!)
    expect(grade).toBeLessThan(7)
    expect(sits(brief)).toEqual({
      words: [result.words, '1,500 to 2,500', 'Below', false],
      headings: [1, '1 to 3', 'In range', true],
      paragraphs: [2, 'Up to 1', 'Above', true],
      images: [0, '1', 'Below', true],
      grade: [grade, '7 to 8', 'Easier', false],
    })
    expect(compareSummary(brief, result)).toBe('1 of 5 in the usual range')
  })

  it('leaves out what an older brief never measured, rather than showing nought', () => {
    const old = { ...brief, reading: undefined, checks: [{ id: 'subheadings', kind: 'min_subheadings', min: 2 }], competitors: brief.competitors.map(({ paragraphs: _p, images: _i, reading: _r, ...c }) => c) } as Brief
    expect(sits(old)).toEqual({ words: [10, '1,500 to 2,500', 'Below', false], headings: [1, '2 or more', 'Below', true] })
    expect(html(old)).not.toMatch(/Paragraphs|Images|Reading grade|Grade/)
    expect(html(old)).toContain('asks for a least number of headings only')
    expect(html(old)).not.toContain('second-highest')
  })

  it('shows a figure the pages have even when the brief sets no range for it', () => {
    const bare = { ...brief, checks: brief.checks.filter((c) => c.kind !== 'image_range') }
    expect(sits(bare).images).toEqual([0, null, 'No range from the pages', false])
  })

  it('shows a page’s missing figure as missing', () => {
    const mixed = { ...brief, competitors: [page(1, { images: undefined, score: null, reading: { sentences: 0, average: 0, long: 0, grade: 0 } }), page(2), page(3)] }
    expect(html(mixed).match(/<td class="n[^"]*">–<\/td>/g)).toHaveLength(3)
  })

  it('has a reading grade on English briefs only', () => {
    expect(sits({ ...brief, locale: { ...brief.locale, language: 'de' } }).grade).toBeUndefined()
    expect(sits({ ...brief, locale: { ...brief.locale, language: 'en-AU' } }).grade).toBeDefined()
    expect(sits(brief, []).grade).toEqual([null, '7 to 8', 'Nothing to measure yet', false])
    expect(sits({ ...brief, reading: undefined }).grade?.slice(1, 3)).toEqual([null, 'Too few pages for a range'])
  })

  it('sorts the pages either way, with a missing figure last', () => {
    const ranks = (by: Parameters<typeof sortPages>[1]) => sortPages([page(1), page(2, { images: undefined }), page(3)], by).map((c) => c.rank)
    expect(ranks({ by: 'rank', down: false })).toEqual([1, 2, 3])
    expect(ranks({ by: 'rank', down: true })).toEqual([3, 2, 1])
    expect(ranks({ by: 'images', down: true })).toEqual([3, 1, 2])
    expect(ranks({ by: 'images', down: false })).toEqual([1, 3, 2])
    expect(ranks({ by: 'score', down: true })).toEqual([3, 2, 1])
    // The brief holds the main keyword's pages first, then each "also cover" keyword's own from position 1.
    const also = [page(1), page(3), page(5), page(1, { domain: 'also' }), page(2)]
    expect(sortPages(also, { by: 'rank', down: false }).map((c) => [c.rank, c.domain])).toEqual([[1, 'site1.example'], [1, 'also'], [2, 'site2.example'], [3, 'site3.example'], [5, 'site5.example']])
    expect(sortPages(also, { by: 'rank', down: true }).map((c) => c.rank)).toEqual([5, 3, 2, 1, 1])
  })

  it('lists only the pages that were read, and says which set the ranges', () => {
    expect(pagesOf(brief)).toHaveLength(3)
    expect(html(brief)).not.toContain('site4.example')
    expect(html(brief)).not.toContain('set the ranges')
    const also = { ...brief, competitors: [...brief.competitors, page(5, { keyword: 'rye starter' })] }
    expect(html(also)).toContain('Found for “rye starter”')
    expect(html(also)).toContain('Only the pages found for “sourdough starter” set the ranges.')
    expect(html(also)).toContain('to the second-highest page')
    // Two pages of its own are enough to set the ranges, and then the top is the higher of them.
    const two = { ...also, competitors: [page(1, { keyword: brief.keyword }), page(2, { keyword: brief.keyword }), page(5, { keyword: 'rye starter' })] }
    expect(html(two)).toContain('to the highest page')
    // Rebuilt from another keyword's pages alone, those set the ranges.
    expect(html({ ...brief, competitors: [1, 2, 3].map((n) => page(n, { keyword: 'rye starter' })) })).not.toContain('set the ranges')
  })

  it('opens from the panel, saying how the draft measures up', () => {
    expect(renderToStaticMarkup(<BriefPanel brief={brief} result={score(brief, draft)} target={80} />)).toContain('aria-label="Compare: 1 of 5 in the usual range"')
  })
})
