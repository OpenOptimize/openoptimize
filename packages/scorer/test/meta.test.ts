import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { DESCRIPTION_GUIDE, TITLE_GUIDE, blocksFromDoc, chars, guides, score, type Brief, type Check, type PageMeta } from '../src/index.ts'
import { brief } from './fixture.ts'

const heading = (level: number, text: string) => ({ type: 'heading', attrs: { level }, content: [{ type: 'text', text }] })
const para = (text: string) => ({ type: 'paragraph', content: [{ type: 'text', text }] })
const doc = {
  type: 'doc',
  content: [
    heading(1, 'How to make a sourdough starter'),
    para('Flour and water make a starter. Feed it daily.'),
    heading(2, 'Feeding'),
    para('Feed the sourdough starter with flour.'),
  ],
}
const blocks = blocksFromDoc(doc)

/** A brief shaped as builder 0.5 made them, before the SEO title and description were checked. */
const before: Brief = {
  ...structuredClone(brief),
  checks: [
    { id: 'title', kind: 'keyword_in_title', weight: 4 },
    { id: 'intro', kind: 'keyword_in_intro' },
    { id: 'subheadings', kind: 'subheading_range', min: 2, max: 5 },
    { id: 'heading-terms', kind: 'terms_in_subheadings', min: 1 },
    { id: 'paragraphs', kind: 'paragraph_range', min: 3, max: 8 },
  ],
}

/** The same brief as builder 0.6 makes them: four more checks and a structure share of a quarter. */
const META_CHECKS: Check[] = [
  { id: 'seo-title', kind: 'keyword_in_seo_title', weight: 6 },
  { id: 'seo-title-length', kind: 'seo_title_length', min: 40, max: 60, weight: 3 },
  { id: 'description', kind: 'keyword_in_description', weight: 3 },
  { id: 'description-length', kind: 'description_length', min: 120, max: 160, weight: 3 },
]
const after: Brief = {
  ...structuredClone(before),
  weights: { coverage: 0.65, usage: 0.1, structure: 0.25 },
  checks: [
    { id: 'title', kind: 'keyword_in_title', weight: 5 },
    { id: 'intro', kind: 'keyword_in_intro', weight: 1.25 },
    { id: 'subheadings', kind: 'subheading_range', min: 2, max: 5, weight: 1.25 },
    { id: 'heading-terms', kind: 'terms_in_subheadings', min: 1, weight: 1.25 },
    { id: 'paragraphs', kind: 'paragraph_range', min: 3, max: 8, weight: 1.25 },
    ...META_CHECKS,
  ],
}

const good: PageMeta = {
  title: 'How to make a sourdough starter in a week', // 41 characters
  description:
    'Make a sourdough starter from flour and water in about a week. What to feed it, how often, and how to tell when it is ready to bake with.', // 137
}
const check = (b: Brief, meta: PageMeta, id: string) => score(b, blocks, meta).checks.find((c) => c.id === id)!

describe('characters', () => {
  it('counts each character once, after tidying the space around and between words', () => {
    expect(chars('  Sourdough   starter \n guide ')).toBe('Sourdough starter guide'.length)
    expect(chars('Crème brûlée')).toBe(12)
    expect(chars('Starter 🍞')).toBe(9)
    expect(chars('')).toBe(0)
  })
  it('counts composed and decomposed accents alike', () => {
    expect(chars('Cr\u00e8me br\u00fbl\u00e9e')).toBe(chars('Cre\u0300me bru\u0302le\u0301e'))
    const title = 'a'.repeat(59)
    const c = { ...after, checks: [{ id: 'seo-title-length', kind: 'seo_title_length', min: 30, max: 60 } as Check] }
    expect(check(c, { title: title + '\u00e9', description: '' }, 'seo-title-length').pass).toBe(true)
    expect(check(c, { title: title + 'e\u0301', description: '' }, 'seo-title-length').pass).toBe(true)
  })
})

describe('SEO title and meta description checks', () => {
  it('passes all four for a title and description that meet them', () => {
    const r = score(after, blocks, good)
    expect(chars(good.title)).toBe(41)
    expect(chars(good.description)).toBe(137)
    expect(r.checks.filter((c) => c.id !== 'title' && META_CHECKS.some((m) => m.id === c.id)).every((c) => c.pass)).toBe(true)
  })

  it('wants every content word of the keyword in the SEO title', () => {
    expect(check(after, good, 'seo-title').pass).toBe(true)
    const partial = check(after, { ...good, title: 'How to make a sourdough loaf at home' }, 'seo-title')
    expect(partial).toMatchObject({ pass: false, label: 'Keyword in the SEO title', fix: 'Put "how to make sourdough starter" in the SEO title' })
  })

  it('does not read the draft title for the SEO title', () => {
    expect(check(after, { title: '', description: good.description }, 'seo-title').pass).toBe(false)
  })

  it('checks the SEO title length in characters, both ends included', () => {
    const at = (title: string) => check(after, { ...good, title }, 'seo-title-length')
    expect(at('x'.repeat(40)).pass).toBe(true)
    expect(at('x'.repeat(60)).pass).toBe(true)
    expect(at('x'.repeat(39))).toMatchObject({ pass: false, label: 'SEO title length: 40 to 60 characters (this one has 39)', fix: 'Lengthen the SEO title by 1 character' })
    expect(at('x'.repeat(65))).toMatchObject({ pass: false, fix: 'Shorten the SEO title by 5 characters' })
    expect(at('')).toMatchObject({ pass: false, fix: 'Write an SEO title of 40 to 60 characters' })
  })

  it('wants the keyword in the meta description', () => {
    expect(check(after, good, 'description').pass).toBe(true)
    expect(check(after, { ...good, description: 'Flour, water and a week.' }, 'description')).toMatchObject({
      pass: false,
      label: 'Keyword in the meta description',
      fix: 'Mention "how to make sourdough starter" in the meta description',
    })
  })

  it('checks the description length', () => {
    const at = (description: string) => check(after, { ...good, description }, 'description-length')
    expect(at('x'.repeat(120)).pass).toBe(true)
    expect(at('x'.repeat(100))).toMatchObject({ pass: false, label: 'Meta description length: 120 to 160 characters (this one has 100)', fix: 'Lengthen the meta description by 20 characters' })
    expect(at('x'.repeat(170))).toMatchObject({ pass: false, fix: 'Shorten the meta description by 10 characters' })
  })

  it('makes the four checks worth 15 points at the new split, the SEO title keyword 6 of them', () => {
    const empty = score(after, blocks)
    const gain = (id: string) => empty.checks.find((c) => c.id === id)!.gain
    expect(gain('seo-title')).toBe(6)
    expect(gain('seo-title-length') + gain('description') + gain('description-length')).toBe(9)
    expect(score(after, blocks, good).score - empty.score).toBe(15)
    // The draft's own title is still worth what it was: 5 points.
    expect(score(after, blocks.slice(1), good).checks.find((c) => c.id === 'title')!.gain).toBe(5)
  })

  it('never counts brief terms in the title or description', () => {
    const stuffed = { title: 'flour flour flour', description: 'feed feed feed flour sourdough starter' }
    expect(score(after, blocks, stuffed).terms).toEqual(score(after, blocks).terms)
  })

  it('keeps the gains adding up to the points missing', () => {
    const r = score(after, blocks, { title: 'Starter', description: '' })
    const open = r.actions.reduce((s, a) => s + a.gain, 0)
    const w = after.weights
    expect(open + 100 * (w.coverage * r.coverage + w.usage * r.usage + w.structure * r.structure)).toBeCloseTo(100, 9)
  })
  it('never passes the keyword checks on empty fields, whatever the keyword', () => {
    // "$" leaves the scorer no word to look for; the keyword's own words stand in.
    const odd: Brief = { ...after, keyword: 'how much is $', keywordTokens: ['$'] }
    expect(check(odd, { title: '', description: '' }, 'seo-title').pass).toBe(false)
    expect(check(odd, { title: '', description: '' }, 'description').pass).toBe(false)
    expect(check(odd, { title: 'How much is a dollar', description: '' }, 'seo-title').pass).toBe(true)
    expect(check(odd, { title: 'A dollar', description: '' }, 'seo-title').pass).toBe(false)
  })

  it('leaves the older keyword checks scoring such a keyword as before', () => {
    const odd: Brief = { ...before, keyword: 'how much is $', keywordTokens: ['$'] }
    expect(score(odd, blocks).checks.find((c) => c.id === 'title')!.pass).toBe(true)
  })
})

describe('briefs built before these checks', () => {
  it('score exactly as under scorer 0.3.2, with or without a title and description', () => {
    // Pinned from scorer 0.3.2 on the same brief and draft.
    const r = score(before, blocks)
    expect(r.score).toBe(87)
    expect(r.structure).toBe(0.75)
    expect(r.checks.map((c) => [c.id, c.pass, c.gain])).toEqual([
      ['title', true, 0],
      ['intro', true, 0],
      ['subheadings', false, 1.25],
      ['heading-terms', true, 0],
      ['paragraphs', false, 1.25],
    ])
    expect(score(before, blocks, good)).toEqual(r)
  })

  it('get the general length guides, which are not scored', () => {
    expect(guides(before)).toEqual({ title: { ...TITLE_GUIDE, general: true }, description: { ...DESCRIPTION_GUIDE, general: true }, scored: false })
    expect(guides(after)).toEqual({ title: { min: 40, max: 60, general: false }, description: { min: 120, max: 160, general: false }, scored: true })
    const fallback: Brief = { ...after, checks: after.checks.map((c) => (c.kind === 'seo_title_length' ? { ...c, general: true } : c)) }
    expect(guides(fallback).title).toEqual({ min: 40, max: 60, general: true })
  })
})

describe('browser and server', () => {
  // The browser scores in a worker with the library; the server pipes the same
  // brief, document and fields through the command line. Both must agree.
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url))
  const run = (request: object) => {
    const done = spawnSync(process.execPath, [cli], { input: JSON.stringify(request), encoding: 'utf8' })
    expect(done.status, done.stderr).toBe(0)
    return JSON.parse(done.stdout) as unknown
  }

  it('give the same result for a document with an SEO title and description', () => {
    for (const meta of [good, { title: 'Starter', description: '' }, { title: '', description: '' }]) {
      expect(run({ op: 'score', brief: after, doc, meta })).toEqual(score(after, blocksFromDoc(doc), meta))
    }
  })

  it('give the same result for an older brief, and treat missing fields as empty', () => {
    expect(run({ op: 'score', brief: before, doc, meta: good })).toEqual(score(before, blocksFromDoc(doc)))
    expect(run({ op: 'score', brief: after, doc })).toEqual(score(after, blocksFromDoc(doc)))
  })

  it('measure lengths the same way', () => {
    const texts = ['  Sourdough   starter ', 'Crème brûlée', 'Starter 🍞']
    expect(run({ op: 'chars', texts })).toEqual(texts.map(chars))
  })
})
