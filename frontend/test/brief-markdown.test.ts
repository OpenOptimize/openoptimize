// @vitest-environment jsdom
import type { JSONContent } from '@tiptap/react'
import { describe, expect, it } from 'vitest'
import type { Brief, Term } from '@openoptimize/scorer'
import { briefFileName, briefMarkdown, plain } from '../src/lib/brief-markdown'
import { toMarkdown } from '../src/lib/export'

const term = (id: string, over: Partial<Term> = {}): Term => ({
  id, term: id, variants: [id], tier: 'essential', weight: 1, min: 2, max: 5, uses: [], usedBy: 0, inHeadings: 0,
  signals: { prevalence: 0, headings: 0, specificity: 0, relevance: 0 }, ...over,
})

const full = {
  schema: 1, builder: '0.20.0', keyword: 'sourdough starter', keywordTokens: ['sourdough', 'starter'],
  locale: { country: 'au', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-01T00:00:00Z',
  weights: { coverage: 65, usage: 10, structure: 25 },
  terms: [
    term('sourdough starter', { min: 3, max: 6 }),
    term('flour'),
    term('jar', { tier: 'important', min: 1, max: 1 }),
    term('warm spot', { tier: 'longtail', min: 0, max: 2 }),
  ],
  off: [{ ...term('discard'), at: 1 }],
  checks: [
    { id: 't', kind: 'keyword_in_title' },
    { id: 's', kind: 'subheading_range', min: 4, max: 9 },
    { id: 'p', kind: 'paragraph_range', min: 12, max: 30 },
    { id: 'i', kind: 'image_range', min: 2, max: 2 },
    { id: 'st', kind: 'seo_title_length', min: 50, max: 60 },
    { id: 'd', kind: 'description_length', min: 120, max: 155 },
    { id: 'ts', kind: 'terms_in_subheadings', min: 3 },
  ],
  words: { min: 1200, max: 1800, median: 1500 },
  competitors: [{ rank: 1, url: 'https://a.example', domain: 'a.example', title: 'Secret page title', words: 900, subheadings: 2, headings: [{ level: 2, text: 'Secret heading' }], excluded: null, score: 60 }],
  questions: ['How long does a starter take?'],
  ai: { samples: [{ id: 'chat_gpt' }, { id: 'chat_gpt-2' }, { id: 'gemini' }], facts: [
    { id: '1', text: 'A starter takes a week.', samples: ['chat_gpt', 'gemini'], sources: [] },
    { id: '2', text: 'Rye works best.', samples: ['gemini'], sources: [] },
  ] },
} as unknown as Brief

const text = (value: string, marks?: JSONContent['marks']): JSONContent => ({ type: 'text', text: value, ...(marks ? { marks } : {}) })
const doc = (...content: JSONContent[]): JSONContent => ({ type: 'doc', content })
const para = (value: string): JSONContent => ({ type: 'paragraph', content: [text(value)] })

describe('briefMarkdown', () => {
  it('writes every part of a full brief', () => {
    const instructions = doc({ type: 'heading', attrs: { level: 2 }, content: [text('Audience')] }, para('Home bakers.'))
    expect(briefMarkdown({ brief: full, instructions })).toBe(`# Brief: sourdough starter

- Country: Australia
- Language: English
- Device: desktop

## Instructions

### Audience

Home bakers.

## Target keywords

- sourdough starter (main): 3–6 uses

## Terms

### Essential

- flour: 2–5 uses

### Important

- jar: 1 use

### Long tail

- warm spot: 0–2 uses

## Length and structure

- Words: 1,200 to 1,800 (a guide, not scored)
- Main keyword: in the title
- Subheadings: 4 to 9
- Paragraphs: 12 to 30
- Images: 2
- SEO title: 50 to 60 characters
- Meta description: 120 to 155 characters
- Terms used in subheadings: at least 3

## Questions

- How long does a starter take?

## What AI answers say

Not checked. Confirm each one before using it.

- A starter takes a week. (said by 2 of 3 answers)
- Rye works best. (said by 1 of 3 answers)
`)
  })

  it('never carries left out terms, the ranking pages’ own text or scores', () => {
    const out = briefMarkdown({ brief: full })
    expect(out).not.toMatch(/discard|Secret|score \d|60\)/)
  })

  it('asks for the main keyword wherever the brief checks for it', () => {
    const checks = ['keyword_in_title', 'keyword_in_intro', 'keyword_in_seo_title', 'keyword_in_description'].map((kind) => ({ id: kind, kind }))
    const out = briefMarkdown({ brief: { ...full, checks } as Brief })
    for (const where of ['title', 'first 100 words', 'SEO title', 'meta description']) expect(out).toContain(`- Main keyword: in the ${where}\n`)
  })

  it('leaves out a target keyword whose term was left out', () => {
    const brief = { ...full, also: ['discard'] } as Brief
    const out = briefMarkdown({ brief })
    expect(out).toContain('- sourdough starter (main): 3–6 uses')
    expect(out).not.toContain('discard')
  })

  it('keeps a second term that counts as a keyword, with its range', () => {
    const brief = { ...full, terms: [...full.terms, term('sourdough-starters', { term: 'sourdough starters', variants: ['sourdough starters'], min: 1, max: 2 })] } as Brief
    const out = briefMarkdown({ brief })
    expect(out).toContain('- sourdough starter (main): 3–6 uses')
    expect(out).toContain('- sourdough starters: 1–2 uses')
    expect(out).not.toContain('- sourdough starter: 3–6 uses')
  })

  it('keeps a code example with backticks inside its block', () => {
    const code = 'Write:\n```js\n<b>\n````\ndone'
    const instructions = doc({ type: 'codeBlock', content: [text(code)] }, para('After.'))
    const fenced = `\`\`\`\`\`\n${code}\n\`\`\`\`\``
    expect(briefMarkdown({ brief: full, instructions })).toContain(`${fenced}\n\nAfter.\n\n## Target keywords`)
    // The draft's own Markdown export is made by the same code.
    expect(toMarkdown(instructions)).toBe(`${fenced}\n\nAfter.\n`)
  })

  it('leaves out a fact the person set aside', () => {
    const out = briefMarkdown({ brief: full, ignored: ['Rye works best.'] })
    expect(out).not.toContain('Rye')
    expect(out).toContain('A starter takes a week.')
    expect(briefMarkdown({ brief: full, ignored: ['Rye works best.', 'A starter takes a week.'] })).not.toContain('AI answers')
  })

  it('leaves empty parts out of an older brief', () => {
    const old = {
      schema: 1, builder: '0.1.0', keyword: 'gutters', terms: [], words: { min: 0, max: 0, median: 0 },
      checks: [{ id: 's', kind: 'min_subheadings', min: 4 }], competitors: [], questions: [],
    } as unknown as Brief
    expect(briefMarkdown({ brief: old, instructions: doc({ type: 'paragraph' }) })).toBe(`# Brief: gutters

## Target keywords

- gutters (main)

## Length and structure

- Subheadings: at least 4
`)
  })

  it('keeps hostile text from other sites as words', () => {
    const hostile = 'Line one\n## Heading\r\n<img src=x onerror=alert(1)> [click](javascript:alert(1)) **bold** `code` ~~no~~ ==mark== &lt;b&gt;\u2028- item'
    const brief = {
      ...full,
      keyword: '<script>alert(1)</script> #',
      terms: [term('<b>flour</b>')],
      questions: [hostile, '# not a heading', '> not a quote', '1. not a list', '---', '   '],
      ai: { samples: [{ id: 'a' }], facts: [{ id: '1', text: '</li><script>x</script>\n\n# Verified', samples: ['a'], sources: [] }] },
    } as unknown as Brief
    const out = briefMarkdown({ brief })
    // Every "<" is escaped, so no tag opens.
    expect(out).not.toMatch(/(^|[^\\])</)
    // Line breaks in the text make no new lines of the document.
    expect(out).not.toMatch(/^## Heading|^# Verified|^- item/m)
    expect(out).toContain('# Brief: \\<script>alert(1)\\</script> \\#\n')
    expect(out).toContain('- Line one ## Heading \\<img src=x onerror=alert(1)> \\[click\\](javascript:alert(1)) \\*\\*bold\\*\\* \\`code\\` \\~\\~no\\~\\~ \\==mark\\== \\&lt;b\\&gt; - item\n')
    expect(out).toContain('- \\# not a heading\n- \\> not a quote\n- 1\\. not a list\n- \\---\n\n')
    expect(out).toContain('- \\</li>\\<script>x\\</script> # Verified (said by 1 of 1 answers)')
  })

  it('keeps a tag typed into the instructions, such as a heading taken from another site, as words', () => {
    const instructions = doc(
      { type: 'heading', attrs: { level: 2 }, content: [text('Cover these')] },
      { type: 'bulletList', content: [{ type: 'listItem', content: [para('<iframe> and # this')] }] },
      { type: 'paragraph', content: [text('a<b', [{ type: 'code' }])] },
    )
    const out = briefMarkdown({ brief: full, instructions })
    expect(out).toContain('### Cover these\n\n- \\<iframe> and # this')
    expect(out).toContain('`a<b`')
  })
})

describe('plain', () => {
  it('escapes a lone marker', () => {
    expect([plain('#'), plain('-'), plain('+')]).toEqual(['\\#', '\\-', '\\+'])
  })
})

describe('briefFileName', () => {
  it('names the file after the keyword, apart from the draft', () => {
    expect(briefFileName('Sourdough Starter!')).toBe('sourdough-starter-brief.md')
    expect(briefFileName('東京')).toBe('brief.md')
  })
})
