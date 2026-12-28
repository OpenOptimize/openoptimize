import { describe, expect, it } from 'vitest'
import type { ScoredTerm } from '../src/components/Evidence'
import { cell, finds, firstDirection, foundAs, sorted, termsTsv, usualUses } from '../src/lib/terms-table'

const term = (id: string, more: Partial<ScoredTerm> = {}): ScoredTerm => ({
  id, term: id, variants: [id], tier: 'important', weight: 1, min: 1, max: 3, uses: [1, 2, 4, 9], usedBy: 4, inHeadings: 1,
  signals: { prevalence: 1, headings: 0, specificity: 1, relevance: 1 }, count: 0, status: 'missing', credit: 0, inRange: 0, gain: 1, ...more,
})
const ids = (terms: ScoredTerm[]) => terms.map((t) => t.id)

describe('usual uses', () => {
  it('runs from the lower quartile to the second highest of the pages that use it', () => {
    expect(usualUses([0, 2, 9, 0, 4, 3])).toEqual({ min: 3, max: 4 })
  })
  it('runs up to the highest when only one or two pages use it', () => {
    expect(usualUses([0, 1, 5])).toEqual({ min: 2, max: 5 })
    expect(usualUses([0, 3])).toEqual({ min: 3, max: 3 })
  })
  it('rounds a half as the builder rounds the target, so pages of one length give the same range', () => {
    expect(usualUses([2, 4])).toEqual({ min: 2, max: 4 })
    expect(usualUses([3, 5])).toEqual({ min: 4, max: 5 })
  })
  it('is nothing when no page uses it', () => {
    expect(usualUses([0, 0])).toBeNull()
    expect(cell(term('added', { uses: [0, 0] }), 'usual')).toBe('–')
  })
})

describe('sorting', () => {
  it('keeps the brief order among ties, whichever way it runs', () => {
    const terms = [term('b'), term('a'), term('top', { weight: 3 })]
    expect(ids(sorted(terms, { by: 'weight', direction: 'descending' }))).toEqual(['top', 'b', 'a'])
    expect(ids(sorted(terms, { by: 'weight', direction: 'ascending' }))).toEqual(['b', 'a', 'top'])
  })
  it('puts numbers in number order, and a range by its bottom then its top', () => {
    const terms = [term('ten', { min: 10, max: 12 }), term('two', { min: 2, max: 9 }), term('two-low', { min: 2, max: 3 })]
    expect(ids(sorted(terms, { by: 'target', direction: 'ascending' }))).toEqual(['two-low', 'two', 'ten'])
  })
  it('orders groups and statuses by what they mean, not by spelling', () => {
    const terms = [term('l', { tier: 'longtail', status: 'over' }), term('n', { tier: 'nice', status: 'ok' }), term('e', { tier: 'essential', status: 'missing' }), term('i', { status: 'low' })]
    expect(ids(sorted(terms, { by: 'group', direction: 'ascending' }))).toEqual(['e', 'i', 'n', 'l'])
    expect(ids(sorted(terms, { by: 'status', direction: 'ascending' }))).toEqual(['e', 'i', 'n', 'l'])
  })
  it('starts numbers from the highest and words from the first', () => {
    expect(firstDirection('pages')).toBe('descending')
    expect(firstDirection('term')).toBe('ascending')
  })
})

describe('search', () => {
  const feed = term('feed', { variants: ['feed', 'feeding'] })
  it('finds a term by a spelling that counts as it, and says which', () => {
    expect(finds(feed, ' FEEDing')).toBe(true)
    expect(foundAs(feed, 'feeding')).toBe('feeding')
    expect(foundAs(feed, 'fee')).toBeUndefined()
    expect(foundAs(feed, '')).toBeUndefined()
    expect(finds(feed, 'flour')).toBe(false)
  })
})

describe('copy', () => {
  it('gives a heading row, then the rows as shown', () => {
    expect(termsTsv([term('gutter guard', { count: 2, status: 'ok' })])).toBe(
      'Term\tGroup\tWeight\tPages\tIn headings\tUsual uses\tTarget\tYours\tStatus\ngutter guard\tImportant\t1.0\t4\t1\t2–4\t1–3\t2\tIn range')
  })
  it('keeps a term a spreadsheet would run as text, and each term on one row', () => {
    expect(termsTsv([term('=1+1')]).split('\n')[1]).toMatch(/^'=1\+1\t/)
    expect(termsTsv([term('two\twords\nhere')]).split('\n')[1]).toMatch(/^two words here\t/)
  })
})
