import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { addressKey, blocksFromDoc, linkTargets, readiness, score, suggestLinks, suggestLinksFromDoc, type Block, type Brief, type LinkSuggestion, type PageProfile, type PMNode, type SitePage } from '../src/index.ts'
import { coreOf } from '../src/links/phrases.ts'
import { brief } from './fixture.ts'

const SITE = 'https://www.bakery.example'
const from = (...sources: string[]) => (text: string) => ({ text, sources })
const title = from('title')
const h1 = from('h1')
const h2 = from('h2')
const slug = from('slug')
const search = from('search')
const page = (path: string, anchors: PageProfile['anchors'], terms: string[] = [], more: Partial<SitePage> = {}): SitePage => ({
  address: SITE + path,
  title: anchors?.[0]?.text ?? '',
  profile: { anchors, terms: terms.map((text) => ({ text })) },
  ...more,
})
const p = (text: string): Block => ({ type: 'p', text })
const targetsOf = (pages: SitePage[], own?: string[]) => linkTargets(brief, pages, own).targets
const paths = (list: { address: string }[]) => list.map((t) => t.address.slice(SITE.length))
/** Each row as "path state words". */
const rows = (list: LinkSuggestion[]) => list.map((s) => [s.address.slice(SITE.length), s.state, ...('anchor' in s ? [s.anchor.text] : 'phrase' in s ? [s.phrase] : [])])
const suggest = (pages: SitePage[], ...blocks: Block[]) => rows(suggestLinks(targetsOf(pages), blocks).suggestions)

describe('which pages to link to', () => {
  // Weights in the fixture brief: sourdough starter 3, feed 2, flour 1.
  it('adds up the weights of the shared terms, twice for one in the title or H1, and says which', () => {
    const [t] = targetsOf([page('/a', [title('Feeding schedule'), h2('Rye flour')], ['sourdough starter'])])
    expect(t!.relevance).toBe(2 * 2 + 1 + 3)
    expect(t!.shared).toEqual([
      { id: 'feed', term: 'feed', weight: 2, named: true, points: 4 },
      { id: 'sourdough-starter', term: 'sourdough starter', weight: 3, named: false, points: 3 },
      { id: 'flour', term: 'flour', weight: 1, named: false, points: 1 },
    ])
  })

  it('puts the most relevant first, then the shorter address, then the alphabet, whatever order they came in', () => {
    const pages = [page('/bb', [title('Flour')]), page('/ccc', [title('Flour')]), page('/aa', [title('Flour')]), page('/longest', [title('Sourdough starter')])]
    const want = ['/longest', '/aa', '/bb', '/ccc']
    expect(paths(targetsOf(pages))).toEqual(want)
    expect(linkTargets(brief, [...pages].reverse())).toEqual(linkTargets(brief, pages))
  })

  it('leaves out pages that share nothing and pages with no profile', () => {
    expect(targetsOf([page('/a', [title('Opening hours')]), { address: SITE + '/b', profile: {} }, { address: SITE + '/c' }, { address: SITE + '/d', profile: null }, page('/e', [])])).toEqual([])
    expect(targetsOf([])).toEqual([])
  })

  it('never lets a term run from one phrase into the next', () => {
    expect(targetsOf([page('/a', [title('Sourdough'), h2('Starter')])])).toEqual([])
  })

  it('lists a page given under two spellings once', () => {
    const twice = [page('/flour/', [title('Flour')]), { ...page('/flour', [title('Flour')]), address: 'http://bakery.example/flour' }]
    expect(targetsOf(twice).map((t) => t.address)).toEqual(['http://bakery.example/flour'])
  })
})

describe('the words a page can be linked by', () => {
  const phrases = (...args: Parameters<typeof page>) => targetsOf([page(...args)])[0]!.phrases.map((x) => [x.text, x.source])

  it('cuts a stored title or heading to the part that names the page', () => {
    const core = (text: string) => coreOf(text)?.text ?? null
    expect(core('Sourdough starter: what it costs')).toBe('Sourdough starter')
    expect(core('How to feed your sourdough starter')).toBe('feed your sourdough starter')
    expect(core('Rye Flour - 5 kg bag')).toBe('Rye Flour')
    expect(core('“Crème brûlée” for beginners')).toBe('Crème brûlée')
    expect(core('What is it?')).toBeNull()
    expect(core('One two three four five six seven')).toBeNull()
    expect(core('')).toBeNull()
  })

  it('tries the longest first, then title, H1, search, H2, address and term', () => {
    expect(
      phrases('/x', [title('Flour guide'), h1('Flour types'), h2('Flour storage'), slug('flour basics'), search('flour prices'), search('best rye flour')], ['flour mill']),
    ).toEqual([
      ['best rye flour', 'search'],
      ['Flour guide', 'title'],
      ['Flour types', 'h1'],
      ['flour prices', 'search'],
      ['Flour storage', 'h2'],
      ['flour basics', 'slug'],
      ['flour mill', 'term'],
    ])
  })

  it('puts phrases the matcher reads the same together, with every source', () => {
    const [t] = targetsOf([page('/x', [title('Rye Flours: a guide'), { text: 'rye flour', sources: ['h1', 'search'], impressions: 40 }], ['rye flour'])])
    expect(t!.phrases).toEqual([{ text: 'Rye Flours', source: 'title', sources: ['title', 'h1', 'search', 'term'], impressions: 40 }])
  })

  it('uses a lone word only when it is the whole title or H1 and a term of the brief', () => {
    expect(phrases('/x', [title('Flour')])).toEqual([['Flour', 'title']])
    expect(phrases('/x', [title('Contact us'), h2('Flour'), slug('flour')], ['flour'])).toEqual([])
  })

  it('uses a subheading or term only when it has a word of the page’s name', () => {
    expect(phrases('/x', [title('Flour guide'), h2('Rye flour'), h2('Opening hours')], ['flour mill', 'gift voucher'])).toEqual([
      ['Flour guide', 'title'],
      ['Rye flour', 'h2'],
      ['flour mill', 'term'],
    ])
  })

  it('uses no subheading or term that another page goes by', () => {
    const pages = [page('/a', [title('Flour guide'), h2('Rye flour'), h2('Flour storage')], ['flour mill']), page('/b', [title('Rye flour')]), page('/c', [title('Flour mill tours'), h2('Flour storage')])]
    expect(targetsOf(pages).find((t) => t.address.endsWith('/a'))!.phrases.map((x) => x.text)).toEqual(['Flour guide', 'flour mill'])
  })
})

describe('which words to link', () => {
  const starter = page('/starter/', [title('Sourdough starter')])
  const flour = page('/flour/', [title('Rye flour'), h2('Rye flour bread')])

  it('says where the words are, as the draft writes them, and where they came from', () => {
    const [s] = suggestLinks(targetsOf([flour]), [p('Nothing here.'), p('Buy RYE flours today.')]).suggestions
    expect(s).toMatchObject({ state: 'suggested', anchor: { block: 1, from: 4, to: 14, text: 'RYE flours' }, phrase: 'Rye flour', source: 'title', sources: ['title'] })
    expect(s!.shared.map((x) => x.term)).toEqual(['flour'])
  })

  it('takes the longest phrase even when a shorter one comes first', () => {
    expect(suggest([flour], p('Rye flour is dark. Try rye flour bread.'))).toEqual([['/flour/', 'suggested', 'rye flour bread']])
  })

  it('takes the first place a phrase is used', () => {
    expect(suggestLinks(targetsOf([flour]), [p('Rye flour.'), p('Rye flour.')]).suggestions[0]).toMatchObject({ anchor: { block: 0 } })
  })

  it('skips headings, and never the title even when headings are on', () => {
    const blocks: Block[] = [{ type: 'h1', text: 'Rye flour' }, { type: 'h2', text: 'Rye flour' }, { type: 'h3', text: 'Rye flour' }]
    const targets = targetsOf([flour])
    expect(suggestLinks(targets, blocks).suggestions[0]).toMatchObject({ state: 'no_anchor', phrase: 'Rye flour', source: 'title' })
    expect(suggestLinks(targets, blocks, [], { inHeadings: true }).suggestions[0]).toMatchObject({ state: 'suggested', anchor: { block: 1 } })
  })

  it('gives no words to two pages: two pages about one topic get one link between them', () => {
    const pages = [page('/rye/', [title('Rye flour'), h2('Flour and feeding')]), page('/rye-flour-guide/', [title('Rye flour')])]
    expect(suggest(pages, p('Rye flour is dark.'), p('Rye flour is dense.'))).toEqual([
      ['/rye/', 'suggested', 'Rye flour'],
      ['/rye-flour-guide/', 'no_anchor', null],
    ])
  })

  it('never puts one link over another: the next free place is used, or none', () => {
    const bread = page('/bread/', [title('Sourdough starter feed'), slug('sourdough starter flour')])
    const pages = [bread, starter]
    expect(suggest(pages, p('Mix sourdough starter flour well.'))).toEqual([
      ['/bread/', 'suggested', 'sourdough starter flour'],
      ['/starter/', 'no_anchor', 'Sourdough starter'],
    ])
    expect(suggestLinks(targetsOf(pages), [p('Mix sourdough starter flour well.'), p('A sourdough starter.')]).suggestions[1]).toMatchObject({ state: 'suggested', anchor: { block: 1 } })
  })

  it('never links words across a sentence or a block', () => {
    expect(suggest([flour], p('Use rye. Flour helps.'), p('Rye'), p('flour'))).toEqual([['/flour/', 'no_anchor', 'Rye flour']])
  })

  it('shows a dismissed page as dismissed and frees its words', () => {
    const pages = [page('/rye/', [title('Rye flour'), h2('Flour and feeding')]), page('/rye-flour-guide/', [title('Rye flour')])]
    const s = suggestLinks(targetsOf(pages), [p('Rye flour.')], [], { dismissed: ['http://bakery.example/rye'] }).suggestions
    expect(rows(s)).toEqual([['/rye/', 'dismissed'], ['/rye-flour-guide/', 'suggested', 'Rye flour']])
  })

  it('works with an empty draft and with no targets', () => {
    expect(suggest([flour])).toEqual([['/flour/', 'no_anchor', 'Rye flour']])
    expect(suggest([], p('Rye flour.'))).toEqual([])
  })
})

describe('a document', () => {
  const text = (t: string, ...marks: object[]) => ({ type: 'text', text: t, marks })
  const link = (href: string) => ({ type: 'link', attrs: { href } })
  const doc = (...content: object[]): PMNode => ({ type: 'doc', content: content as PMNode[] })
  const para = (...content: object[]) => ({ type: 'paragraph', content })
  const pages = [page('/flour/', [title('Rye flour')], [], { aliases: ['https://bakery.example/old-flour'] })]
  const run = (d: PMNode, options = {}) => suggestLinksFromDoc(targetsOf(pages), d, options).suggestions

  it('shows a page the draft links to as linked, however the address is written', () => {
    for (const href of ['/flour', '/flour/#types', 'https://www.bakery.example/flour/', 'http://bakery.example/flour?utm_source=x', '//BAKERY.example/flour', '/old-flour/']) {
      expect(run(doc(para(text('Rye flour. See '), text('this', link(href))))), href).toMatchObject([{ state: 'linked', anchor: { text: 'this' } }])
    }
    for (const href of ['/flours', 'https://other.example/flour/', 'mailto:rye@bakery.example', '#flour']) {
      expect(run(doc(para(text('Rye flour. See '), text('this', link(href))))), href).toMatchObject([{ state: 'suggested' }])
    }
  })

  it('reads a link in two styles as one', () => {
    expect(run(doc(para(text('our rye ', link('/flour')), text('flour', { type: 'bold' }, link('/flour')))))).toMatchObject([{ state: 'linked', anchor: { text: 'our rye flour', pieces: [{ path: [0, 0] }, { path: [0, 1] }] } }])
  })

  it('never suggests words inside a link, or words the draft links elsewhere', () => {
    expect(run(doc(para(text('best rye flour ever', link('https://other.example/')))))).toMatchObject([{ state: 'no_anchor' }])
    expect(run(doc(para(text('best rye flour ever', link('https://other.example/'))), para(text('Rye flour.'))))).toMatchObject([{ state: 'suggested', anchor: { block: 1 } }])
    expect(run(doc(para(text('Rye flour', link('https://other.example/'))), para(text('Rye flour.'))))).toMatchObject([{ state: 'no_anchor' }])
  })

  it('never suggests words in code, which takes no link', () => {
    expect(run(doc({ type: 'codeBlock', content: [{ type: 'text', text: 'rye flour' }] }, para(text('rye flour', { type: 'code' }))))).toMatchObject([{ state: 'no_anchor' }])
  })

  it('says which text nodes the words are in', () => {
    expect(run(doc(para(text('Buy '), text('rye', { type: 'bold' }), text(' flour now'))))).toMatchObject([
      { anchor: { text: 'rye flour', pieces: [{ path: [0, 1], from: 0, to: 3 }, { path: [0, 2], from: 0, to: 6 }] } },
    ])
  })

  it('leaves the draft’s own page out in every form of its address', () => {
    for (const own of ['https://www.bakery.example/flour/', 'http://bakery.example/flour', 'bakery.example/flour', 'HTTPS://BAKERY.EXAMPLE:443/flour/?utm_campaign=a#top', 'https://bakery.example/old-flour']) {
      expect(run(doc(para(text('Rye flour.'))), { own: [own] }), own).toEqual([])
      expect(targetsOf(pages, [own]), own).toEqual([])
    }
  })
})

describe('comparing addresses', () => {
  it('folds what does not change the page and keeps what might', () => {
    expect(addressKey('https://www.example.com/caf%C3%A9/')).toBe(addressKey('http://example.com/café'))
    expect(addressKey('https://example.com')).toBe('example.com/')
    expect(addressKey('/a/../b/')).toBe('/b')
    expect(addressKey('https://example.com/?p=1&gclid=x')).toBe('example.com/?p=1')
    expect(addressKey('https://example.com:8080/a')).toBe('example.com:8080/a')
    expect(addressKey('example.com:8080/a')).toBe('example.com:8080/a')
    expect(addressKey('https://example.com/A')).not.toBe(addressKey('https://example.com/a'))
    for (const none of ['', '#top', 'mailto:a@example.com', 'tel:123', 'javascript:void(0)', 'https://']) expect(addressKey(none), none).toBeNull()
  })
})

// Read as an SEO would in docs/decisions/0080: change a rule and this table shows what it does to a real-looking site.
describe('a made-up site of 30 pages', () => {
  const site = JSON.parse(readFileSync(fileURLToPath(new URL('./links-site.json', import.meta.url)), 'utf8')) as { brief: Brief; pages: SitePage[]; doc: PMNode }
  const { targets } = linkTargets(site.brief, site.pages)
  const result = suggestLinksFromDoc(targets, site.doc)

  it('suggests these links', () => {
    const at = (s: { address: string }) => new URL(s.address).pathname
    expect(result.suggestions.flatMap((s) => (s.state === 'suggested' ? [[at(s), s.anchor.text, s.source]] : []))).toEqual([
      ['/gutter-guards/', 'Gutter guards', 'slug'],
      ['/shop/diy-gutter-guard-kit/', 'DIY gutter guard kit', 'title'],
      ['/leaf-guard-vs-gutter-mesh/', 'plastic leaf guard', 'h2'],
      ['/areas/blue-mountains/', 'Blue Mountains', 'slug'],
      ['/areas/hills-district/', 'Hills District', 'slug'],
      ['/areas/north-shore/', 'North Shore', 'slug'],
      ['/blog/bushfire-ember-guards/', 'ember guards', 'search'],
      ['/gutter-cleaning/', 'gutter cleaning costs', 'search'],
      ['/gutter-replacement/', 'gutter replacement', 'h1'],
      ['/downpipes/', 'blocked downpipes', 'search'],
      ['/blog/working-at-heights/', 'working at heights', 'title'],
      ['/warranty/', 'workmanship warranty', 'title'],
      ['/blog/clean-rainwater-tanks/', 'rainwater tank', 'term'],
    ])
    expect(result.suggestions.filter((s) => s.state === 'linked').map(at)).toEqual(['/blog/how-to-clean-gutters/'])
  })

  it('still works with no Search Console figures', () => {
    const plain = site.pages.map((x) => ({
      ...x,
      profile: { ...x.profile, anchors: x.profile?.anchors?.map((a) => ({ text: a.text, sources: a.sources.filter((s) => s !== 'search') })).filter((a) => a.sources.length) },
    }))
    const without = suggestLinksFromDoc(linkTargets(site.brief, plain).targets, site.doc).suggestions
    expect(without.filter((s) => s.state === 'suggested').length).toBeGreaterThanOrEqual(12)
    expect(JSON.stringify(without)).not.toContain('"search"')
  })

  it('changes neither the content score nor the AI search advice', () => {
    const blocks = blocksFromDoc(site.doc)
    const before = JSON.stringify([score(site.brief, blocks), readiness(site.brief, blocks)])
    suggestLinksFromDoc(linkTargets(site.brief, site.pages).targets, site.doc)
    expect(JSON.stringify([score(site.brief, blocks), readiness(site.brief, blocks)])).toBe(before)
  })

  it('gives the same result from the command line', () => {
    const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url))
    const run = (request: object) => {
      const done = spawnSync(process.execPath, [cli], { input: JSON.stringify(request), encoding: 'utf8' })
      expect(done.status, done.stderr).toBe(0)
      return JSON.parse(done.stdout) as unknown
    }
    const plain = (x: unknown) => JSON.parse(JSON.stringify(x)) as unknown
    expect(run({ op: 'link_targets', brief: site.brief, pages: site.pages })).toEqual(plain({ scorer: result.scorer, targets }))
    expect(run({ op: 'suggest_links', targets, doc: site.doc })).toEqual(plain(result))
    const blocks = blocksFromDoc(site.doc)
    expect(run({ op: 'suggest_links', targets, blocks, options: { inHeadings: true } })).toEqual(plain(suggestLinks(targets, blocks, [], { inHeadings: true })))
  })
})

it('ranks a site of 10,000 pages and matches a draft against all of them', () => {
  const pages = Array.from({ length: 10_000 }, (_, i) => page(`/p${i}/`, [title(`Flour number ${i}`), h2('Storing flour')], [`flour mill ${i}`]))
  const targets = targetsOf(pages)
  expect(targets).toHaveLength(10_000)
  const s = suggestLinks(targets, [p('Compare flour number 9999 with flour mill 12.')]).suggestions.filter((x) => x.state === 'suggested')
  expect(rows(s)).toEqual([['/p12/', 'suggested', 'flour mill 12'], ['/p9999/', 'suggested', 'flour number 9999']])
}, 30_000)
