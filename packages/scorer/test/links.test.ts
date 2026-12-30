import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { addressKey, blocksFromDoc, linkTargets, readiness, score, suggestLinks, suggestLinksFromDoc, type Block, type Brief, type LinkSuggestion, type PageProfile, type PMNode, type SitePage } from '../src/index.ts'
import { hostName } from '../src/links/address.ts'
import { coreOf, partsOf, sameWords } from '../src/links/phrases.ts'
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

describe('details of the list', () => {
  it('settles equal terms by their id and adds weights to six places', () => {
    const tied: Brief = { ...brief, terms: ['c', 'a', 'b'].map((id) => ({ ...brief.terms[0]!, id, term: `${id}x`, variants: [`${id}x`], weight: 0.1 })) }
    const [t] = linkTargets(tied, [page('/x', [h2('ax and bx and cx')])]).targets
    expect(t!.shared.map((s) => s.id)).toEqual(['a', 'b', 'c'])
    expect(t!.relevance).toBe(0.3)
  })

  it('keeps every address of a page listed twice', () => {
    const twice = [page('/flour', [title('Flour')]), page('/flour/', [title('Flour')], [], { aliases: [`${SITE}/old`] })]
    expect(targetsOf(twice, [`${SITE}/old`])).toEqual([])
    expect(targetsOf([{ address: `${SITE}/flour`, profile: {}, aliases: [`${SITE}/old`] }, page('/flour/', [title('Flour')])], [`${SITE}/old`])).toEqual([])
    const link = { block: 0, from: 0, to: 4, address: '/old' }
    expect(rows(suggestLinks(targetsOf(twice), [p('This flour.')], [link]).suggestions)).toEqual([['/flour', 'linked', 'This']])
  })

  it('names a page with no title by its title phrase, or its H1', () => {
    expect(targetsOf([page('/a', [h1('Flour')], [], { title: '' }), page('/bb', [h1('Flour'), title('Rye flour')], [], { title: '' })]).map((t) => t.title)).toEqual(['Flour', 'Rye flour'])
  })
})

describe('the words a page can be linked by', () => {
  const phrases = (...args: Parameters<typeof page>) => targetsOf([page(...args)])[0]!.phrases.map((x) => [x.text, x.source])

  it('cuts a stored title or heading to the part that names the page', () => {
    const core = (text: string) => coreOf(text)?.text ?? null
    expect(core('Sourdough starter: what it costs')).toBe('Sourdough starter')
    expect(core('How to feed your sourdough starter')).toBe('feed your sourdough starter')
    expect(core('Rye Flour - 5 kg bag')).toBe('Rye Flour')
    expect(core('Rye Flour • Shop')).toBe('Rye Flour')
    expect(core('How much does rye flour cost?')).toBe('How much does rye flour cost')
    expect(core('How often should you feed a starter?')).toBeNull()
    expect(core('What is rye flour?')).toBe('rye flour')
    expect(core('rye flour near me')).toBe('rye flour')
    expect(core('Why is rye flour dense?')).toBe('Why is rye flour dense')
    expect(core('Single sign-on')).toBe('Single sign-on')
    expect(core('In-ground pools')).toBe('In-ground pools')
    expect(core('Of ground - pools')).toBe('ground')
    expect(core('24/7 emergency plumber')).toBe('emergency plumber')
    expect(core('Emergency Plumber 24/7')).toBe('Emergency Plumber')
    for (const cutNumber of ['10,000 litre tanks', '2.5 kW split system', '1/2 inch copper pipe', 'WCAG 2.2 checklist']) expect(core(cutNumber), cutNumber).toBeNull()
    for (const half of ['Veneers vs. Crowns: which?', 'Emergency plumber St. Albans', 'Meet Dr. Smith', 'Veneers, crowns and bridges', 'Veneers/crowns']) expect(core(half), half).toBeNull()
    expect(core('Gutter guards, fitted.')).toBe('Gutter guards')
    expect(core('Is it worth getting braces?')).toBe('worth getting braces')
    expect(core('it support melbourne')).toBe('it support melbourne')
    expect(core('IT SUPPORT SYDNEY')).toBe('IT SUPPORT SYDNEY')
    expect(partsOf('Shop | Case study: a bakery (2026)').map((x) => x.core?.text)).toEqual(['Shop', 'Case study', 'bakery', '2026'])
    expect(core('“Crème brûlée” for beginners')).toBe('Crème brûlée')
    expect(core('What is it?')).toBeNull()
    expect(core('One two three four five six seven')).toBeNull()
    expect(core('')).toBeNull()
  })

  it('keeps names that look like function words', () => {
    const core = (text: string) => coreOf(text)?.text ?? null
    expect(core('IT support')).toBe('IT support')
    expect(core('How to get a US visa')).toBe('get a US visa')
    expect(core('Vitamin A')).toBe('Vitamin A')
    expect(core('Gutter cleaning WA')).toBe('Gutter cleaning WA')
    expect(core('HOW TO FEED IT')).toBe('FEED')
    expect(core('About us')).toBeNull()
    expect(core('How to hire a "good" baker')).toBe('hire')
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

  it('takes the page’s name from its H1 and address too, but not from a bare number', () => {
    expect(phrases('/x', [title('Flour'), h1('Baking guide'), slug('loaf tins')], ['baking stone', 'tins']).map((x) => x[0])).toContain('baking stone')
    expect(phrases('/x', [title('Flour'), slug('loaf tins')], ['cake tins']).map((x) => x[0])).toContain('cake tins')
    expect(phrases('/x', [title('Flour in 2026')], ['2026 calendar']).map((x) => x[0])).not.toContain('2026 calendar')
  })

  it('adds up the impressions of searches it reads the same, and still owns a phrase it has twice', () => {
    const [t] = targetsOf([page('/x', [title('Flour guide'), h2('Rye flour: types'), h2('Rye flour'), { text: 'flour price', sources: ['search'], impressions: 5 }, { text: 'the flour price', sources: ['search'], impressions: 7 }])])
    expect(t!.phrases.find((x) => x.text === 'flour price')!.impressions).toBe(12)
    expect(t!.phrases.map((x) => x.text)).toContain('Rye flour')
  })

  it('uses no search that is another page’s own name, but shares other searches', () => {
    const pages = [page('/', [title('Flour and feed'), search('rye flour'), search('flour prices')]), page('/rye', [title('Rye flour'), search('flour prices')])]
    expect(targetsOf(pages).map((t) => t.phrases.map((x) => x.text))).toEqual([['Flour and feed', 'flour prices'], ['Rye flour', 'flour prices']])
  })

  it('gives a page the words that are its whole name, before a page for one kind or place', () => {
    const kinds = ['Bondi', 'Manly'].map((place) => page(`/rye-flour-${place.toLowerCase()}/`, [from('title', 'slug')(`Rye flour - ${place}`), h2('Sourdough starter'), search('rye flour')]))
    const main = page('/services/rye-flour/', [from('title', 'slug')('Rye flour')])
    expect(suggest([...kinds, main], p('We sell rye flour.')).filter((r) => r[1] === 'suggested')).toEqual([['/services/rye-flour/', 'suggested', 'rye flour']])
  })

  it('does not name a page by a start whose topic comes later', () => {
    for (const name of ['Save money: mill rye flour', 'Worth the money? Our flour review', 'Part 1: flour']) expect(targetsOf([page('/a', [title(name)])])[0]!.phrases, name).toEqual([])
    expect(targetsOf([page('/a', [title('Working at heights: a guide'), h2('Flour')])])[0]!.phrases.map((x) => x.text)).toEqual(['Working at heights'])
  })

  it('does not take generic words for what a page is about', () => {
    expect(targetsOf([page('/a', [title('Rye flour cost guide'), h2('Average cost'), h2('How much do they cost?')])])[0]!.phrases.map((x) => x.text)).toEqual(['Rye flour cost guide'])
    expect(targetsOf([page('/a', [title('The 7 best flour mills'), h2('Best overall'), h2('Best budget mills')])])[0]!.phrases.map((x) => x.text)).toEqual(['7 best flour mills', 'Best budget mills'])
  })

  it('leaves another page’s name with a place added to that page, not the home page', () => {
    const home = page('/', [title('Miller Newtown'), h2('Rye flour in Newtown'), search('rye flour newtown'), search('flour newtown')])
    for (const name of ['Rye flour', 'Rye flour Newtown']) {
      const got = suggest([home, page('/rye', [title(name), search('rye flour newtown'), h2('Rye flour in Newtown')])], p('We sell rye flour in Newtown.'))
      expect(got.find((r) => r[0] === '/')!.slice(0, 2), name).toEqual(['/', 'no_anchor'])
      if (name === 'Rye flour') expect(got.find((r) => r[0] === '/rye')).toEqual(['/rye', 'suggested', 'rye flour'])
    }
    const abroad = { ...home, address: `${SITE}/en-au/` }
    expect(targetsOf([abroad, page('/en-au/rye', [title('Rye flour')])]).find((t) => t.address === abroad.address)!.phrases.map((x) => x.text)).toEqual(['Miller Newtown', 'flour newtown'])
    // The home page keeps a search no other page is named by.
    expect(targetsOf([home])[0]!.phrases.map((x) => x.text)).toContain('flour newtown')
  })

  it('does not take a title’s tagline for the page’s name', () => {
    expect(targetsOf([page('/a', [title('How to mill rye flour: 5 easy ways')], ['5 easy ways', 'rye mill'])])[0]!.phrases.map((x) => x.text)).toEqual(['mill rye flour', 'rye mill'])
  })

  it('leaves words that start another page’s name to that page', () => {
    const phrases = (pages: SitePage[]) => Object.fromEntries(targetsOf(pages).map((t) => [t.address.slice(SITE.length), t.phrases.map((x) => x.text)]))
    const mill = page('/rye-flour-sydney/', [title('Rye Flour Sydney'), search('rye flour')])
    // The home page has it as a subheading and a search, which its own name does not back up.
    expect(phrases([page('/', [title('Flour mill Newtown'), h2('Rye flour'), search('rye flour')]), mill])).toEqual({ '/': ['Flour mill Newtown'], '/rye-flour-sydney/': ['Rye Flour Sydney', 'rye flour'] })
    // A title that lists services gives each to the page of its own, however the list is written.
    for (const list of ['Rye Flour, Feeding & Sourdough Starter in Sydney', 'Rye Flour | Feeding | Sourdough Starter']) {
      expect(phrases([page('/', [title(list), h2('Rye flour')]), mill])).toEqual({ '/': [], '/rye-flour-sydney/': ['Rye Flour Sydney', 'rye flour'] })
      expect(phrases([page('/', [title(list)])])).toEqual({ '/': ['Rye Flour'] })
    }
    // A name too long to link by is still the page's name.
    const long = page('/long', [title('Rye flour milling and storage in greater western Sydney')])
    expect(phrases([page('/', [title('Flour mill Newtown'), search('rye flour milling')]), long])).toEqual({ '/': ['Flour mill Newtown'], '/long': [] })
    expect(phrases([{ ...long, profile: { anchors: [...long.profile!.anchors!, search('rye flour')] } }, mill])['/long']).toEqual(['rye flour'])
    // So is one with a word in front.
    const pro = page('/pro', [title('Professional rye flour milling'), search('rye flour milling')])
    expect(suggest([page('/', [title('Flour mill Newtown'), h2('Rye flour milling'), search('rye flour milling'), search('sourdough starter')]), pro], p('Rye flour milling is slow.')).filter((r) => r[1] === 'suggested')).toEqual([['/pro', 'suggested', 'Rye flour milling']])
    // A page with the words in its own name keeps them.
    expect(phrases([page('/a', [title('Organic rye flour'), search('rye flour')]), mill])['/a']).toEqual(['Organic rye flour', 'rye flour'])
  })

  it('uses no search for the business’s own name, however its titles are written', () => {
    const at = (path: string, anchors: PageProfile['anchors']) => ({ ...page(path, anchors), address: `https://www.acme-millers.com.au${path}` })
    const phrases = (pages: SitePage[]) => targetsOf(pages).map((t) => t.phrases.map((x) => x.text))
    // The site index has taken the name off the ends of the titles, so only the address has it.
    expect(phrases([at('/', [title('Flour in Sydney'), search('acme millers sydney')]), at('/rye/', [title('Rye flour'), search('acme millers sydney'), search('dark flour')])])).toEqual([
      ['Flour in Sydney'],
      ['Rye flour', 'dark flour'],
    ])
    // The address adds a place to the name.
    expect(phrases([{ ...page('/rye', [title('Rye flour'), search('acme flour')]), address: 'https://acmefloursydney.example/rye' }])).toEqual([['Rye flour']])
    // A name that starts with "The", or has "&" in it. A search that only starts like the address is not for the name.
    const on = (host: string, ...searches: string[]) => phrases([{ ...page('/rye', [title('Rye flour'), ...searches.map(search)]), address: `https://${host}/rye` }])
    expect(on('theflourguys.example', 'the flour guys', 'the flour guys sydney')).toEqual([['Rye flour']])
    expect(on('smithandsonsflour.example', 'smith & sons flour')).toEqual([['Rye flour']])
    expect(on('darkflourheroes.example', 'dark flour storage')).toEqual([['dark flour storage', 'Rye flour']])
    // The name starts every title, at an address without it.
    expect(phrases([page('/', [title('Acme Millers | Flour in Sydney'), search('acme millers')]), page('/rye/', [title('Acme Millers | Rye flour'), search('acme millers'), search('acme millers rye')])])).toEqual([
      ['Flour in Sydney'],
      ['acme millers rye', 'Rye flour'],
    ])
    // A site named after what the brief is about keeps those searches, and a search needs a word of the page's or the brief's.
    expect(phrases([{ ...page('/a', [title('Feeding it'), search('sourdough starter'), search('sourdough starter jars'), search('opening hours')]), address: 'https://sourdoughstarter.example/a' }])).toEqual([['sourdough starter jars', 'sourdough starter', 'Feeding']])
  })

  it('keeps a first or last word the phrase means something else without', () => {
    const cores = (...texts: string[]) => texts.map((t) => coreOf(t)?.text ?? null)
    expect(cores('in ground pools', 'what is on page seo', 'at home teeth whitening', 'a b testing', 'what is a b testing', 'a guide to rye')).toEqual(['in ground pools', 'on page seo', 'at home teeth whitening', 'a b testing', 'a b testing', 'guide to rye'])
    expect(cores('Online Check In', 'single sign on', 'How to sign in')).toEqual(['Online Check In', 'single sign on', 'sign in'])
    expect(cores('Are gutter guards worth it?', 'gutter guards worth it', 'what is sourdough bread made of', 'How to feed it')).toEqual(['gutter guards worth it', 'gutter guards worth it', 'sourdough bread made of', 'feed'])
    const mill = [page('/a', [title('In-ground flour mills Sydney'), slug('in ground flour mills')])]
    expect(suggest(mill, p('Above ground flour mills are cheap.'), p('In ground flour mills last.'))).toEqual([['/a', 'suggested', 'In ground flour mills']])
  })

  it('does not name a page by a vague question or by half its name', () => {
    const phrases = (pages: SitePage[]) => targetsOf(pages).map((t) => t.phrases.map((x) => x.text))
    expect(phrases([page('/a', [title('Which is better: rye or white flour?'), slug('rye or white flour')])])).toEqual([['rye or white flour']])
    expect(phrases([
      page('/a', [from('title', 'h1', 'slug')('Proving basket: flour brown')]),
      page('/b', [from('title', 'slug')('Proving basket - flour white')]),
    ])).toEqual([['Proving basket flour brown'], ['Proving basket flour white']])
  })

  it('reads an address or search kept as one phrase with a title whole', () => {
    const [t] = targetsOf([page('/a', [{ ...from('title', 'slug', 'search')('Rye flour | Sydney'), impressions: 40 }])])
    expect(t!.phrases).toEqual([
      { text: 'Rye flour Sydney', source: 'search', sources: ['search', 'slug'], impressions: 40 },
      { text: 'Rye flour', source: 'title', sources: ['title'] },
    ])
    expect(suggest([page('/a', [from('title', 'slug')('Rye vs. spelt flour')])], p('Compare rye vs spelt flour.'))).toEqual([['/a', 'suggested', 'rye vs spelt flour']])
  })

  it('never names a page from the middle of a size', () => {
    expect(targetsOf([page('/a', [title('26 cm rye flour sieve')], ['cm rye flour sieve', 'rye sieve'])])[0]!.phrases.map((x) => x.text)).toEqual(['26 cm rye flour sieve', 'rye sieve'])
  })

  it('never links a stock page name an ordinary sentence would say', () => {
    for (const name of ['Get started', 'What we do', 'Who we are', 'How it works', 'Let’s talk', 'In the news', 'Before and After', 'New In', 'On Sale', 'What’s new', 'What’s On', 'Check In', 'Before You Go', 'What We Offer', 'Page 2', 'Step 1']) expect(targetsOf([page('/a', [title(name), h2('Flour')])])[0]!.phrases, name).toEqual([])
  })

  it('takes a label several pages start with off, wherever it stands, unless the brief is about it', () => {
    const list = (...titles: string[]) => Object.fromEntries(targetsOf(titles.map((x, i) => page(`/${i}`, [title(x)]))).map((t) => [t.title, t.phrases.map((x) => x.text)]))
    expect(list('Flour Shed | Rye flour', 'Flour Shed: Spelt flour', 'About')).toEqual({ 'Flour Shed | Rye flour': ['Rye flour'], 'Flour Shed: Spelt flour': ['Spelt flour'] })
    expect(list('Flour mills: pros and cons', 'Flour mills: colours')).toEqual({ 'Flour mills: pros and cons': [], 'Flour mills: colours': [] })
    expect(list('24/7 flour delivery', '24/7 feed delivery')).toEqual({ '24/7 flour delivery': ['flour delivery'], '24/7 feed delivery': ['feed delivery'] })
    expect(list('Case study: rye flour', 'Flour case', 'Case studies')).toEqual({ 'Case study: rye flour': ['rye flour'], 'Flour case': ['Flour case'] })
    // One page only: nothing says it is a label.
    expect(list('Flour Shed | Rye flour', 'About')).toEqual({ 'Flour Shed | Rye flour': ['Flour Shed'] })
    expect(list('Sourdough starter - Bondi', 'Sourdough starter - Manly')).toEqual({ 'Sourdough starter - Bondi': ['Sourdough starter'], 'Sourdough starter - Manly': ['Sourdough starter'] })
  })

  it('does not name a page by an H1 many pages have when its title says more', () => {
    const pages = [page('/a', [title('Rye flour'), h1('The Flour Shed')]), page('/b', [title('Spelt flour'), h1('The Flour Shed')]), page('/c', [h1('The Flour Shed')])]
    expect(targetsOf(pages).map((t) => t.phrases.map((x) => x.text))).toEqual([['Rye flour'], ['Spelt flour'], ['Flour Shed']])
  })

  it('leaves an H1 that is also the start of the titles to the home page', () => {
    const shed = h1('Flour Shed')
    const pages = [page('/', [title('Flour Shed | Home'), shed]), page('/a', [title('Flour Shed | Rye flour'), shed]), page('/b', [title('Flour Shed | About us'), shed])]
    expect(Object.fromEntries(targetsOf(pages).map((t) => [t.address.slice(SITE.length), t.phrases.map((x) => x.text)]))).toEqual({ '/': ['Flour Shed'], '/a': ['Rye flour'], '/b': [] })
  })

  it('uses no subheading or term that another page goes by', () => {
    const pages = [page('/a', [title('Flour guide'), h2('Rye flour'), h2('Flour storage')], ['flour mill']), page('/b', [title('Rye flour')]), page('/c', [title('Old mill tours'), h2('Flour storage')])]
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

  it('does not take "it supports" for "IT support"', () => {
    expect(sameWords('IT support', 'it supports')).toBe(false)
    expect(sameWords('IT support', 'IT supports')).toBe(true)
    expect(sameWords('it support', 'it supports')).toBe(false)
    expect(sameWords('it support', 'IT support')).toBe(true)
    expect(sameWords('IT SUPPORT', 'it supports')).toBe(false)
    expect(sameWords('Gutter cleaning WA', 'gutter cleaning was')).toBe(false)
    expect(sameWords('gutter cleaning wa', 'gutter cleaning was')).toBe(false)
    expect(sameWords('Vitamin A', 'vitamin a')).toBe(false)
    expect(sameWords('Buy A Car', 'buy a car')).toBe(true)
    expect(sameWords('DIY kit', 'diy kits')).toBe(true)
    expect(sameWords('ATM hire', 'ATMs hire')).toBe(true)
    expect(sameWords('RYE FLOUR', 'rye flours')).toBe(true)
    const it_ = page('/it/', [title('IT flour')])
    expect(suggestLinks(targetsOf([it_]), [p('Mix it. Is it flour?'), p('Our IT flour.')]).suggestions).toMatchObject([{ state: 'suggested', anchor: { block: 1, text: 'IT flour' } }])
  })

  it('tells C, C# and C++ apart', () => {
    expect(sameWords('C# tutorial', 'C# tutorials')).toBe(true)
    expect(sameWords('C# tutorial', 'C tutorial')).toBe(false)
    expect(sameWords('C developers', 'C++ developers')).toBe(false)
    expect(sameWords('salt + pepper', 'salt pepper')).toBe(true)
  })

  it('does not take "its" for "it" inside a phrase', () => {
    expect(sameWords('managed it services', 'managed its services')).toBe(false)
    expect(sameWords('managed it services', 'managed IT services')).toBe(true)
    expect(sameWords('gutter guards worth it', 'gutter guards worth it')).toBe(true)
  })

  it('takes phrases of one length and source in the page’s order, not the draft’s', () => {
    const pages = [page('/x/', [title('Flour'), h2('Rye flour'), h2('Spelt flour')])]
    expect(suggest(pages, p('Spelt flour is light. Rye flour is dark.'))).toEqual([['/x/', 'suggested', 'Rye flour']])
  })

  it('counts words the writer linked with a word before them as used', () => {
    const link = { block: 0, from: 0, to: 13, address: 'https://other.example/' }
    expect(rows(suggestLinks(targetsOf([flour]), [p('Our rye flour.'), p('Rye flour.')], [link]).suggestions)).toEqual([['/flour/', 'no_anchor', null]])
  })

  it('never links half of another page’s name', () => {
    const pages = [page('/rye', [title('Rye flour'), h2('Sourdough starter')]), page('/bread', [title('Rye flour bread')])]
    expect(suggest(pages, p('Rye flour bread keeps well. Most rye flour is dark.'))).toEqual([['/rye', 'suggested', 'rye flour'], ['/bread', 'suggested', 'Rye flour bread']])
    expect(suggest(pages, p('Rye flour bread keeps well.'))).toEqual([['/rye', 'no_anchor', 'rye flour'], ['/bread', 'suggested', 'Rye flour bread']])
  })

  it('splits another page’s name only when nowhere else is free', () => {
    const pages = [page('/', [title('Flour in Newtown'), h2('Sourdough starter')]), page('/rye', [title('Rye flour')])]
    expect(suggest(pages, p('Buy rye flour in Newtown today. Any flour in Newtown will do.'))).toEqual([['/', 'suggested', 'flour in Newtown'], ['/rye', 'suggested', 'rye flour']])
    expect(suggest(pages, p('Buy rye flour in Newtown today.'))).toEqual([['/', 'suggested', 'flour in Newtown'], ['/rye', 'no_anchor', 'rye flour']])
  })

  it('does not let one page use up a place it could not take itself', () => {
    const pages = [page('/a', [title('Rye flour rye flour bread'), h1('Rye flour bread'), search('rye flour')]), page('/bb', [title('Rye flour rolls'), search('rye flour')])]
    const blocks = [p('Rye flour rolls here. Good rye flour rolls.')]
    const links = [{ block: 0, from: 0, to: 15, address: 'https://other.example/' }]
    const row = (list: SitePage[]) => rows(suggestLinks(targetsOf(list), blocks, links).suggestions).find((r) => r[0] === '/bb')
    expect(row(pages)).toEqual(['/bb', 'suggested', 'rye flour'])
    expect(row(pages)).toEqual(row(pages.slice(1)))
  })

  it('takes the first place a phrase is used', () => {
    expect(suggestLinks(targetsOf([flour]), [p('Rye flour.'), p('Rye flour.')]).suggestions[0]).toMatchObject({ anchor: { block: 0 } })
  })

  it('skips headings, and never the title even when headings are on', () => {
    const blocks: Block[] = [{ type: 'h1', text: 'Rye flour' }, { type: 'h2', text: 'Rye flour' }, { type: 'h3', text: 'Rye flour' }]
    const targets = targetsOf([flour])
    expect(suggestLinks(targets, blocks).suggestions[0]).toMatchObject({ state: 'no_anchor', phrase: 'rye flour', source: 'title' })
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
      ['/starter/', 'no_anchor', 'sourdough starter'],
    ])
    expect(suggestLinks(targetsOf(pages), [p('Mix sourdough starter flour well.'), p('A sourdough starter.')]).suggestions[1]).toMatchObject({ state: 'suggested', anchor: { block: 1 } })
  })

  it('never links half of a hyphenated word', () => {
    const mill = page('/x/', [title('Flour'), slug('home flour mills')])
    expect(suggest([mill], p('Our at-home flour mills and home flour mills-to-go.'))).toMatchObject([['/x/', 'suggested', 'flour']])
    expect(suggest([mill], p('Our at-home flour mills. Buy home flour mills - today.'))).toEqual([['/x/', 'suggested', 'home flour mills']])
    expect(suggest([flour], p('Buy rye-flour.'))).toEqual([['/flour/', 'suggested', 'rye-flour']])
  })

  it('never links part of a number, an address typed as text, or both sides of a dash', () => {
    const bag = page('/x/', [title('500 gram rye flour'), h1('Rye flour size 10')])
    const state = (text: string) => suggest([bag], p(text))[0]!.slice(1)
    expect(state('Buy 2,500 gram rye flour.')).toEqual(['no_anchor', '500 gram rye flour'])
    expect(state('Buy 500 gram rye flour.')).toEqual(['suggested', '500 gram rye flour'])
    expect(state('Buy rye flour size 10.5 today')).toEqual(['no_anchor', '500 gram rye flour'])
    expect(state('Buy rye flour size 10.')).toEqual(['suggested', 'rye flour size 10'])
    const only = (text: string) => suggest([flour], p(text))[0]!.slice(1)
    for (const typed of ['See shop.example/rye-flour today', 'See https://shop.example/a/rye-flour', 'www.shop.example/rye-flour', 'rye-flour.example has it', 'Buy rye - flour is extra']) expect(only(typed), typed).toEqual(['no_anchor', 'rye flour'])
    expect(only('Buy rye flour/spelt flour.')).toEqual(['suggested', 'rye flour'])
  })

  it('never links into the start of an address', () => {
    const pages = [page('/a', [title('Email flour support')])]
    expect(suggest(pages, p('Stuck? Email flour support@bakery.example any time.'))).toEqual([['/a', 'no_anchor', 'email flour support']])
    const [s] = suggestLinks(targetsOf(pages), [p('Email flour support@bakery.example. Our email flour support is quick.')]).suggestions
    expect(s).toMatchObject({ state: 'suggested', anchor: { from: 40, text: 'email flour support' } })
  })

  it('reads a typed double hyphen as a dash', () => {
    const pages = [page('/a', [title('Rye flour')])]
    expect(suggest(pages, p('Buy rye flour--it lasts.'))).toEqual([['/a', 'suggested', 'rye flour']])
    expect(suggest(pages, p('We like rye -- flour is flour.'))).toEqual([['/a', 'no_anchor', 'rye flour']])
  })

  it('never links words across a sentence or a block', () => {
    expect(suggest([flour], p('Use rye. Flour helps.'), p('Rye'), p('flour'))).toEqual([['/flour/', 'no_anchor', 'rye flour']])
  })

  it('shows a dismissed page as dismissed and frees its words', () => {
    const pages = [page('/rye/', [title('Rye flour'), h2('Flour and feeding')]), page('/rye-flour-guide/', [title('Rye flour')])]
    const s = suggestLinks(targetsOf(pages), [p('Rye flour.')], [], { dismissed: ['http://bakery.example/rye'] }).suggestions
    expect(rows(s)).toEqual([['/rye/', 'dismissed'], ['/rye-flour-guide/', 'suggested', 'Rye flour']])
  })

  it('has a place for the words it said to write once the draft has them, to be checked', () => {
    const pages = [page('/a', [title('Rye Flour Storage for Home Bakers and Schools')])]
    expect(suggest(pages, p('Nothing.'))).toEqual([['/a', 'no_anchor', 'rye flour storage']])
    const targets = targetsOf(pages)
    const { suggestions, closest } = suggestLinks(targets, [p('Rye flour storage matters. Plan your rye flour storage.')])
    expect(suggestions[0]).toMatchObject({ state: 'close', term: 'rye flour storage', source: 'title', anchor: { block: 0, from: 0 } })
    expect(suggestions[0]!.state === 'close' && closest[suggestions[0]!.termId]!.map((x) => x.from)).toEqual([0, 37])
    // Not while the only ones are linked elsewhere.
    const link = { block: 0, from: 0, to: 17, address: 'https://other.example/' }
    expect(rows(suggestLinks(targets, [p('Rye flour storage.')], [link]).suggestions)).toEqual([['/a', 'no_anchor', null]])
  })

  it('takes the words it said to write before a shorter term inside them', () => {
    const about = (keyword: string) => ({ ...brief, keyword, terms: [{ ...brief.terms[0]!, id: 't', term: 'rye flour', variants: ['rye flour'] }] })
    const on = (title_: string, text: string, keyword = 'bread') => suggestLinks(linkTargets(about(keyword), [page('/a', [title(title_)])]).targets, [p(text)]).suggestions[0]
    expect(on('Rye Flour Storage for Home Bakers and Schools', 'Rye flour storage matters.')).toMatchObject({ state: 'close', term: 'rye flour storage' })
    expect(on('Rye Flour for People Who Bake Bread Every Single Day', 'Rye flour matters.')).toMatchObject({ state: 'close', termId: 't' })
    expect(on('Rye Flour for People Who Bake Bread Every Single Day', 'Nothing.')).toMatchObject({ state: 'no_anchor', phrase: 'rye flour' })
    // The brief's own keyword is what the draft itself should be found for.
    expect(on('Rye Flour for People Who Bake Bread Every Single Day', 'Nothing.', 'rye flour')).toMatchObject({ state: 'no_anchor', phrase: null })
  })

  it('never says to write what another page can be linked by, which would take the place', () => {
    const jars = (name: string) => page('/jars', [title(name)])
    const other = (source: 'h2' | 'search' | 'term') => page('/other', [title('Loaf Tins and Rye Flour for Home Bakers'), { text: 'Rye flour', sources: [source] }])
    for (const source of ['h2', 'search', 'term'] as const) {
      for (const name of ['Cheap Rye Flour for Farms', 'Rye Flour for Farms and Stables']) {
        const row = suggest([jars(name), other(source)], p('Nothing.')).find(([address]) => address === '/jars')
        expect(row).toEqual(['/jars', 'no_anchor', null])
      }
    }
    // Nor what several others can be linked by, until none of them wants it.
    const search = (path: string, name: string) => page(path, [title(name), { text: 'Rye flour', sources: ['search'] }])
    const three = targetsOf([jars('Cheap Rye Flour for Farms'), search('/one', 'Loaf Tins and Rye Flour for Homes'), search('/two', 'Loaf Tins and Rye Flour for Shops')])
    const at = (path: string) => three.find((t) => t.address.endsWith(path))!.address
    const words = (dismissed: string[]) => suggestLinks(three, [p('Nothing.')], [], { dismissed }).suggestions.find((s) => s.address === at('/jars'))
    expect(words([])).toMatchObject({ phrase: null })
    expect(words([at('/one')])).toMatchObject({ phrase: null })
    expect(words([at('/one'), at('/two')])).toMatchObject({ phrase: 'cheap rye flour' })
    // Not one that is linked or turned down already: it takes no more words.
    const targets = targetsOf([jars('Cheap Rye Flour for Farms'), other('h2')])
    const address = targets.find((t) => t.address.endsWith('/other'))!.address
    const jarsRow = (text: string, links: { block: number; from: number; to: number; address: string }[], dismissed: string[]) => suggestLinks(targets, [p(text)], links, { dismissed }).suggestions.find((s) => s.address.endsWith('/jars'))
    for (const [links, dismissed] of [[[{ block: 0, from: 0, to: 4, address }], []], [[], [address]]] as const) {
      expect(jarsRow('Here is nothing.', [...links], [...dismissed])).toMatchObject({ state: 'no_anchor', phrase: 'cheap rye flour' })
      expect(jarsRow('Here is cheap rye flour.', [...links], [...dismissed])).toMatchObject({ state: 'close', anchor: { text: 'cheap rye flour' } })
    }
    expect(suggest([jars('Cheap Rye Flour for Farms')], p('Nothing.'))).toEqual([['/jars', 'no_anchor', 'cheap rye flour']])
  })

  it('never says to write what another page is called', () => {
    const pages = [page('/a', [title('Rye Flour Storage and Oven Heating Times')]), page('/b', [title('Rye flour storage')])]
    expect(suggest(pages, p('Nothing.')).find((r) => r[0] === '/a')).toEqual(['/a', 'no_anchor', null])
  })

  it('leaves the name another page has before a colon to that page', () => {
    const pages = [page('/a', [title('Rye Flour Storage and Oven Heating Times')]), page('/b', [title('Rye Flour Storage: Costs and Times')])]
    expect(Object.fromEntries(suggest(pages, p('Nothing.')).map((r) => [r[0], r[2]]))).toEqual({ '/a': null, '/b': null })
  })

  it('never says to write words with another page’s name in them, which that page would take', () => {
    const pages = [page('/a', [title('Best Rye Flour for Big Families')]), page('/b', [title('Rye flour')])]
    expect(suggest(pages, p('Nothing.')).find((r) => r[0] === '/a')).toEqual(['/a', 'no_anchor', null])
  })

  it('takes the part of a title the brief is about, or the main heading when the title has none', () => {
    expect(suggest([page('/a', [title('Choosing the Right Loaf Tins and Rye Flour Jars')])], p('Nothing.'))).toEqual([['/a', 'no_anchor', 'rye flour jars']])
    // Half of a title is no name for it when the brief is about the other half.
    expect(suggest([page('/a', [title('Save Money With Stoneground Rye Flour')])], p('Nothing.'))).toEqual([['/a', 'no_anchor', null]])
    expect(suggest([page('/a', [title('Why Does Rye Flour Go Stale'), h1('Keeping rye flour fresh')])], p('Nothing.'))).toEqual([['/a', 'no_anchor', 'keeping rye flour fresh']])
    expect(suggest([page('/a', [title('Why Does Rye Flour Go Stale'), search('stale rye flour jar oven')])], p('Nothing.'))).toEqual([['/a', 'no_anchor', null]])
  })

  it('offers wording from the title, never a search, subheading or term, and never the same for two pages', () => {
    const long = page('/x/', [title('Rye flour'), search('best stoneground rye flour')])
    const same = page('/longer/', [title('Rye flour')])
    const weak = page('/weakest/', [title('Loaves'), h2('Flour for loaves')])
    expect(suggest([long, same, weak], p('Nothing.'))).toEqual([['/x/', 'no_anchor', 'rye flour'], ['/longer/', 'no_anchor', null], ['/weakest/', 'no_anchor', null]])
  })

  it('takes an accent written as its own character with its letter', () => {
    const s = suggestLinks(targetsOf([page('/a/', [title('Flour rosé')])]), [p('Try flour rose\u0301 now')]).suggestions
    expect(s).toMatchObject([{ anchor: { from: 4, to: 15, text: 'flour rose\u0301' } }])
  })

  it('works with an empty draft and with no targets', () => {
    expect(suggest([flour])).toEqual([['/flour/', 'no_anchor', 'rye flour']])
    expect(suggest([], p('Rye flour.'))).toEqual([])
  })
})

describe('every place a link could go', () => {
  it('lists each place for the page’s own words in reading order, and keeps the best as the anchor', () => {
    const flour = page('/flour/', [title('Rye flour'), h2('Rye flour bread')])
    const [s] = suggestLinks(targetsOf([flour]), [p('Rye flour is dark.'), p('Try rye flour bread, or more rye flour.')]).suggestions
    expect(s?.state === 'suggested' && [s.anchor.text, s.places.map((x) => [x.block, x.text, x.phrase, x.source])]).toEqual([
      'rye flour bread',
      [[0, 'Rye flour', 'Rye flour', 'title'], [1, 'rye flour bread', 'Rye flour bread', 'h2'], [1, 'rye flour', 'Rye flour', 'title']],
    ])
  })

  it('leaves out places in a link, a heading or another page’s pick', () => {
    const pages = [page('/a', [title('Rye flour'), search('dark flour')]), page('/b', [title('Spelt flour'), search('dark flour')]), page('/c', [title('Our favourite flour')])]
    const blocks: Block[] = [p('Rye flour and rye flour.'), { type: 'h2', text: 'Rye flour' }, p('Dark flour. Spelt flour. Dark flour.')]
    const got = suggestLinks(targetsOf(pages), blocks, [{ block: 0, from: 0, to: 4, address: 'https://elsewhere.example' }]).suggestions
    expect(got.map((s) => 'places' in s && s.places.map((x) => `${x.block}:${x.from} ${x.text}`))).toEqual([['0:14 rye flour', '2:0 Dark flour', '2:25 Dark flour'], ['2:0 Dark flour', '2:12 Spelt flour', '2:25 Dark flour'], false])
  })

  it('lists no place that is another page’s pick, nor its words anywhere', () => {
    const pages = [page('/a', [title('Rye flour')], ['dark flour']), page('/b', [title('Spelt flour'), search('dark flour')])]
    const got = suggestLinks(targetsOf([{ ...pages[0]!, keyword: { text: 'dark flour' } }, pages[1]!]), [p('Dark flour. Spelt flour. Dark flour.')]).suggestions
    expect(got.map((s) => [s.address.slice(SITE.length), 'places' in s && s.places.map((x) => x.text)])).toEqual([['/a', ['Dark flour', 'Dark flour']], ['/b', ['Spelt flour']]])
  })

  it('gives each place its text nodes', () => {
    const doc = { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Rye flour, rye ' }, { type: 'text', text: 'flour', marks: [{ type: 'bold' }] }] }] } as unknown as PMNode
    const [s] = suggestLinksFromDoc(targetsOf([page('/a', [title('Rye flour')])]), doc).suggestions
    expect(s?.state === 'suggested' && s.places.map((x) => x.pieces!.length)).toEqual([1, 2])
  })
})

describe('the closest words', () => {
  const term = (id: string, variants: string[], weight = 1) => ({ ...brief.terms[0]!, id, term: variants[0]!, variants, weight })
  const wide: Brief = { ...brief, keyword: 'bread at home', terms: [term('rye-flour', ['rye flour', 'flour made of rye'], 3), term('flour', ['flour'], 2), term('home', ['bread at home'], 2), term('mill', ['stone mill'])] }
  const at = (pages: SitePage[], blocks: Block[], links: Parameters<typeof suggestLinks>[2] = []) => suggestLinks(linkTargets(wide, pages).targets, blocks, links).suggestions
  const milling = page('/milling/', [title('Seven steps for milling rye flour with a stone mill today')])

  it('offers a term of the brief that the page’s title has, marked as close', () => {
    const { suggestions, closest } = suggestLinks(linkTargets(wide, [milling]).targets, [p('Buy Rye flours. Flour made of rye keeps.')])
    const [s] = suggestions
    expect(s).toMatchObject({ state: 'close', term: 'rye flour', termId: 'rye-flour', anchor: { block: 0, from: 4, to: 14, text: 'Rye flours' } })
    expect(closest['rye-flour']!.map((x) => [x.text, x.phrase, x.source])).toEqual([['Rye flours', 'rye flour', null], ['Flour made of rye', 'rye flour', null]])
  })

  it('takes the page’s own words over a term', () => {
    expect(at([page('/a', [title('Dark rye flour')])], [p('Rye flour. Dark rye flour.')]).map((s) => s.state)).toEqual(['suggested'])
  })

  it('needs two words, in the title, H1 or target keyword, that say something', () => {
    expect(at([page('/a', [title('Our many favourite kinds of flour for baking')])], [p('Flour.')]).map((s) => s.state)).toEqual(['no_anchor'])
    expect(at([page('/a', [title('Baking'), h2('Rye flour')])], [p('Rye flour.')]).map((s) => s.state)).toEqual(['no_anchor'])
    const stock: Brief = { ...wide, terms: [term('get-started', ['get started'])] }
    expect(suggestLinks(linkTargets(stock, [page('/a', [title('How to get started with a bakery of your own')])]).targets, [p('Get started.')]).suggestions.map((s) => s.state)).toEqual(['no_anchor'])
  })

  it('never offers the brief’s own keyword to another page', () => {
    expect(at([page('/a', [title('Everything we know about baking bread at home')])], [p('Bake bread at home.')]).map((s) => s.state)).toEqual(['no_anchor'])
  })

  it('leaves words that are another page’s name, in a heading or already linked', () => {
    const named = page('/rye/', [title('Rye flour')])
    expect(at([milling, named], [p('Rye flour.')]).map((s) => [s.address.slice(SITE.length), s.state])).toEqual([['/milling/', 'no_anchor'], ['/rye/', 'suggested']])
    expect(at([milling], [{ type: 'h2', text: 'Rye flour' }]).map((s) => s.state)).toEqual(['no_anchor'])
    // Once the writer links them, the same words lead nowhere else.
    expect(at([milling], [p('Rye flour. Rye flour.')], [{ block: 0, from: 0, to: 9, address: `${SITE}/other` }]).map((s) => s.state)).toEqual(['no_anchor'])
  })

  it('may offer the same words for two pages until one is linked', () => {
    const other = page('/other/', [title('What nobody tells you about buying rye flour in bulk')])
    expect(at([milling, other], [p('Rye flour.')]).map((s) => s.state)).toEqual(['close', 'close'])
    expect(at([milling, other], [p('Rye flour. Rye flour.')], [{ block: 0, from: 0, to: 9, address: `${SITE}/other` }]).map((s) => s.state)).toEqual(['no_anchor', 'linked'])
  })
})

describe('which pages have closest words', () => {
  const term = (variants: string[], weight = 1) => ({ ...brief.terms[0]!, id: variants[0]!.replaceAll(' ', '-'), term: variants[0]!, variants, weight })
  const on = (terms: Brief['terms'], pages: SitePage[], text: string, options = {}) => suggestLinks(linkTargets({ ...brief, keyword: 'downpipe repair', terms }, pages).targets, [p(text)], [], options).suggestions
  const states = (...args: Parameters<typeof on>) => on(...args).map((s) => s.state)

  it('takes no notice of the name of the business, wherever a title has it', () => {
    const guards = [term(['gutter guards'])]
    const names = ['Contact us', 'Privacy policy', 'Careers']
    for (const written of [(n: string) => `${n} | Sydney Gutter Guards`, (n: string) => `Sydney Gutter Guards | ${n}`, (n: string) => `${n} | Gutter guards`]) {
      expect(states(guards, names.map((n) => page(`/${n.replace(' ', '-')}`, [title(written(n)), { text: n, sources: ['h1'] }])), 'Fit gutter guards.'), written('')).toEqual(['no_anchor', 'no_anchor', 'no_anchor'])
    }
    // Even one too long to link, or with a stop in it.
    for (const name of ['Sydney Gutter Guards Pty. Ltd.', 'Sydney Gutter Guards and Roof Plumbing Services Pty Ltd']) {
      expect(states(guards, names.map((n) => page(`/${n.replace(' ', '-')}`, [title(`${n} | ${name}`)])), 'Fit gutter guards.'), name).toEqual(['no_anchor', 'no_anchor', 'no_anchor'])
    }
    expect(states(guards, [page('/a', [title('Contact us | Sydney Gutter Guards')]), page('/b', [title('Careers | The Sydney Gutter Guards')])], 'Fit gutter guards.')).toEqual(['no_anchor', 'no_anchor'])
    // Two pages with one title are not two pages with a label.
    for (const text of ['Everything you should know about buying gutter guards', 'Everything you should know about buying gutter guards | Acme']) {
      expect(states(guards, ['/au/guards', '/nz/guards', '/fr/guards', '/uk/guards'].map((path) => page(path, [title(text)])), 'Fit gutter guards.'), text).toEqual(['close', 'close', 'close', 'close'])
    }
    // Nor are they when the H1 is that title without its ending.
    const about = 'Everything you should know about buying gutter guards'
    for (const ending of [' | Acme', ': 2026 prices']) {
      expect(states(guards, ['/au/guards', '/nz/guards'].map((path) => page(path, [title(about + ending), { text: about, sources: ['h1'] }])), 'Fit gutter guards.'), ending).toEqual(['close', 'close'])
    }
    // A logo marked up as the H1 is still only the name of the business.
    expect(states(guards, names.map((n) => page(`/${n.replace(' ', '-')}`, [title(`${n} | Sydney Gutter Guards`), { text: 'Sydney Gutter Guards', sources: ['h1'] }])), 'Fit gutter guards.')).toEqual(['no_anchor', 'no_anchor', 'no_anchor'])
    // So is one no title has, however long, and one that only the home page's title has.
    for (const name of ['Sydney Gutter Guards and Roof Plumbing Services Pty Ltd', 'Sydney Gutter Guards Pty. Ltd.', 'Sydney Gutter Guards']) {
      const logo = (path: string, text: string) => page(path, [title(text), { text: name, sources: ['h1'] }])
      expect(states(guards, names.map((n) => logo(`/${n.replace(' ', '-')}`, n)), 'Fit gutter guards.'), name).toEqual(['no_anchor', 'no_anchor', 'no_anchor'])
      expect(states(guards, [logo('/', `${name} | Home`), logo('/contact', 'Contact us'), logo('/careers', 'Careers')], 'Fit gutter guards.'), name).toEqual(['no_anchor', 'no_anchor', 'no_anchor'])
    }
    expect(states(guards, [page('/a', [title('Contact us | Sydney Gutter Guards'), { text: 'Contact us', sources: ['h1'] }]), page('/b', [title('Careers'), { text: 'Careers | Sydney Gutter Guards', sources: ['h1'] }])], 'Fit gutter guards.')).toEqual(['no_anchor', 'no_anchor'])
    // One page alone is known by the address of the site.
    const alone = { ...page('/contact', [title('Contact us | Sydney Gutter Guards')]), address: 'https://sydneygutterguards.example/contact' }
    expect(states(guards, [alone], 'Fit gutter guards.')).toEqual(['no_anchor'])
    expect(states(guards, [page('/a', [title('Everything we have learned about gutter guards | Acme')]), page('/b', [title('Contact us | Acme')])], 'Fit gutter guards.')).toEqual(['close'])
  })

  it('leaves out only the name of the site, and not when the brief has it as a term', () => {
    const guards = [term(['gutter guards'])]
    const on = (host: string, text: string) => states(guards, [{ ...page('/a', [title(text)]), address: `https://${host}/a` }], 'Fit gutter guards.')
    expect(on('acme.example', 'How Acme tests the gutter guards we sell')).toEqual(['close'])
    expect(on('acme.example', 'İİİİ Acme gutter guards for a roof of any kind')).toEqual(['close'])
    expect(on('gutterguards.example', 'All about cleaning your gutter guards in winter')).toEqual(['close'])
    expect(on('sydneygutterguards.example', 'Ask Sydney Gutter Guards about a job on your roof')).toEqual(['no_anchor'])
  })

  it('goes by the words found, not by the longest way to say the term', () => {
    const terms = [term(['rye flour', 'flour made of rye']), term(['old stone mill'], 5)]
    expect(on(terms, [page('/a', [title('Seven steps for milling rye flour with an old stone mill today')])], 'An old stone mill. Rye flour.')[0]).toMatchObject({ state: 'close', term: 'old stone mill' })
  })

  it('needs two words in the title as well, and a hyphen or a number does not make two', () => {
    expect(states([term(['plumbing service', 'plumber'])], [page('/a', [title('Everything you should ask before you hire a plumber today')])], 'A plumbing service.')).toEqual(['no_anchor'])
    expect(states([term(['wi-fi'])], [page('/a', [title('Everything you should know about wi-fi before you buy')])], 'Wi-fi.')).toEqual(['no_anchor'])
    expect(states([term(['10 years'])], [page('/a', [title('Everything we have learned over 10 years of roofing')])], 'In 10 years.')).toEqual(['no_anchor'])
  })

  it('leaves its wording for another page', () => {
    const pages = [page('/milling/', [title('Seven steps for milling rye flour with a stone mill today'), search('dark flour')]), page('/x/', [title('Dark flour and what a baker should know about it')], ['flour'])]
    expect(on([term(['rye flour']), term(['flour'])], pages, 'Rye flour.')).toMatchObject([{ state: 'close' }, { state: 'no_anchor', phrase: 'dark flour' }])
  })

  it('has the whole name of a page that was dismissed, and still no part of it', () => {
    const milling = page('/milling/', [title('Seven steps for milling rye flour with a stone mill today')])
    const dismissed = { dismissed: [`${SITE}/rye`] }
    expect(states([term(['rye flour'])], [milling, page('/rye', [title('Rye flour')])], 'Rye flour.', dismissed)).toEqual(['dismissed', 'close'])
    // A page the draft links to keeps its name, whatever was said of it before.
    const link = [{ block: 1, from: 0, to: 4, address: `${SITE}/rye` }]
    const both = linkTargets({ ...brief, keyword: 'downpipe repair', terms: [term(['rye flour'])] }, [milling, page('/rye', [title('Rye flour')])]).targets
    expect(suggestLinks(both, [p('Rye flour.'), p('Here.')], link, dismissed).suggestions.map((s) => s.state)).toEqual(['linked', 'no_anchor'])
    expect(states([term(['rye flour'])], [milling, page('/rye', [title('Rye flour bread')])], 'Rye flour bread.', dismissed)).toEqual(['dismissed', 'no_anchor'])
  })

  it('gives the places once, however many pages have the term', () => {
    const pages = Array.from({ length: 50 }, (_, i) => page(`/${i}`, [title(`Everything we have learned in town ${i} about gutter guards`)]))
    const doc = { type: 'doc', content: Array.from({ length: 40 }, () => ({ type: 'paragraph', content: [{ type: 'text', text: 'Fit gutter guards.' }] })) } as unknown as PMNode
    const got = suggestLinksFromDoc(linkTargets({ ...brief, terms: [term(['gutter guards'])] }, pages).targets, doc)
    expect(got.suggestions.every((s) => s.state === 'close' && !('places' in s) && s.anchor.pieces!.length === 1)).toBe(true)
    expect(got.closest['gutter-guards']!.map((x) => x.pieces!.length)).toEqual(Array(40).fill(1))
  })
})

describe('a page’s target keyword', () => {
  const plain = page('/a', [title('Everything a baker could want to know')], ['flour'])
  const withKeyword = (text: string, suggested = false): SitePage => ({ ...plain, keyword: { text, ...(suggested ? { suggested } : {}) } })

  it('names the page as its title does, for its place in the list and for the words', () => {
    expect(targetsOf([plain])[0]).toMatchObject({ relevance: 1, phrases: [] })
    const [t] = targetsOf([withKeyword('dark flour')])
    expect(t).toMatchObject({ relevance: 2, phrases: [{ text: 'dark flour', source: 'keyword', sources: ['keyword'] }] })
    expect(suggest([withKeyword('dark flour')], p('We like dark flour.'))).toEqual([['/a', 'suggested', 'dark flour']])
    expect(targetsOf([withKeyword('flour')])[0]!.phrases.map((x) => x.text)).toEqual(['flour'])
  })

  it('is only a search when it was suggested', () => {
    expect(targetsOf([withKeyword('dark flour', true)])[0]).toMatchObject({ relevance: 1, phrases: [{ text: 'dark flour', source: 'search' }] })
    expect(targetsOf([withKeyword(brief.keyword, true)])[0]).not.toHaveProperty('competes')
  })

  it('says when it is the brief’s keyword too', () => {
    const [t] = targetsOf([withKeyword('How to make Sourdough Starters')])
    expect(t!.competes).toBe(true)
    expect(suggestLinks([t!], [p('Nothing.')]).suggestions[0]!.competes).toBe(true)
    expect(targetsOf([withKeyword('dark flour')])[0]).not.toHaveProperty('competes')
  })

  it('does not bring in a page that was not read, and is no label when two pages share it', () => {
    expect(targetsOf([{ address: `${SITE}/x`, profile: null, keyword: { text: 'flour' } }])).toEqual([])
    const two = ['/a', '/b'].map((path) => ({ ...page(path, [title('Flour mill')]), keyword: { text: 'dark flour' } }))
    expect(suggest(two, p('We sell dark flour.')).map((r) => r[1])).toEqual(['suggested', 'no_anchor'])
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

  it('shows the first of several links, and keeps links side by side apart', () => {
    const twice = doc(para(text('one', link('/old-flour'))), para(text('two', link('/flour'))), para(text('three', link('/flour'))))
    expect(run(twice)).toMatchObject([{ state: 'linked', anchor: { block: 0, text: 'one' } }])
    expect(run(doc(para(text('left', link('/other')), text('right', link('/flour')))))).toMatchObject([{ state: 'linked', anchor: { text: 'right' } }])
    const given = [{ block: 1, from: 0, to: 3, address: '/flour' }, { block: 0, from: 0, to: 3, address: '/flour' }]
    expect(suggestLinks(targetsOf(pages), [p('one'), p('two')], given).suggestions).toMatchObject([{ anchor: { text: 'one' } }])
  })

  it('never runs a link across two paragraphs of a table cell', () => {
    const cell = (...content: object[]) => doc({ type: 'table', content: [{ type: 'tableRow', content: [{ type: 'tableCell', content }] }] })
    expect(run(cell(para(text('rye')), para(text('flour'))))).toMatchObject([{ state: 'no_anchor' }])
    expect(run(cell(para(text('rye')), para(text('rye flour'))))).toMatchObject([{ state: 'suggested', anchor: { from: 4, to: 13 } }])
  })

  it('never runs a link across two list items in a table cell', () => {
    const item = (t: string) => ({ type: 'listItem', content: [para(text(t))] })
    const cell = (...items: object[]) => doc({ type: 'table', content: [{ type: 'tableRow', content: [{ type: 'tableCell', content: [{ type: 'bulletList', content: items }] }] }] })
    expect(run(cell(item('Our rye '), item('flour')))).toMatchObject([{ state: 'no_anchor' }])
    expect(run(cell(item('Our '), item('rye flour')))).toMatchObject([{ state: 'suggested' }])
  })

  it('still links words the draft’s contents list has', () => {
    for (const href of ['#rye', '/my-draft/#rye', 'https://bakery.example/my-draft/#rye']) {
      const listed = doc(para(text('Rye flour', link(href))), para(text('We love rye flour.')))
      expect(run(listed, { own: ['https://bakery.example/my-draft'] }), href).toMatchObject([{ state: 'suggested', anchor: { block: 1 } }])
    }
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
  it('reads the site’s own name from its host', () => {
    const hosts = ['www.acme-roofing.com.au', 'nib.com.au', 'hp.co.uk', 'support.acme.com', 'mybakery.wordpress.com', 'acme.io:8080', 'co.com']
    expect(hosts.map((h) => hostName(`https://${h}/a`))).toEqual(['acmeroofing', 'nib', 'hp', 'acme', 'mybakery', 'acme', 'co'])
    expect(hostName('mailto:a@b.example')).toBe('')
  })

  it('folds what does not change the page and keeps what might', () => {
    expect(addressKey('https://www.example.com/caf%C3%A9/')).toBe(addressKey('http://example.com/café'))
    expect(addressKey('https://example.com')).toBe('example.com/')
    expect(addressKey('/a/../b/')).toBe('/b')
    expect(addressKey('https://example.com/?p=1&gclid=x')).toBe('example.com/?p=1')
    expect(addressKey('https://example.com:8080/a')).toBe('example.com:8080/a')
    expect(addressKey('example.com:8080/a')).toBe('example.com:8080/a')
    expect(addressKey('https://example.com/A')).not.toBe(addressKey('https://example.com/a'))
    expect(addressKey('http://example.com.:80/cafe%CC%81')).toBe(addressKey('https://example.com:80/caf\u00e9'))
    for (const none of ['/' + '\u0301\u0316'.repeat(40_000), '', '#top', 'mailto:a@example.com', 'tel:123', 'javascript:void(0)', 'https://']) expect(addressKey(none), none).toBeNull()
  })
})

// Read as an SEO would in docs/decisions/0083: change a rule and this table shows what it does to a real-looking site.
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
    expect(result.suggestions.flatMap((s) => (s.state === 'no_anchor' ? [[at(s), s.phrase]] : []))).toEqual([
      ['/faq/', null],
      ['/pricing/', null],
      ['/blog/gutter-guard-myths/', 'gutter guard myths'],
      ['/blog/colorbond-colours/', 'choosing a Colorbond colour'],
      ['/blog/do-gutter-guards-work/', null],
      ['/', 'gutter specialists in Sydney'],
      ['/roof-repairs/', 'roof repairs Sydney'],
      ['/contact/', null],
      ['/fascia-and-soffit/', 'fascia and soffit repairs'],
      ['/blog/water-in-ceiling/', null],
      ['/about/', null],
      ['/reviews/', 'customer reviews'],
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

  it('leaves the draft scoring as it did under scorer 0.7.0', () => {
    // Pinned from scorer 0.7.0, before links were added, on the same brief and draft.
    const blocks = blocksFromDoc(site.doc)
    const r = score(site.brief, blocks)
    expect([r.score, r.coverage, r.usage]).toEqual([91, 0.882716049382716, 0.8641975308641976])
    expect(readiness(site.brief, blocks).checks.map((c) => c.pass)).toEqual([true, true, true, true, true, false])
  })

  it('gives the same result from the command line', { timeout: 30_000 }, () => {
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
    expect(run({ op: 'link_targets', brief: site.brief, pages: site.pages, own: null })).toEqual(plain({ scorer: result.scorer, targets }))
    expect(run({ op: 'suggest_links', targets, blocks, links: null, closed: null, options: null })).toEqual(plain(suggestLinks(targets, blocks)))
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
