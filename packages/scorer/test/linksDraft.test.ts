import { describe, expect, it } from 'vitest'
import { addLink, linksIn, linkTargets, siteLinksIn, score, type Brief, type SitePage } from '../src/index.ts'
import { blocksFromDoc, type PMNode } from '../src/tiptap.ts'

const SITE = 'https://bakery.example'
const term = (text: string) => ({ id: text.replaceAll(' ', '-'), term: text, variants: [text], tier: 1, weight: 1, min: 1, max: 3 })
const brief = { keyword: 'baking bread', keywordTokens: ['baking', 'bread'], terms: [term('rye flour'), term('stone mill')], competitors: [], weights: { coverage: 50, usage: 20, structure: 30 }, checks: [] } as unknown as Brief
const page = (path: string, title: string): SitePage => ({ address: SITE + path, title, profile: { anchors: [{ text: title, sources: ['title'] }], terms: [] } })
const pages = [page('/rye', 'Rye flour'), page('/mill', 'Seven things to know before you buy a stone mill today'), page('/oven', 'Rye flour ovens')]
const targets = linkTargets(brief, pages).targets
const text = (t: string, ...marks: object[]) => ({ type: 'text', text: t, ...(marks.length ? { marks } : {}) })
const doc = (...content: object[]) => ({ type: 'doc', content: content.map((c) => ({ type: 'paragraph', content: Array.isArray(c) ? c : [c] })) }) as unknown as PMNode
const draft = doc(text('We bake. Rye flour is dark! A stone mill helps.'), [text('Buy rye '), text('flour', { type: 'bold' }), text(' here.')])

describe('the links in a draft, for the API', () => {
  it('gives every page with its state, reason, places and sentences', () => {
    const got = linksIn(targets, draft)
    const by = Object.fromEntries(got.pages.map((p) => [p.address.slice(SITE.length), p]))
    expect(by['/rye']).toMatchObject({ state: 'good', terms: ['rye flour'], place: '0:9-18', places: ['0:9-18', '1:4-13'], phrase: 'Rye flour', source: 'title', competes: false })
    expect(by['/mill']).toMatchObject({ state: 'check', place: '0:30-40', places: ['0:30-40'], phrase: 'stone mill', source: null })
    expect(by['/oven']).toMatchObject({ state: 'no_words', place: null, places: [], phrase: 'rye flour ovens', source: 'title' })
    expect(got.places).toEqual({
      '0:9-18': { words: 'Rye flour', sentence: 'Rye flour is dark!', block: 'p' },
      '1:4-13': { words: 'rye flour', sentence: 'Buy rye flour here.', block: 'p' },
      '0:30-40': { words: 'stone mill', sentence: 'A stone mill helps.', block: 'p' },
    })
  })

  it('puts a link on the best place, and on another when asked, and changes nothing else', () => {
    const best = addLink(targets, draft, `${SITE}/rye`)
    if ('refused' in best) throw new Error(best.refused)
    const href = { type: 'link', attrs: { href: `${SITE}/rye` } }
    expect(best).toMatchObject({ place: '0:9-18', words: 'Rye flour', sentence: 'Rye flour is dark!' })
    expect(best.doc.content![0]!.content).toEqual([text('We bake. '), text('Rye flour', href), text(' is dark! A stone mill helps.')])
    expect(best.doc.content![1]).toBe(draft.content![1])

    const other = addLink(targets, draft, `${SITE}/rye`, '1:4-13')
    if ('refused' in other) throw new Error(other.refused)
    expect(other.doc.content![1]!.content).toEqual([text('Buy '), text('rye ', href), text('flour', href, { type: 'bold' }), text(' here.')])
    expect(linksIn(targets, other.doc).pages.find((p) => p.address === `${SITE}/rye`)).toMatchObject({ state: 'linked', place: '1:4-13', places: [] })
    // The words are the same, so the score is.
    expect(blocksFromDoc(other.doc).map((b) => b.text)).toEqual(blocksFromDoc(draft).map((b) => b.text))
    expect(score(brief, blocksFromDoc(other.doc)).score).toBe(score(brief, blocksFromDoc(draft)).score)
  })

  it('needs a place for a page that is only a loose fit', () => {
    expect(addLink(targets, draft, `${SITE}/mill`)).toEqual({ refused: 'choose' })
    expect(addLink(targets, draft, `${SITE}/mill`, '0:30-40')).toMatchObject({ words: 'stone mill', sentence: 'A stone mill helps.' })
  })

  it('cuts a very long sentence at a space, and stays quick with thousands of places', () => {
    const long = doc(text(`${'plain words '.repeat(40)}rye flour${' more words'.repeat(40)}`))
    const [only] = Object.values(linksIn(targets, long).places)
    expect(only!.sentence).toMatch(/^… (plain|words) .* rye flour more .* (more|words) …$/)
    expect(only!.sentence.length).toBeLessThan(420)

    const [wide] = Object.values(linksIn(targets, doc(text(`${'wonderful  '.repeat(40)}rye flour${'  wonderful'.repeat(40)}`))).places)
    expect(wide!.sentence).toMatch(/^… wonderful .* wonderful …$/)
    for (const ch of ['雨', '🍞']) {
      const [none] = Object.values(linksIn(targets, doc(text(`${ch.repeat(300)} rye flour ${ch.repeat(300)}`))).places)
      expect(none!.sentence).toMatch(new RegExp(`^… ${ch}{90,200} rye flour ${ch}{90,200} …$`, 'u'))
    }

    const many = doc(text('We sell rye flour here. '.repeat(5000)))
    const started = performance.now()
    const { places } = linksIn(targets, many)
    expect(performance.now() - started).toBeLessThan(5000)
    expect([Object.keys(places).length, new Set(Object.values(places).map((p) => p.sentence))]).toEqual([5000, new Set(['We sell rye flour here.'])])
  })

  it('says why it can’t', () => {
    const linked = addLink(targets, draft, `${SITE}/rye`)
    expect(addLink(targets, (linked as { doc: PMNode }).doc, `${SITE}/rye`)).toEqual({ refused: 'linked' })
    expect(addLink(targets, draft, `${SITE}/none`)).toEqual({ refused: 'unknown' })
    expect(addLink(targets, draft, `${SITE}/oven`)).toEqual({ refused: 'no_words' })
    expect(addLink(targets, draft, `${SITE}/rye`, '0:0-2')).toEqual({ refused: 'place' })
    expect(addLink(targets, draft, `${SITE}/rye`, null, { dismissed: [`${SITE}/rye`] })).toEqual({ refused: 'skipped' })
  })
})

describe('the links a draft has to its site', () => {
  const to = (href: string) => ({ type: 'link', attrs: { href } })
  it('lists every one, with its page where it is known, and none to other sites', () => {
    const linked = doc(
      [text('See '), text('our ', to('http://www.bakery.example/rye/?utm_source=x')), text('rye', to('http://www.bakery.example/rye/?utm_source=x'), { type: 'bold' })],
      [text('Shop', to('/shop')), text(' or '), text('mill', to(`${SITE}/mill#top`))],
      [text('news', to('https://paper.example/rye')), text(' mail', to('mailto:a@bakery.example'))],
    )
    expect(siteLinksIn(targets, linked).map((l) => [l.block, l.from, l.to, l.text, l.pieces?.length, l.target?.address ?? l.address])).toEqual([
      [0, 4, 11, 'our rye', 2, `${SITE}/rye`],
      [1, 0, 4, 'Shop', 1, '/shop'],
      [1, 8, 12, 'mill', 1, `${SITE}/mill`],
    ])
  })

  it('knows the site by another of its addresses when no page is listed', () => {
    const linked = doc(text('Shop', to(`${SITE}/shop`)))
    expect(siteLinksIn([], linked)).toEqual([])
    expect(siteLinksIn([], linked, ['bakery.example']).map((l) => l.address)).toEqual([`${SITE}/shop`])
  })
})

describe('words a page was given to try writing', () => {
  it('are a place to check once the draft has them, with where they came from', () => {
    const targets = linkTargets(brief, [{ address: `${SITE}/jars`, title: 'Rye Flour Jars for Home Bakers', profile: { anchors: [{ text: 'Rye Flour Jars for Home Bakers and Schools', sources: ['title'] }] } }]).targets
    const page = (text: string) => linksIn(targets, { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text }] }] }).pages[0]
    expect(page('Nothing.')).toMatchObject({ state: 'no_words', phrase: 'rye flour jars', source: 'title' })
    expect(page('We sell rye flour jars.')).toMatchObject({ state: 'check', phrase: 'rye flour jars', source: 'title', place: '0:8-22', places: ['0:8-22'] })
  })
})
