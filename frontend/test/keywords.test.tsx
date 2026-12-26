import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Brief, Result, Term } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { KeywordEvidence, KeywordRows } from '../src/components/Keywords'
import type { ScoredTerm } from '../src/components/Evidence'
import { builtBefore, countryName, keywordTermIds, targetKeywords } from '../src/lib/keywords'

const term = (id: string, text: string, extra: Partial<Term> = {}): Term => ({
  id,
  term: text,
  variants: [text],
  tier: 'essential',
  weight: 2,
  min: 1,
  max: 3,
  uses: [],
  usedBy: 3,
  inHeadings: 0,
  signals: { prevalence: 1, headings: 0, specificity: 1, relevance: 1 },
  ...extra,
})

const page = (n: number, keyword?: string, excluded: string | null = null): Brief['competitors'][number] => ({
  rank: n,
  url: `https://site${n}.example/a`,
  domain: `site${n}.example`,
  title: `Page ${n}`,
  words: 900,
  subheadings: 4,
  excluded,
  score: 60,
  ...(keyword ? { keyword } : {}),
})

const brief = {
  keyword: 'how to clean gutters',
  keywordTokens: ['clean', 'gutter'],
  locale: { country: 'AU', language: 'en', device: 'desktop' },
  terms: [
    term('how-to-clean-gutters', 'how to clean gutters'),
    // Merged under another spelling: still found by the scorer's key.
    term('gutter-guard', 'gutter guards', { variants: ['gutter guards', 'gutter guard'], added: true }),
    term('downpipe', 'downpipe', { tier: 'important' }),
  ],
  checks: [
    { id: 'kw-title', kind: 'keyword_in_title' },
    { id: 'kw-intro', kind: 'keyword_in_intro' },
    { id: 'subs', kind: 'min_subheadings', min: 3 },
  ],
  competitors: [page(1, 'how to clean gutters'), page(2, 'how to clean gutters'), page(3, 'how to clean gutters', 'Same site'), page(4, 'gutter guard')],
  questions: [],
  also: ['gutter guard', 'roof valley'],
} as unknown as Brief

const result = {
  scorer: '1',
  score: 55,
  coverage: 0.5,
  usage: 0.5,
  structure: 0.5,
  words: 400,
  terms: [
    { id: 'how-to-clean-gutters', count: 2, status: 'ok', credit: 1, inRange: 1, gain: 0 },
    { id: 'gutter-guard', count: 0, status: 'missing', credit: 0, inRange: 0, gain: 3 },
    { id: 'downpipe', count: 1, status: 'ok', credit: 1, inRange: 1, gain: 0 },
  ],
  checks: [
    { id: 'kw-title', label: 'Keyword in the title', fix: '', pass: true, gain: 0 },
    { id: 'kw-intro', label: 'Keyword in the first 100 words', fix: '', pass: false, gain: 2 },
    { id: 'subs', label: 'At least 3 subheadings', fix: '', pass: true, gain: 0 },
  ],
  actions: [],
} as unknown as Result

describe('targetKeywords', () => {
  const keywords = targetKeywords(brief)

  it('lists the main keyword first, then each also-cover keyword', () => {
    expect(keywords.map((k) => [k.keyword, k.main])).toEqual([
      ['how to clean gutters', true],
      ['gutter guard', false],
      ['roof valley', false],
    ])
  })

  it('finds the term that stands for each keyword, under any of its spellings', () => {
    expect(keywords.map((k) => k.term?.id ?? null)).toEqual(['how-to-clean-gutters', 'gutter-guard', null])
    expect([...keywordTermIds(keywords)]).toEqual(['how-to-clean-gutters', 'gutter-guard'])
  })

  it('counts the pages read from each keyword search, leaving out skipped pages', () => {
    expect(keywords.map((k) => k.pages)).toEqual([2, 1, 0])
  })

  it('counts every read page for a brief with one keyword', () => {
    const single = { ...brief, also: undefined, competitors: [page(1), page(2), page(3, undefined, 'Same site')] } as Brief
    expect(targetKeywords(single).map((k) => k.pages)).toEqual([2])
  })

  it('marks a keyword whose term was left out', () => {
    const off = { ...brief, terms: brief.terms.slice(0, 1), off: [{ ...brief.terms[1]!, at: 1 }] } as Brief
    expect(targetKeywords(off)[1]).toMatchObject({ keyword: 'gutter guard', term: null, off: true })
  })
})

const scored = (b: Brief, r: Result): ScoredTerm[] => b.terms.flatMap((t) => { const x = r.terms.find((y) => y.id === t.id); return x ? [{ ...t, ...x }] : [] })
const rows = (b: Brief, r: Result = result) => renderToStaticMarkup(<KeywordRows keywords={targetKeywords(b)} terms={scored(b, r)} open={() => {}} />)
const view = (b: Brief, at: number, canEdit = true, r: Result = result) => renderToStaticMarkup(<KeywordEvidence brief={b} result={r} keyword={targetKeywords(b)[at]!} terms={scored(b, r)} canEdit={canEdit} openTerm={() => {}} />)

describe('a keyword with no count', () => {
  it('says a brief built before 0.7.0 needs a rebuild to count its keyword, and that the checks still apply', () => {
    const old = { ...brief, builder: '0.5.2', terms: brief.terms.slice(1), also: undefined } as Brief
    expect(targetKeywords(old)[0]).toMatchObject({ term: null, old: true })
    expect(view(old, 0)).toContain('No count: this brief was built before keywords were kept as terms. Rebuilding it, by changing its pages or adding a term, adds the count. The checks below still apply.')
    expect(rows(old)).toContain('No count</span>')
  })

  it('does not blame the build when the keyword was left out', () => {
    const off = { ...brief, builder: '0.5.2', terms: brief.terms.slice(1), off: [{ ...brief.terms[0]!, at: 0 }] } as Brief
    expect(targetKeywords(off)[0]).toMatchObject({ off: true, old: false })
    expect(view(off, 0)).toContain('No count: it was left out of the terms, so its uses are not scored. Use it again from Left out, under Terms. The checks below still apply.')
  })

  it('offers no control a reader without edit rights cannot use', () => {
    const off = { ...brief, terms: brief.terms.slice(1), off: [{ ...brief.terms[0]!, at: 0 }] } as Brief
    expect(view(off, 0, false)).toContain('No count: it was left out of the terms, so its uses are not scored. The checks below')
    const old = { ...brief, builder: '0.5.2', terms: brief.terms.slice(1) } as Brief
    expect(view(old, 0, false)).toContain('No count: this brief was built before keywords were kept as terms. A rebuild adds the count.')
    expect(view(old, 0, false)).not.toContain('adding a term')
  })

  it('counts with the term still in the brief when another the scorer counts the same was left out', () => {
    // An older brief can keep two spellings as separate terms; one left out leaves the other counting.
    const twin = term('gutter-guards-2', 'gutter guard', { variants: ['gutter guard'] })
    const b = { ...brief, terms: [brief.terms[0]!, twin, brief.terms[2]!], off: [{ ...brief.terms[1]!, at: 1 }] } as Brief
    expect(targetKeywords(b)[1]).toMatchObject({ keyword: 'gutter guard', off: false, old: false })
    expect(targetKeywords(b)[1]!.term?.id).toBe('gutter-guards-2')
  })
})

describe('twin terms', () => {
  it('moves every term the scorer counts as a keyword out of Terms, and counts with the first', () => {
    const twin = term('gutter-guards-2', 'gutter guard', { variants: ['gutter guard'] })
    const b = { ...brief, terms: [...brief.terms, twin] } as Brief
    const keywords = targetKeywords(b)
    expect(keywords[1]!.term?.id).toBe('gutter-guard')
    expect([...keywordTermIds(keywords)]).toEqual(['how-to-clean-gutters', 'gutter-guard', 'gutter-guards-2'])
    const r = { ...result, terms: [...result.terms, { id: 'gutter-guards-2', count: 0, status: 'missing', credit: 0, inRange: 0, gain: 3 }] } as Result
    const html = renderToStaticMarkup(<BriefPanel brief={b} result={r} target={80} />)
    expect(html).not.toContain('gutter guards<b>')
    expect(html).toContain('1 of 1 covered')
    // Both still score: the keyword's row counts with the first, and its view offers the second by its own words.
    expect(rows(b, r)).toContain('data-opens="keyword:1"')
    const open = view(b, 1, true, r)
    expect(open).toContain('Counted as &quot;gutter guards&quot;.')
    expect(open).toContain('Also counted as')
    expect(open).toContain('aria-label="gutter guard. ')
  })
})

describe('edge cases', () => {
  it('matches a keyword with no counted words only to a term with its own text', () => {
    const b = { ...brief, also: ['$', '+'], terms: [...brief.terms, term('plus', '+')], off: [{ ...term('dollar', '$'), at: 0 }], competitors: [page(1, 'how to clean gutters')] } as unknown as Brief
    const [, dollar, plus] = targetKeywords(b)
    expect(dollar!.terms).toEqual([])
    expect(dollar!.off).toBe(true)
    expect(plus!.terms.map((t) => t.id)).toEqual(['plus'])
  })

  it('says how many pages were read, without saying a search found them', () => {
    const alone = { ...brief, also: [], competitors: [page(1), page(2)] } as unknown as Brief
    const html = view(alone, 0)
    expect(html).toContain('2 pages read.')
    expect(html).not.toContain('Its search')
  })

  it('keeps the keyword as typed on its row when its term has other words', () => {
    // "gutter guard" is counted by the term "gutter guards".
    expect(rows(brief)).toContain('>gutter guard</span>')
    expect(view(brief, 1)).toContain('Counted as &quot;gutter guards&quot;.')
    expect(view(brief, 0)).not.toContain('Counted as')
  })
})

describe('builtBefore', () => {
  it('compares builder versions part by part', () => {
    expect(builtBefore('0.5.2', [0, 7, 0])).toBe(true)
    expect(builtBefore('0.6.9', [0, 7, 0])).toBe(true)
    expect(builtBefore('0.7.0', [0, 7, 0])).toBe(false)
    expect(builtBefore('0.10.0', [0, 7, 0])).toBe(false)
    expect(builtBefore('1.0.0', [0, 7, 0])).toBe(false)
    expect(builtBefore('test', [0, 7, 0])).toBe(false)
    expect(builtBefore(undefined, [0, 7, 0])).toBe(false)
  })
})

describe('countryName', () => {
  it('names the country, and shows an unknown code as it is', () => {
    expect(countryName('AU')).toBe('Australia')
    expect(countryName('gb')).toBe('United Kingdom')
    expect(countryName('not a code')).toBe('not a code')
  })
})

describe('the target keywords above the terms', () => {
  it('shows each keyword with its uses against its range, from the scorer, main one first', () => {
    const html = rows(brief)
    expect(html).toContain('>Target keywords</h2>')
    expect(html.indexOf('how to clean gutters')).toBeLessThan(html.indexOf('gutter guard'))
    expect(html).toContain('data-status="ok"><b>2/1–3</b>')
    expect(html).toContain('data-status="missing"><b>0/1–3</b>')
  })

  it('says "Target keyword" for one', () => {
    expect(rows({ ...brief, also: [] } as unknown as Brief)).toContain('>Target keyword</h2>')
  })

  it('shows the main keyword its checks only, as the scorer judged them', () => {
    const html = view(brief, 0)
    // The dot is colour only, so a screen reader hears the outcome in words.
    expect(html).toContain('data-pass="true"><span class="ev-dot"></span><span class="sr-only">Met: </span>Keyword in the title')
    expect(html).toContain('data-pass="false"><span class="ev-dot"></span><span class="sr-only">Not met: </span>Keyword in the first 100 words')
    expect(html).not.toContain('At least 3 subheadings')
    expect(view(brief, 1)).not.toContain('Keyword in the title')
  })

  it('says where the keyword was searched and how many pages each search gave', () => {
    expect(view(brief, 0)).toContain('Main keyword, searched in Australia. 2 pages listed under it.')
    // A page is listed under the first keyword that found it, so an extra keyword shows what its search added.
    expect(view(brief, 1)).toContain('Also cover. Its search added 1 page.')
    expect(view(brief, 2)).toContain('Its search added 0 pages.')
    expect(view(brief, 2)).toContain('No count: it is not a term in this brief.')
  })
})

describe('BriefPanel terms list', () => {
  const html = renderToStaticMarkup(<BriefPanel brief={brief} result={result} target={80} />)

  it('lists the target keywords above the terms, with no tab of their own', () => {
    expect(html.indexOf('Target keywords')).toBeLessThan(html.indexOf('>Terms</h2>'))
    expect(html).not.toContain('>Keywords</button>')
  })

  it('shows no tabs for a brief with no Google data, and keeps the To do only switch', () => {
    expect(html).not.toContain('aria-label="Which terms"')
    expect(html).toContain('role="switch" aria-checked="false"')
    expect(html).toContain('To do only')
  })

  it('lists the coverage terms alone, and counts only those', () => {
    expect(html).toContain('downpipe<b>1/1–3</b>')
    expect(html).not.toContain('how to clean gutters<b>')
    expect(html).not.toContain('gutter guards<b>')
    expect(html).toContain('1 of 1 covered')
  })
})

describe('BriefPanel with Google data', () => {
  const google = { ...brief, terms: [...brief.terms, term('ladder', 'ladder')], google: { entities: [{ name: 'downpipe', type: 'OTHER', salience: 0.015, pages: [{ page: 0, salience: 0.02 }, { page: 1, salience: 0.01 }, { page: 3, salience: 0.03 }], term: 'downpipe' }, { name: 'roof', type: 'OTHER', salience: 0.0075, pages: [{ page: 0, salience: 0.01 }, { page: 1, salience: 0.01 }, { page: 3, salience: 0.01 }], out: 'common' }] } } as unknown as Brief
  const r = { ...result, terms: [...result.terms, { id: 'ladder', count: 0, status: 'missing', credit: 0, inRange: 0, gain: 1 }] } as Result
  const html = renderToStaticMarkup(<BriefPanel brief={google} result={r} target={80} />)

  it('offers All, NLP and Other with their counts', () => {
    expect(html).toContain('aria-label="Which terms"')
    expect(html).toContain('aria-label="All, 2 terms"')
    expect(html).toContain('aria-label="NLP, 1 term"')
    expect(html).toContain('aria-label="Other, 1 term"')
  })

  it('counts every coverage term as covered or not, whichever tab is open', () => {
    expect(html).toContain('1 of 2 covered')
  })
})
