import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Brief, Result, Term } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'
import { KeywordsList } from '../src/components/Keywords'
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

describe('a keyword with no count', () => {
  const list = (b: Brief) => renderToStaticMarkup(<KeywordsList brief={b} result={result} keywords={targetKeywords(b)} open={() => {}} />)

  it('says a brief built before 0.7.0 needs a rebuild to count its keyword, and that the checks still apply', () => {
    const old = { ...brief, builder: '0.5.2', terms: brief.terms.slice(1), also: undefined } as Brief
    expect(targetKeywords(old)[0]).toMatchObject({ term: null, old: true })
    const html = list(old)
    expect(html).toContain('No count: this brief was built before keywords were kept as terms. Rebuilding it, by changing its pages or adding a term, adds the count. The checks below still look for all its words.')
    expect(html).toContain('how to clean gutters</span>')
  })

  it('does not blame the build when the keyword was left out', () => {
    const off = { ...brief, builder: '0.5.2', terms: brief.terms.slice(1), off: [{ ...brief.terms[0]!, at: 0 }] } as Brief
    expect(targetKeywords(off)[0]).toMatchObject({ off: true, old: false })
    expect(list(off)).toContain('No count: you left it out of the terms, so its uses are not scored. Use it again from Left out under Terms. The checks below still look for all its words.')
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

describe('KeywordsList', () => {
  const html = renderToStaticMarkup(<KeywordsList brief={brief} result={result} keywords={targetKeywords(brief)} open={() => {}} />)

  it('shows each keyword with its uses against its range, from the scorer', () => {
    expect(html).toContain('Main keyword')
    expect(html).toContain('how to clean gutters<b>2/1–3</b>')
    expect(html).toContain('Also cover')
    expect(html).toContain('gutter guard<b>0/1–3</b>')
    expect(html).toContain('data-status="missing"')
  })

  it('shows the main keyword checks only, as the scorer judged them', () => {
    expect(html).toContain('data-pass="true"><span class="ev-dot"></span>Keyword in the title')
    expect(html).toContain('data-pass="false"><span class="ev-dot"></span>Keyword in the first 100 words')
    expect(html).not.toContain('At least 3 subheadings')
  })

  it('says where the keywords were searched and how many pages each search gave', () => {
    expect(html).toContain('Searched in Australia.')
    expect(html).toContain('2 pages read from its search')
    expect(html).toContain('1 page read from its search')
    expect(html).toContain('No count: it is not a term in this brief. 0 pages read from its search.')
  })
})

describe('BriefPanel terms tab', () => {
  const html = renderToStaticMarkup(<BriefPanel brief={brief} result={result} target={80} />)

  it('offers the target keywords on their own tab', () => {
    expect(html).toContain('aria-label="Target keywords"')
    expect(html).toContain('>Keywords</button>')
    expect(html).toContain('aria-pressed="true">Terms</button>')
  })

  it('lists the coverage terms alone, and counts only those', () => {
    expect(html).toContain('downpipe<b>1/1–3</b>')
    expect(html).not.toContain('how to clean gutters<b>')
    expect(html).not.toContain('gutter guards<b>')
    expect(html).toContain('1 of 1 covered')
  })
})
