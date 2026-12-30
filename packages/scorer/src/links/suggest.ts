// Which words of a draft to link, and to which page. Runs on every edit, beside the score and
// never part of it. See docs/methodology ("Internal link suggestions") and docs/decisions/0083.
import { compile, findUses, type Matcher, type Use } from '../match.ts'
import { SCORER_VERSION } from '../score.ts'
import { sourcedBlocksFromDoc, type PMNode, type SourcedBlock } from '../tiptap.ts'
import type { Block } from '../types.ts'
import { piecesOf, type Piece } from '../locate.ts'
import { addressKey, keysOf, pathOf } from './address.ts'
import { coreOf, linkable, sameWords } from './phrases.ts'
import { LINK_SOURCES, keyOf, type LinkPhrase, type LinkSource, type LinkTarget, type SharedTerm } from './targets.ts'

/** A stretch of one block's text. */
export type Place = { block: number; from: number; to: number }
/** A link already in the draft. */
export type DraftLink = Place & { address: string }

export type SuggestOptions = {
  /** Addresses the writer dismissed. */
  dismissed?: string[]
  /** Every address the draft itself is published at. */
  own?: string[]
  /** Also link words in subheadings. Never in the title. */
  inHeadings?: boolean
}

export type LinkPlace = Place & {
  /** The draft's own words, which may differ from the phrase by a plural or a capital. */
  text: string
  /** Where those words sit in the editor document. Only when a document was given. */
  pieces?: Piece[]
}

/** A place for the link, with the page's phrase or the brief term found there. `source` is null for a term. */
export type LinkOption = LinkPlace & { phrase: string; source: LinkSource | null }

export type LinkSuggestion = {
  address: string
  title: string
  relevance: number
  /** The page's own target keyword is the brief's: the two may compete. */
  competes?: true
  /** Why this page: the brief terms it shares, the heaviest first. */
  shared: SharedTerm[]
} & (
  /** The draft has the page's own words. `anchor` is the best place, and `places` every one, in reading order. */
  | { state: 'suggested'; anchor: LinkPlace; phrase: string; source: LinkSource; sources: LinkSource[]; places: LinkOption[] }
  /** The draft has only a term of the brief that the page's title, H1 or target keyword has too: someone has to say if it fits. */
  | { state: 'close'; anchor: LinkPlace; term: string; termId: string; places: LinkOption[] }
  /** The draft links to the page already: here is the first link. */
  | { state: 'linked'; anchor: LinkPlace }
  /** Worth linking to, but the draft has none of its words. `phrase` is wording to use, when there is any. */
  | { state: 'no_anchor'; phrase: string | null; source: LinkSource | null }
  | { state: 'dismissed' }
)

export type LinkSuggestions = {
  scorer: string
  /** One row for each page, in the order `linkTargets` gave. */
  suggestions: LinkSuggestion[]
}

type Compiled = { terms: Matcher; termAt: Map<string, { index: number; keys: string[] }>; matcher: Matcher; phrases: { index: number; key: string }[][]; keys: Set<string>[]; names: Map<number, { text: string; target: number | null }> }

// Compiled once for each list of targets, as the brief's terms are: this runs on every edit.
const compiled = new WeakMap<LinkTarget[], Compiled>()

function compileTargets(targets: LinkTarget[]): Compiled {
  let c = compiled.get(targets)
  if (c) return c
  const index = new Map<string, number>()
  const variants: { variants: string[] }[] = []
  // The phrases that name a page, and which page, or null when several go by one.
  const names: Compiled['names'] = new Map()
  const phrases = targets.map((t, i) =>
    t.phrases.map((p) => {
      const key = keyOf(p.text)
      let at = index.get(key)
      if (at === undefined) {
        index.set(key, (at = variants.length))
        variants.push({ variants: [p.text] })
      }
      if (p.sources.some((s) => s === 'keyword' || s === 'title' || s === 'h1' || s === 'slug')) {
        const had = names.get(at)
        names.set(at, { text: p.text, target: !had || had.target === i ? i : null })
      }
      return { index: at, key }
    }),
  )
  const termAt: Compiled['termAt'] = new Map()
  const terms: { variants: string[] }[] = []
  for (const { shared } of targets) {
    for (const { id, spellings } of shared) {
      if (!spellings || termAt.has(id)) continue
      termAt.set(id, { index: terms.length, keys: spellings.map(keyOf) })
      terms.push({ variants: spellings })
    }
  }
  c = { terms: compile(terms), termAt, matcher: compile(variants), phrases, keys: targets.map((t) => keysOf([t.address, ...t.aliases])), names }
  compiled.set(targets, c)
  return c
}

const overlaps = (a: Place, b: Place): boolean => a.block === b.block && a.from < b.to && b.from < a.to

/**
 * Pick the words to link to each page. The most relevant page chooses first, and takes its longest
 * phrase the draft uses. `links` are the draft's own links, and `closed` the places no link can
 * go, such as code.
 */
export function suggestLinks(targets: LinkTarget[], blocks: Block[], links: DraftLink[] = [], options: SuggestOptions = {}, closed: Place[] = []): LinkSuggestions {
  const { terms, termAt, matcher, phrases, keys, names } = compileTargets(targets)
  const own = keysOf(options.own ?? [])
  const dismissed = keysOf(options.dismissed ?? [])

  const linkedAt = new Map<string, DraftLink>()
  for (const link of [...links].sort((a, b) => a.block - b.block || a.from - b.from)) {
    const key = addressKey(link.address)
    if (key !== null && !linkedAt.has(key)) linkedAt.set(key, link)
  }

  /** Each use a link could go on, by phrase or term. */
  const usesIn = (m: Matcher): Map<number, Use[]> => {
    const uses = new Map<number, Use[]>()
    for (const use of findUses(m, blocks)) {
      const type = blocks[use.block]!.type
      if (type === 'h1' || (!options.inHeadings && (type === 'h2' || type === 'h3'))) continue
      if (!linkable(blocks[use.block]!.text, use.from, use.to)) continue
      // An accent written as its own character belongs to the letter before it.
      const text = blocks[use.block]!.text
      let to = use.to
      while (/[\u0300-\u036f]/.test(text.charAt(to))) to++
      const list = uses.get(use.term)
      if (list) list.push({ ...use, to })
      else uses.set(use.term, [{ ...use, to }])
    }
    return uses
  }
  const uses = usesIn(matcher)

  // The uses that are a phrase's own words, worked out once however many pages have the phrase.
  const fitting = new Map<string, Use[]>()
  const usesOf = (index: number, phrase: string): Use[] => {
    let list = fitting.get(phrase)
    if (!list) fitting.set(phrase, (list = (uses.get(index) ?? []).filter((u) => sameWords(phrase, textAt(u).text))))
    return list
  }

  const textAt = (p: Place): LinkPlace => ({ block: p.block, from: p.from, to: p.to, text: blocks[p.block]!.text.slice(p.from, p.to) })
  // "Cast iron" in "cast iron skillet" is half the name of the page about skillets, so it is no place for another page's link.
  const named = new Map<number, (Place & { target: number | null })[]>()
  for (const [index, name] of names) {
    for (const use of usesOf(index, name.text)) {
      const place = { ...use, target: name.target }
      const list = named.get(use.block)
      if (list) list.push(place)
      else named.set(use.block, [place])
    }
  }
  const within = (a: Place, b: Place): boolean => b.from <= a.from && a.to <= b.to
  const insideName = (use: Use, target: number): boolean =>
    named.get(use.block)?.some((n) => n.target !== target && within(use, n) && !within(n, use)) ?? false
  // "Plumber in Newcastle" in "emergency plumber in Newcastle" splits another page's name: taken only when nowhere else is free.
  const splitsName = (use: Use, target: number): boolean =>
    named.get(use.block)?.some((n) => n.target !== target && overlaps(use, n) && !within(use, n) && !within(n, use)) ?? false
  // The same words never lead to two pages, whether the writer linked them or we do.
  // "Our gutter guards" uses up "gutter guards".
  // A link to a place in the draft itself, as a contents list has, leads to no page.
  const here = new Set([...own, ...[...own].map(pathOf)])
  const away = links.filter((l) => !l.address.trim().startsWith('#') && !here.has(addressKey(l.address) ?? ''))
  const taken = new Set(away.flatMap((l) => [keyOf(textAt(l).text), coreOf(textAt(l).text)?.key ?? '']))
  const offered = new Set<string>()
  // Phrases with no free place left. Places only ever fill up, so none comes free again.
  const full = new Set<string>()
  const busy = new Map<number, Place[]>()
  const fill = (place: Place) => {
    const list = busy.get(place.block)
    if (list) list.push(place)
    else busy.set(place.block, [place])
  }
  for (const place of [...links, ...closed]) fill(place)

  const suggestions: LinkSuggestion[] = []
  // Rows whose other places, or closest words, are worked out once every page has had its pick.
  const found: { row: number; target: number; key: string }[] = []
  const unplaced: { row: number; target: number }[] = []
  targets.forEach((target, i) => {
    const mine = [...keys[i]!]
    if (mine.some((k) => own.has(k))) return
    const about = { address: target.address, title: target.title, relevance: target.relevance, shared: target.shared, ...(target.competes ? { competes: true as const } : {}) }
    // A link with no host names a page by its path.
    const link = mine.flatMap((k) => [linkedAt.get(k), linkedAt.get(pathOf(k))]).filter((l) => l !== undefined).sort((a, b) => a.block - b.block || a.from - b.from)[0]
    if (link) {
      suggestions.push({ ...about, state: 'linked', anchor: textAt(link) })
      return
    }
    if (mine.some((k) => dismissed.has(k))) {
      suggestions.push({ ...about, state: 'dismissed' })
      return
    }
    for (const [n, { index, key }] of phrases[i]!.entries()) {
      if (taken.has(key) || full.has(target.phrases[n]!.text)) continue
      const phrase = target.phrases[n]!
      let use: Use | undefined
      let free = false
      for (const u of usesOf(index, phrase.text)) {
        if (busy.get(u.block)?.some((b) => overlaps(u, b))) continue
        free = true
        if (insideName(u, i)) continue
        const splits = splitsName(u, i)
        if (!use || !splits) use = u
        if (!splits) break
      }
      if (!free) full.add(phrase.text)
      if (!use) continue
      taken.add(key)
      fill(use)
      suggestions.push({ ...about, state: 'suggested', anchor: textAt(use), phrase: phrase.text, source: phrase.source, sources: phrase.sources, places: [] })
      found.push({ row: suggestions.length - 1, target: i, key })
      return
    }
    if (target.shared.some((s) => s.spellings)) unplaced.push({ row: suggestions.length, target: i })
    const wording = wordingOf(target, phrases[i]!, (key) => taken.has(key) || offered.has(key))
    if (wording) offered.add(keyOf(wording.text))
    suggestions.push({ ...about, state: 'no_anchor', phrase: wording?.text ?? null, source: wording?.source ?? null })
  })
  const inOrder = (a: Place, b: Place) => a.block - b.block || a.from - b.from
  const isFree = (u: Place) => !busy.get(u.block)?.some((b) => overlaps(u, b))
  for (const { row, target, key } of found) {
    const s = suggestions[row]!
    if (s.state !== 'suggested') continue
    const places: LinkOption[] = [{ ...s.anchor, phrase: s.phrase, source: s.source }]
    for (const [n, own] of phrases[target]!.entries()) {
      // The page's pick is the one phrase that is taken and still its own.
      if (taken.has(own.key) && own.key !== key) continue
      const phrase = targets[target]!.phrases[n]!
      for (const u of usesOf(own.index, phrase.text)) {
        if (isFree(u) && !insideName(u, target) && !splitsName(u, target) && !places.some((x) => overlaps(u, x))) places.push({ ...textAt(u), phrase: phrase.text, source: phrase.source })
      }
    }
    s.places = places.sort(inOrder)
  }

  // Terms last, so no page is offered words that another page goes by or has been given.
  const termUses = unplaced.length ? usesIn(terms) : new Map<number, Use[]>()
  const placesOf = new Map<string, LinkOption[]>()
  for (const { row, target } of unplaced) {
    const { shared } = targets[target]!
    // The most words first, then the heaviest: `shared` is in that order already.
    const size = (s: SharedTerm) => Math.max(0, ...(s.spellings ?? []).map((v) => keyOf(v).split(' ').length))
    for (const s of [...shared].sort((a, b) => size(b) - size(a))) {
      if (!s.spellings) continue
      let places = placesOf.get(s.id)
      if (!places) {
        const { index, keys: spelled } = termAt.get(s.id)!
        places = (termUses.get(index) ?? [])
          .map(textAt)
          .filter((u) => {
            const key = keyOf(u.text)
            const as = s.spellings![spelled.indexOf(key)]
            return as !== undefined && sameWords(as, u.text) && !taken.has(key) && isFree(u) && !named.get(u.block)?.some((n) => overlaps(u, n) && !(within(n, u) && !within(u, n)))
          })
          .map((u) => ({ ...u, phrase: s.term, source: null }))
        placesOf.set(s.id, places)
      }
      if (!places.length) continue
      const { address, title, relevance, competes } = targets[target]!
      const { phrase: _phrase, source: _source, ...first } = places[0]!
      suggestions[row] = { address, title, relevance, shared, ...(competes ? { competes } : {}), state: 'close', anchor: first, term: s.term, termId: s.id, places }
      break
    }
  }
  return { scorer: SCORER_VERSION, suggestions }
}

/** Words to suggest writing: from the strongest source that names the page, where a match in the draft goes by length first. */
function wordingOf(target: LinkTarget, keyed: { key: string }[], used: (key: string) => boolean): LinkPhrase | undefined {
  let best: LinkPhrase | undefined
  target.phrases.forEach((p, n) => {
    if (p.source === 'h2' || p.source === 'term') return
    if (!used(keyed[n]!.key) && (!best || LINK_SOURCES.indexOf(p.source) < LINK_SOURCES.indexOf(best.source))) best = p
  })
  return best
}

type Mark = { type?: string; attrs?: { href?: unknown } | null }

/** Each block's links, and the places no link can go: its code, and the gaps between paragraphs. */
function marksIn(doc: PMNode, blocks: SourcedBlock[]): { links: DraftLink[]; closed: Place[] } {
  const links: DraftLink[] = []
  const closed: Place[] = []
  blocks.forEach((b, block) => {
    let end = 0
    let last = ''
    for (const run of b.runs) {
      // A gap between text nodes is a line break, or a new paragraph in a table cell: no link crosses it.
      // Nor does one cross from one list item in a cell to the next, which have no gap between them.
      const parent = run.path.slice(0, -1).join()
      if (run.at > end || parent !== last) closed.push({ block, from: end, to: run.at })
      end = run.at + run.length
      last = parent
      let node: PMNode = doc
      let code = false
      for (const i of run.path) {
        node = node.content![i]!
        if (node.type === 'codeBlock') code = true
      }
      const marks = (node as { marks?: Mark[] }).marks ?? []
      const place = { block, from: run.at, to: run.at + run.length }
      if (code || marks.some((m) => m.type === 'code')) closed.push(place)
      const href = marks.find((m) => m.type === 'link')?.attrs?.href
      if (typeof href !== 'string') continue
      // Bold inside a link splits its text in two: still one link.
      const link = links[links.length - 1]
      if (link && link.block === block && link.to === place.from && link.address === href) link.to = place.to
      else links.push({ ...place, address: href })
    }
  })
  return { links, closed }
}

/** The same, from an editor document: its links are read from it, and each place is also given as text nodes. */
export function suggestLinksFromDoc(targets: LinkTarget[], doc: PMNode, options: SuggestOptions = {}): LinkSuggestions {
  const blocks = sourcedBlocksFromDoc(doc)
  const { links, closed } = marksIn(doc, blocks)
  const result = suggestLinks(targets, blocks, links, options, closed)
  for (const s of result.suggestions) {
    if ('anchor' in s) s.anchor.pieces = piecesOf(blocks[s.anchor.block]!, s.anchor)
    if ('places' in s) s.places = s.places.map((at) => ({ ...at, pieces: piecesOf(blocks[at.block]!, at) }))
  }
  return result
}
