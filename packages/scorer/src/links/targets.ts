// Which pages of the writer's own site a draft could link to. A list beside the score and never
// part of it. See docs/methodology ("Internal link suggestions") and docs/decisions/0083.
import { compile, countTokens } from '../match.ts'
import { SCORER_VERSION, matcherFor } from '../score.ts'
import { BREAK, tokenize } from '../tokenize.ts'
import type { Brief } from '../types.ts'
import { addressKey, hostName, isHome, keysOf } from './address.ts'
import { MAX_PHRASE_WORDS, coreOf, isStock, mainWords, namingParts, partsOf, startsInSize, wordsOf, type Core, type Part } from './phrases.ts'
import { casingOf, wordingsIn, type Casing } from './wording.ts'

/**
 * Where a link's words came from, strongest first: this order settles phrases of the same length.
 * `other` is a search, for a reader who may not see Search Console figures (docs/decisions/0122).
 */
export const LINK_SOURCES = ['keyword', 'title', 'h1', 'search', 'other', 'h2', 'slug', 'term'] as const
export type LinkSource = (typeof LINK_SOURCES)[number]

/** What the site index stores in `Page.profile` (`backend/engine/profile.py`), as far as links read it. */
export type PageProfile = {
  /** Whole titles, headings, address words and searches, each with every place it came from. */
  anchors?: { text: string; sources: string[]; clicks?: number; impressions?: number; position?: number }[]
  /** The terms that set the page apart from the rest of its site. */
  terms?: { text: string; key?: string; uses?: number; pages?: number; weight?: number }[]
}

export type SitePage = {
  address: string
  title?: string
  /** Empty for a page that was not read, or must not be suggested. */
  profile?: PageProfile | null
  /** Other addresses the page is known by, such as one that redirects to it. */
  aliases?: string[]
  /**
   * What the page should rank for. One a person chose, or its brief's, names the page as its title does.
   * A `suggested` one is only a search it does well for, and is read as one.
   */
  keyword?: { text: string; suggested?: boolean } | null
}

/** A brief term the page shares. `points` is its weight, twice over when the title, H1 or target keyword has it. */
export type SharedTerm = {
  id: string
  term: string
  weight: number
  named: boolean
  points: number
  /** Every spelling to look for in a draft, when the term could carry a link to the page. */
  spellings?: string[]
}

export type LinkPhrase = {
  text: string
  /** The strongest place it came from, then every place. */
  source: LinkSource
  sources: LinkSource[]
  /** How often Google showed the page for it, when it is a search. */
  impressions?: number
}

export type LinkTarget = {
  address: string
  title: string
  aliases: string[]
  /** The sum of `points` over `shared`. For ordering only: it is not a score out of anything. */
  relevance: number
  /** Why the page is here, the heaviest first. */
  shared: SharedTerm[]
  /** The words it could be linked by, in the order they are tried. */
  phrases: LinkPhrase[]
  /** A few words to write when the draft has none of those, as they would stand in a sentence. Not every name has any. */
  wording?: { text: string; source: 'title' | 'h1' }
  /** The page's own target keyword is the brief's: a draft from it may compete with the page. */
  competes?: true
}

export type LinkTargets = { scorer: string; targets: LinkTarget[] }

const byText = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0)
const byAddress = (a: { address: string }, b: { address: string }): number => a.address.length - b.address.length || byText(a.address, b.address)
const rank = (source: LinkSource): number => LINK_SOURCES.indexOf(source)
const isSource = (source: string): source is LinkSource => (LINK_SOURCES as readonly string[]).includes(source)
// Six places, so two sums of the same weights in a different order still tie.
const round = (n: number): number => Math.round(n * 1e6) / 1e6

/** Text pieces as one stream no phrase can run across. */
function streamOf(texts: string[]): string[] {
  const out: string[] = []
  for (const text of texts) out.push(...tokenize(text), BREAK)
  return out
}

/** `part` marks the first part of a longer title or H1, such as "Gutter cleaning" in "Gutter cleaning, gutter guards and roof repairs". */
type Title = { name: string; part: boolean }
type Anchor = { core: Core; sources: LinkSource[]; impressions?: number }
/** `said` is the part of its title and H1 that names it, as written. `about` is its title, H1 and target keyword as one stream, less what other pages have too and the name of the site. */
type Named = { page: SitePage; anchors: Anchor[]; titles: Title[]; said: { text: string; source: 'title' | 'h1' }[]; names: Set<string>; about: string[]; aliases: Set<string> }

const NAMING: LinkSource[] = ['keyword', 'title', 'h1', 'slug']
const inName = (sources: string[]): boolean => sources.includes('title') || sources.includes('h1')
/** Words as the matcher reads them: equal keys match the same uses. */
export const keyOf = (text: string): string => tokenize(text).filter((t) => t !== BREAK).join(' ')
/** Words written with no dash or colon to be cut at. */
const PLAIN: string[] = ['keyword', 'slug', 'search']

/** The page with its target keyword among its anchor phrases. One that was not read stays that way. */
function withKeyword(page: SitePage): SitePage {
  const text = page.keyword?.text.trim()
  if (!text || !(page.profile?.anchors?.length || page.profile?.terms?.length)) return page
  const keyword = { text, sources: [page.keyword!.suggested ? 'search' : 'keyword'] }
  return { ...page, profile: { ...page.profile, anchors: [keyword, ...(page.profile.anchors ?? [])] } }
}

/**
 * The starts of titles and H1s that more than one page has: "Acme Roofing" in "Acme Roofing | Gutter guards",
 * "Case study" in "Case study: a bakery". A label, not the name of any page it starts. `whole` holds those that
 * are all of the title or H1 on more than one page, such as a logo marked up as the H1. `parts` holds
 * those that different titles share, wherever they stand: "Sydney Gutter Guards" in "Contact us | Sydney Gutter Guards".
 */
function labelsOf(pages: SitePage[]): { starts: Set<string>; whole: Set<string>; parts: Set<string> } {
  const cores = (parts: Part[]) => parts.flatMap((p) => p.core?.key ?? [])
  const first = (text: string) => cores(namingParts(text).slice(0, 1))
  return { starts: sharedKeys(pages, first), whole: sharedKeys(pages, (text) => (namingParts(text).length === 1 ? first(text) : [])), parts: sharedParts(pages) }
}

/** What a part of a title is known by, however long it is. */
const partKey = (p: Part): string => p.name ?? p.tokens.join(' ')

/**
 * The parts of a title or H1 that two pages with different titles have. Two pages with one title, as for two countries,
 * share what it says and no label. The H1 stands in for the title only on a page with none: every page can have the
 * business's name as its H1, and many a title is its page's H1 and an ending.
 */
function sharedParts(pages: SitePage[]): Set<string> {
  const labels = new Set<string>()
  const seen = new Map<string, { id: string; title: string }[]>()
  for (const page of pages) {
    const id = addressKey(page.address) ?? page.address
    const named = (page.profile?.anchors ?? []).filter((a) => inName(a.sources)).map((a) => ({ sources: a.sources, keys: partsOf(a.text).map(partKey) }))
    const title = (named.find((a) => a.sources.includes('title')) ?? named[0])?.keys.join(' | ') ?? ''
    for (const key of new Set(named.flatMap((a) => a.keys))) {
      if (labels.has(key)) continue
      const had = seen.get(key) ?? []
      if (had.some((h) => h.id !== id && h.title !== title)) labels.add(key)
      // Until then all of them are one page's or have one title, so a few stand for the rest.
      else if (had.length < 3 && !had.some((h) => h.id === id && h.title === title)) seen.set(key, [...had, { id, title }])
    }
  }
  return labels
}

/** The keys, of those `keysIn` finds in a title or H1, that more than one page has. */
function sharedKeys(pages: SitePage[], keysIn: (text: string) => string[]): Set<string> {
  const first = new Map<string, string>()
  const labels = new Set<string>()
  for (const page of pages) {
    const id = addressKey(page.address) ?? page.address
    for (const a of page.profile?.anchors ?? []) {
      if (!inName(a.sources)) continue
      for (const key of keysIn(a.text)) {
        if ((first.get(key) ?? id) !== id) labels.add(key)
        first.set(key, id)
      }
    }
  }
  return labels
}

/**
 * A page's anchor phrases, with addresses, searches and target keywords apart from titles. The site index keeps phrases the
 * scorer reads the same as one, so "Oxford shirt - Navy blue" also stands for "oxford shirt navy blue" in
 * the address. A title is cut at its dash, but an address or a search has none to be cut at.
 */
function anchorsOf(page: SitePage): NonNullable<PageProfile['anchors']> {
  return (page.profile?.anchors ?? []).flatMap((a) => {
    const plain = a.sources.filter((s) => PLAIN.includes(s))
    if (!plain.length || namingParts(a.text).length < 2) return [a]
    const { impressions, ...rest } = a
    const written = { text: wordsOf(a.text).join(' '), sources: plain, ...(impressions === undefined ? {} : { impressions }) }
    const headings = a.sources.filter((s) => !PLAIN.includes(s))
    return headings.length ? [{ ...rest, sources: headings }, written] : [written]
  })
}

/** The pages worth reading, each once, with its anchor phrases cut to their cores and the words it is named by. */
function readPages(pages: SitePage[], topics: Set<string>): Named[] {
  const seen = new Set<string>()
  const labels = labelsOf(pages)
  const topicWords = new Set([...topics].flatMap((t) => mainWords(t.split(' '))))
  // Every address a page is known by, under each spelling it is listed under.
  const known = new Map<string, Set<string>>()
  const ordered = [...pages].sort(byAddress)
  for (const page of ordered) {
    const key = addressKey(page.address) ?? page.address
    const all = known.get(key) ?? new Set<string>()
    known.set(key, all)
    for (const a of [page.address, ...(page.aliases ?? [])]) all.add(a)
  }
  const out: Named[] = []
  for (const page of ordered) {
    const anchors = anchorsOf(page)
    if (!anchors.length && !page.profile?.terms?.length) continue
    // One page listed under two spellings is one page, known by the addresses of both.
    const key = addressKey(page.address) ?? page.address
    if (seen.has(key)) continue
    seen.add(key)
    const named: Named = { page, anchors: [], titles: [], said: [], names: new Set(), about: [], aliases: new Set([...known.get(key)!].filter((a) => a !== page.address)) }
    // A title or H1 that is nothing but a label. One that starts with a label has a name in what follows.
    const onlyLabel = (text: string) => namingParts(text).length === 1 && labels.whole.has(coreOf(text)?.key ?? '') && !topics.has(coreOf(text)?.key ?? '')
    const host = hostName(page.address)
    const slug = new Set(anchors.filter((a) => a.sources.includes('slug')).flatMap((a) => tokenize(a.text)))
    // What pages share is mostly the name of the business, which is right for the home page alone.
    const hasOwnName = !isHome(key) && anchors.some((a) => inName(a.sources) && coreOf(a.text) && !onlyLabel(a.text))
    for (const a of anchors) {
      const sources = a.sources.filter(isSource)
      let parts = namingParts(a.text)
      // A label gives way to what follows it, unless it is what the brief is about: "Emergency plumber - Bondi".
      const all = parts
      while (inName(sources) && parts.length > 1 && parts[0]!.core && labels.starts.has(parts[0]!.core.key) && !topics.has(parts[0]!.core.key)) parts = parts.slice(1)
      // What follows may say little alone ("pros and cons"), so it needs a word of the brief's.
      // So does a question something follows: "Which is better: veneers or crowns?".
      const cut = all.length - parts.length
      // So does a start whose topic comes later: "Save money: buy cast iron once".
      const onTopic = (p: Part) => p.tokens.some((t) => topicWords.has(t))
      const vague = parts.length > 0 && !onTopic(parts[0]!) && (cut > 0 || (parts.length > 1 && parts[0]!.asks) || parts.slice(1).some(onTopic))
      // A label the address has too is half the name: "Oxford shirt - Navy blue" at /oxford-shirt-navy-blue/ is no page about navy blue.
      const half = cut > 0 && all.slice(0, cut).every((p) => p.tokens.every((t) => slug.has(t)))
      // The same H1 on many pages names none of them, when the title says what this one is.
      const shared = hasOwnName && !sources.includes('slug') && inName(sources) && onlyLabel(a.text)
      if (shared) continue
      if (inName(sources) || sources.includes('keyword')) {
        // "Contact us | Sydney Gutter Guards" is not about gutter guards, whatever the brief is about.
        for (const p of all) {
          if (sources.includes('keyword')) named.about.push(...p.tokens, BREAK)
          else if (!labels.parts.has(partKey(p))) named.about.push(...tokenize(withoutSite(p.text, host, topics)), BREAK)
        }
      }
      if (sources.some((s) => NAMING.includes(s))) for (const w of mainWords((vague ? parts : parts.slice(0, 1)).flatMap((p) => p.tokens))) named.names.add(w)
      const ownName = cut > 0 && parts[0]!.core !== null && namesSite(parts[0]!.core.text, host, topics)
      const core = vague || half || ownName ? null : parts[0]?.core
      if (core && sources.length) named.anchors.push({ core, sources, impressions: a.impressions })
      // A name too long to link still says whose words it starts with.
      const name = vague || half || ownName ? null : parts[0]?.name
      // "#1 bathroom renovator" and "$99 repairs" lose their sign.
      if (name && !parts[0]!.asks && !/^\s*[#$£€]/.test(a.text)) for (const s of ['title', 'h1'] as const) if (sources.includes(s)) named.said.push({ text: withoutSite(parts[0]!.text, host, topics), source: s })
      if (name && sources.some((s) => NAMING.includes(s))) named.titles.push({ name, part: parts.length > 1 && !sources.includes('slug') })
    }
    // Google shows inner pages for the business's own name too. A search says what this page is about
    // when it has a word of the page's name or the brief's terms, past any label and without the site's name.
    const about = (core: Core) => {
      const spare = withoutLabels(core.key.split(' '), labels.starts, topics)
      return !namesSite(core.text, host, topics) && mainWords(spare).some((w) => named.names.has(w) || topicWords.has(w))
    }
    named.anchors = named.anchors.flatMap((a) => {
      if (!a.sources.includes('search') || a.sources.some((s) => NAMING.includes(s)) || about(a.core)) return [a]
      const sources = a.sources.filter((s) => s !== 'search')
      return sources.length ? [{ core: a.core, sources }] : []
    })
    out.push(named)
  }
  return out
}

/** The words of a search outside any label in it, a label that is a brief term aside. */
function withoutLabels(words: string[], labels: Set<string>, topics: Set<string>): string[] {
  const gone = new Set<number>()
  for (let from = 0; from < words.length; from++) {
    for (let to = from + 1; to <= words.length; to++) {
      const key = words.slice(from, to).join(' ')
      if (labels.has(key) && !topics.has(key)) for (let i = from; i < to; i++) gone.add(i)
    }
  }
  return words.filter((_, i) => !gone.has(i))
}

/**
 * Whether some words in a row, written together, are the site's name: "Acme Roofing" for "acmeroofing".
 * A site named after a term of the brief is no exception to the term.
 */
const namesSite = (text: string, host: string, topics: Set<string>): boolean => siteNameIn(text, host, topics) !== null

/** A text with the site's name taken out: "How Acme tests gutter guards" is about gutter guards. */
function withoutSite(text: string, host: string, topics: Set<string>): string {
  const at = siteNameIn(text, host, topics)
  return at ? `${text.slice(0, at.from)} | ${withoutSite(text.slice(at.to), host, topics)}` : text
}

/** Where the site's name is in a text, or null. */
function siteNameIn(text: string, host: string, topics: Set<string>): { from: number; to: number } | null {
  if (!host) return null
  // A phrase has lost the "the" it starts with, and "&" may stand for "and".
  const names = [host, host.replace(/^the/, '')]
  const found = [...text.matchAll(/[\p{L}\p{N}]+|&/gu)]
  for (const words of [found.filter((w) => w[0] !== '&'), found]) {
    const written = words.map((w) => (w[0] === '&' ? 'and' : w[0].toLowerCase()))
    // An address often adds a place to the name: "acmeplumbingbrisbane". Only a search for the name alone is
    // known by its start: "hot water repairs" is no search for "hotwaterheroes".
    const isName = (run: string[]) => names.includes(run.join('')) || (run.length > 1 && run.length === words.length && names.some((name) => name.startsWith(run.join(''))))
    for (let from = 0; from < words.length; from++) {
      let length = 0
      for (let to = from + 1; to <= words.length; to++) {
        length += written[to - 1]!.length
        if (length > host.length) break
        const run = written.slice(from, to)
        if (isName(run) && !topics.has(tokenize(run.join(' ')).join(' '))) return { from: words[from]!.index, to: words[to - 1]!.index + words[to - 1]![0].length }
      }
    }
  }
  return null
}

/** Which page has each anchor phrase from these sources, or null when several pages do. */
function ownersOf(read: Named[], from: readonly LinkSource[]): Map<string, Named | null> {
  const owners = new Map<string, Named | null>()
  for (const n of read) {
    for (const { core, sources } of n.anchors) {
      if (!sources.some((s) => from.includes(s))) continue
      const had = owners.get(core.key)
      owners.set(core.key, had === undefined || had === n ? n : null)
    }
  }
  return owners
}

/**
 * Which page has each run of words in its title, H1 or address, or null when several do. A lone word has
 * to be all of it. `starting` keeps to whole titles and the runs they start with.
 */
function runsOf(read: Named[], starting: boolean): Map<string, Named | null> {
  const runs = new Map<string, Named | null>()
  for (const n of read) {
    for (const t of n.titles) {
      if (starting && t.part) continue
      const words = t.name.split(' ')
      for (let from = 0; from < (starting ? 1 : words.length); from++) {
        for (let to = from + Math.min(2, words.length); to <= Math.min(words.length, from + MAX_PHRASE_WORDS); to++) {
          const key = words.slice(from, to).join(' ')
          const had = runs.get(key)
          runs.set(key, had === undefined || had === n ? n : null)
        }
      }
    }
  }
  return runs
}

/**
 * Rank a site's pages for a brief by the brief terms their profiles share. `own` is every address
 * the draft itself is published at. The order of `pages` never changes the result, as long as
 * each address is listed once.
 */
export function linkTargets(brief: Brief, pages: SitePage[], own: string[] = []): LinkTargets {
  const matcher = matcherFor(brief)
  const mine = keysOf(own)
  // The brief's terms as the matcher reads them.
  const topics = new Set(brief.terms.flatMap((t) => [t.term, ...t.variants]).map((v) => tokenize(v).join(' ')))
  const read = readPages(pages.map(withKeyword), topics)
  const mainKeyword = keyOf(brief.keyword)
  // A term as good as any phrase of the page's own: two words or more that say something, where "wi-fi" is one
  // and "10 years" says only one. The brief's own
  // keyword is what the draft itself should be found for, so it is not offered to another page.
  const spellings = brief.terms.map((t) => {
    const all = [t.term, ...t.variants]
    if (all.some((v) => keyOf(v) === mainKeyword)) return []
    return [...new Map(all.map((v) => [keyOf(v), v])).entries()].filter(([key, v]) => /\S\s+\S/.test(v.trim()) && mainWords(key.split(' ')).length > 1 && !isStock(key) && !startsInSize(key)).map(([, v]) => v)
  })
  const spelled = compile(spellings.map((variants) => ({ variants })))
  const called: Owners['called'] = new Map()
  for (const n of read) for (const { name } of n.titles) called.set(name, (called.get(name) ?? n) === n && called.get(name) !== null ? n : null)
  const owners: Owners = { words: [], called, exact: new Set(read.flatMap((n) => n.titles.filter((t) => !t.part).map((t) => t.name))), any: ownersOf(read, LINK_SOURCES), has: runsOf(read, false), starts: runsOf(read, true) }
  // The words of each whole name, one word only when it is what the brief is about.
  owners.words = [...owners.exact].map((name) => mainWords(name.split(' '))).filter((words) => words.length > 1 || (words.length === 1 && topics.has(words[0]!)))
  const casing = casingOf(pages.flatMap((p) => (p.profile?.anchors ?? []).filter((a) => inName(a.sources) || a.sources.includes('h2')).map((a) => withoutSite(a.text, hostName(p.address), topics))))
  const targets: LinkTarget[] = []
  const listed: Named[] = []
  const linkedBy: Owners['called'] = new Map()
  for (const named of read) {
    const { page } = named
    const aliases = [...named.aliases]
    if ([...keysOf([page.address, ...aliases])].some((k) => mine.has(k))) continue
    const anchors = page.profile?.anchors ?? []
    const terms = page.profile?.terms ?? []
    const all = countTokens(matcher, streamOf([...anchors, ...terms].map((a) => a.text)))
    const top = countTokens(matcher, streamOf(anchors.filter((a) => inName(a.sources) || a.sources.includes('keyword')).map((a) => a.text)))
    const about = countTokens(spelled, named.about)
    const shared: SharedTerm[] = []
    let relevance = 0
    brief.terms.forEach((t, i) => {
      if (!all[i]) return
      const isNamed = top[i]! > 0
      const points = t.weight * (isNamed ? 2 : 1)
      relevance += points
      shared.push({ id: t.id, term: t.term, weight: t.weight, named: isNamed, points, ...(about[i] ? { spellings: spellings[i]! } : {}) })
    })
    if (!shared.length) continue
    shared.sort((a, b) => b.points - a.points || byText(a.id, b.id))
    const phrases = phrasesOf(named, owners, topics)
    for (const p of phrases) {
      const key = keyOf(p.text)
      linkedBy.set(key, linkedBy.has(key) ? null : named)
    }
    listed.push(named)
    targets.push({
      address: page.address,
      title: page.title || (['title', 'h1'].map((s) => anchors.find((a) => a.sources.includes(s))?.text).find(Boolean) ?? ''),
      aliases,
      relevance: round(relevance),
      shared,
      phrases,
      ...(page.keyword && !page.keyword.suggested && mainKeyword && keyOf(page.keyword.text) === mainKeyword ? { competes: true as const } : {}),
    })
  }
  // Once every page's phrases are known. Words with one of another page's are given only when there are no others:
  // which pages still want theirs depends on the draft, so `suggestLinks` has the last say.
  for (const [i, named] of listed.entries()) {
    const wording = wordingFor(named, owners, linkedBy, topics, mainKeyword, casing) ?? wordingFor(named, owners, new Map(), topics, mainKeyword, casing)
    if (wording) targets[i]!.wording = wording
  }
  targets.sort((a, b) => b.relevance - a.relevance || byAddress(a, b))
  return { scorer: SCORER_VERSION, targets }
}

/** Whose words are whose. `exact` holds every whole title, H1 and address, and `called` the part of each that names its page. */
type Owners = { exact: Set<string>; words: string[][]; called: Map<string, Named | null> } & Record<'any' | 'has' | 'starts', Map<string, Named | null>>

/** Whether some words are another page's, or several pages', and no part of these names of this one. */
function belongsElsewhere(key: string, names: Map<string, Named | null>, named: Named, mine: Title[]): boolean {
  const owner = names.get(key)
  return owner !== undefined && owner !== named && !mine.some((t) => ` ${t.name} `.includes(` ${key} `))
}

/**
 * A few words to write for a page, from its title or else its H1: those with a word of the brief's, or the first when
 * the title has none. Never with another page's name in them or a phrase in `linkedBy`, nor words that another page's name starts with.
 */
function wordingFor(named: Named, owners: Owners, linkedBy: Owners['called'], topics: Set<string>, mainKeyword: string, casing: Casing): LinkTarget['wording'] {
  const topicWords = new Set([...topics].flatMap((t) => mainWords(t.split(' '))))
  const whole = named.titles.filter((t) => !t.part)
  // The brief's own keyword is what the draft should be found for.
  const onTopic = (text: string) => tokenize(text).some((w) => topicWords.has(w) || own.has(w))
  const own = new Set(mainWords(mainKeyword.split(' ')))
  const theirs = (key: string, names: Map<string, Named | null>) => names.has(key) && names.get(key) !== named
  // A page called or linked by some of the words would be given them first.
  const hasName = (key: string) => {
    const words = key.split(' ')
    return words.some((_, from) => words.some((_, to) => to >= from && [owners.called, linkedBy].some((names) => theirs(words.slice(from, to + 1).join(' '), names))))
  }
  for (const { text: said, source } of [...named.said].sort((a, b) => rank(a.source) - rank(b.source))) {
    const fits = said.split(' | ').flatMap((text) => wordingsIn(text, casing)).filter((text) => {
      const key = keyOf(text)
      if ((isStock(key) || startsInSize(key)) && !topics.has(key)) return false
      if (whole.some((t) => t.name === key)) return true
      // "Average cost" could be about anything.
      if (mainWords(key.split(' ')).length < 2) return false
      return key !== mainKeyword && !theirs(key, owners.starts) && !hasName(key)
    })
    // "Expert tips" is no name for "Expert tips for house painting" when the brief is about painting.
    const text = fits.find(onTopic) ?? (onTopic(said) ? undefined : fits[0])
    if (text) return { text, source }
  }
  return undefined
}

/** The words a page could be linked by: longest first, then by where they came from. */
function phrasesOf(named: Named, owners: Owners, topics: Set<string>): LinkPhrase[] {
  const found = new Map<string, LinkPhrase & { words: number; at: number }>()
  const add = (core: Core, sources: LinkSource[], impressions?: number) => {
    const had = found.get(core.key)
    const all = LINK_SOURCES.filter((s) => sources.includes(s) || had?.sources.includes(s))
    const seen = impressions === undefined ? had?.impressions : (had?.impressions ?? 0) + impressions
    found.set(core.key, { text: had?.text ?? core.text, source: all[0]!, sources: all, words: core.words, at: had?.at ?? found.size, ...(seen === undefined ? {} : { impressions: seen }) })
  }
  for (const a of named.anchors) add(a.core, a.sources, a.impressions)
  for (const t of named.page.profile?.terms ?? []) {
    const core = coreOf(t.text)
    if (core) add(core, ['term'])
  }
  // "Hot water systems" belongs to the page called "Hot water systems Sydney", not to a home page with that subheading.
  // So do the words that start a list of services in a home page's title, when another page is named by them alone.
  const others = (key: string, names: Map<string, Named | null>, mine: Title[]): boolean => belongsElsewhere(key, names, named, mine)
  const home = isHome(addressKey(named.page.address) ?? named.page.address)
  const whole = named.titles.filter((t) => !t.part)
  const kept = [...found].filter(([key, p]) => {
    if ((isStock(key) || startsInSize(key)) && !topics.has(key)) return false
    // "Emergency plumber" belongs to the page called just that, before "Emergency plumber - Bondi".
    if (owners.exact.has(key) && !whole.some((t) => t.name === key)) return false
    if (others(key, owners.starts, whole)) return false
    // A lone word is a link only when it is the page's whole title or main heading, and what the brief is about.
    if (p.words === 1) return p.sources.some((s) => s === 'keyword' || s === 'title' || s === 'h1') && topics.has(key)
    // A subheading or a term may be about anything the page touches on. It names the page only when
    // it has a word of the page's own name, and no other page goes by it.
    if (p.sources.some((s) => NAMING.includes(s))) return true
    // Google shows a page for searches that name another too: those words belong to the page they name.
    if (others(key, owners.has, named.titles)) return false
    // A home page lists what its other pages are about, often with its place: "blocked drains in Brisbane"
    // belongs to the page called "Blocked drains".
    if (home) {
      const words = new Set(mainWords(key.split(' ')))
      if (owners.words.some((name) => name.every((w) => words.has(w)) && !name.every((w) => named.names.has(w)))) return false
    }
    if (p.sources.includes('search')) return true
    const owner = owners.any.get(key)
    return (owner === undefined || owner === named) && mainWords(key.split(' ')).some((w) => named.names.has(w))
  })
  // The profile's own order settles the rest: headings as the page has them, searches and terms best first.
  return kept
    .map(([, p]) => p)
    .sort((a, b) => b.words - a.words || rank(a.source) - rank(b.source) || a.at - b.at)
    .map(({ words: _words, at: _at, ...phrase }) => phrase)
}
