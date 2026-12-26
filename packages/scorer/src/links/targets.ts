// Which pages of the writer's own site a draft could link to. A list beside the score and never
// part of it. See docs/methodology ("Internal link suggestions") and docs/decisions/0080.
import { countTokens } from '../match.ts'
import { SCORER_VERSION, matcherFor } from '../score.ts'
import { BREAK, tokenize } from '../tokenize.ts'
import type { Brief } from '../types.ts'
import { addressKey, keysOf } from './address.ts'
import { coreOf, mainWords, splitTitle, type Core } from './phrases.ts'

/** Where a link's words came from, strongest first: this order settles phrases of the same length. */
export const LINK_SOURCES = ['title', 'h1', 'search', 'h2', 'slug', 'term'] as const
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
}

/** A brief term the page shares. `points` is its weight, twice over when the title or H1 has it. */
export type SharedTerm = { id: string; term: string; weight: number; named: boolean; points: number }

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

type Anchor = NonNullable<PageProfile['anchors']>[number]
type Named = { page: SitePage; /** As stored, less the site's name. */ stored: Anchor[]; anchors: { core: Core; sources: LinkSource[]; impressions?: number }[]; names: Set<string>; aliases: Set<string> }

const NAMING: LinkSource[] = ['title', 'h1', 'slug']

// The site index takes the site's name off the end of titles. Some sites put it first
// ("Acme Roofing | Gutter guards"), so the same rule is used here for the start.
const LEAD_SHARE = 0.3

/** The start most of the site's titles share, or "" when there is none. */
function sharedLead(pages: SitePage[]): string {
  const leads = new Map<string, number>()
  let titled = 0
  for (const page of pages) {
    const title = page.profile?.anchors?.find((a) => a.sources.includes('title'))
    if (!title) continue
    titled++
    const lead = splitTitle(title.text)?.lead
    if (lead) leads.set(lead, (leads.get(lead) ?? 0) + 1)
  }
  const [lead, n] = [...leads].sort((a, b) => b[1] - a[1] || byText(a[0], b[0]))[0] ?? ['', 0]
  return n >= 2 && n >= LEAD_SHARE * titled ? lead : ''
}

/** The pages worth reading, each once, with its anchor phrases cut to their cores and the words it is named by. */
function readPages(pages: SitePage[]): Named[] {
  const seen = new Map<string, Named>()
  const lead = sharedLead(pages)
  const out: Named[] = []
  for (const page of [...pages].sort(byAddress)) {
    const anchors = (page.profile?.anchors ?? []).map((a) => {
      const title = lead && a.sources.includes('title') ? splitTitle(a.text) : null
      return title?.lead === lead && title.rest ? { ...a, text: title.rest } : a
    })
    if (!anchors.length && !page.profile?.terms?.length) continue
    // One page listed under two spellings is one page, known by the addresses of both.
    const key = addressKey(page.address) ?? page.address
    const had = seen.get(key)
    if (had) {
      for (const a of [page.address, ...(page.aliases ?? [])]) if (a !== had.page.address) had.aliases.add(a)
      continue
    }
    const named: Named = { page, stored: anchors, anchors: [], names: new Set(), aliases: new Set(page.aliases) }
    seen.set(key, named)
    for (const a of anchors) {
      const sources = a.sources.filter(isSource)
      if (sources.some((s) => NAMING.includes(s))) for (const w of mainWords(tokenize(a.text))) named.names.add(w)
      const core = coreOf(a.text)
      if (core && sources.length) named.anchors.push({ core, sources, impressions: a.impressions })
    }
    out.push(named)
  }
  return out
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
 * Rank a site's pages for a brief by the brief terms their profiles share. `own` is every address
 * the draft itself is published at. The order of `pages` never changes the result, as long as
 * each address is listed once.
 */
export function linkTargets(brief: Brief, pages: SitePage[], own: string[] = []): LinkTargets {
  const matcher = matcherFor(brief)
  const mine = keysOf(own)
  const read = readPages(pages)
  const owners = { any: ownersOf(read, LINK_SOURCES), name: ownersOf(read, NAMING) }
  // A brief term of one word, as the matcher reads it: the only lone words a link may use.
  const words = new Set(brief.terms.flatMap((t) => [t.term, ...t.variants]).map((v) => tokenize(v).join(' ')))
  const targets: LinkTarget[] = []
  for (const named of read) {
    const { page } = named
    const aliases = [...named.aliases]
    if ([...keysOf([page.address, ...aliases])].some((k) => mine.has(k))) continue
    const anchors = named.stored
    const terms = page.profile?.terms ?? []
    const all = countTokens(matcher, streamOf([...anchors, ...terms].map((a) => a.text)))
    const top = countTokens(matcher, streamOf(anchors.filter((a) => a.sources.some((s) => s === 'title' || s === 'h1')).map((a) => a.text)))
    const shared: SharedTerm[] = []
    let relevance = 0
    brief.terms.forEach((t, i) => {
      if (!all[i]) return
      const inName = top[i]! > 0
      const points = t.weight * (inName ? 2 : 1)
      relevance += points
      shared.push({ id: t.id, term: t.term, weight: t.weight, named: inName, points })
    })
    if (!shared.length) continue
    shared.sort((a, b) => b.points - a.points || byText(a.id, b.id))
    targets.push({
      address: page.address,
      title: page.title || (['title', 'h1'].map((s) => anchors.find((a) => a.sources.includes(s))?.text).find(Boolean) ?? ''),
      aliases,
      relevance: round(relevance),
      shared,
      phrases: phrasesOf(named, owners, words),
    })
  }
  targets.sort((a, b) => b.relevance - a.relevance || byAddress(a, b))
  return { scorer: SCORER_VERSION, targets }
}

/** The words a page could be linked by: longest first, then by where they came from. */
function phrasesOf(named: Named, owners: Record<'any' | 'name', Map<string, Named | null>>, loneWords: Set<string>): LinkPhrase[] {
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
  const kept = [...found].filter(([key, p]) => {
    // A lone word is a link only when it is the page's whole title or main heading, and what the brief is about.
    if (p.words === 1) return (p.source === 'title' || p.source === 'h1') && loneWords.has(key)
    // A subheading or a term may be about anything the page touches on. It names the page only when
    // it has a word of the page's own name, and no other page goes by it.
    if (p.sources.some((s) => NAMING.includes(s))) return true
    // Google shows a page for searches that name another: those words belong to the page they name.
    if (p.sources.includes('search')) return !owners.name.has(key)
    const owner = owners.any.get(key)
    return (owner === undefined || owner === named) && mainWords(key.split(' ')).some((w) => named.names.has(w))
  })
  // The profile's own order settles the rest: headings as the page has them, searches and terms best first.
  return kept
    .map(([, p]) => p)
    .sort((a, b) => b.words - a.words || rank(a.source) - rank(b.source) || a.at - b.at)
    .map(({ words: _words, at: _at, ...phrase }) => phrase)
}
