// Which words of a draft to link, and to which page. Runs on every edit, beside the score and
// never part of it. See docs/methodology ("Internal link suggestions") and docs/decisions/0083.
import { compile, findUses, type Matcher, type Use } from '../match.ts'
import { SCORER_VERSION } from '../score.ts'
import { sourcedBlocksFromDoc, type PMNode, type SourcedBlock } from '../tiptap.ts'
import type { Block } from '../types.ts'
import { piecesOf, type Piece } from '../locate.ts'
import { addressKey, keysOf, pathOf } from './address.ts'
import { coreOf, linkable, sameWords } from './phrases.ts'
import { keyOf, type LinkSource, type LinkTarget, type SharedTerm } from './targets.ts'

/** A stretch of one block's text. */
export type Place = { block: number; from: number; to: number }
/** A link already in the draft. */
export type DraftLink = Place & { address: string }

export type SuggestOptions = {
  /** Addresses the writer dismissed. */
  dismissed?: string[]
  /** Every address the draft itself is published at. A target at one is left out, and its name is still its own. */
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
  /** The draft has only part of the page's name: a term of the brief, or with a `source` the few words it was said to write. Someone has to say if it fits. */
  | { state: 'close'; anchor: LinkPlace; term: string; termId: string; source?: LinkSource }
  /** The draft links to the page already: here is the first link. */
  | { state: 'linked'; anchor: LinkPlace }
  /** Worth linking to, but the draft has none of its words. `phrase` is a few words to write, when its title or H1 has some that would fit a sentence. */
  | { state: 'no_anchor'; phrase: string | null; source: LinkSource | null }
  | { state: 'dismissed' }
)

export type LinkSuggestions = {
  scorer: string
  /** One row for each page, in the order `linkTargets` gave. */
  suggestions: LinkSuggestion[]
  /** Every place for each term a `close` page is offered, by `termId`. Kept once, as many pages can share a term. */
  closest: Record<string, LinkOption[]>
}

type Compiled = { terms: Matcher; termAt: Map<string, { index: number; keys: string[] }>; matcher: Matcher; phrases: { index: number; key: string }[][]; wordings: ({ index: number; key: string } | null)[]; keys: Set<string>[]; names: Map<number, { text: string; targets: number[] }> }

// Compiled once for each list of targets, as the brief's terms are: this runs on every edit.
const compiled = new WeakMap<LinkTarget[], Compiled>()

function compileTargets(targets: LinkTarget[]): Compiled {
  let c = compiled.get(targets)
  if (c) return c
  const index = new Map<string, number>()
  const variants: { variants: string[] }[] = []
  // The phrases that name a page, and which pages go by them.
  const names: Compiled['names'] = new Map()
  const indexOf = (text: string): { index: number; key: string } => {
    const key = keyOf(text)
    let at = index.get(key)
    if (at === undefined) {
      index.set(key, (at = variants.length))
      variants.push({ variants: [text] })
    }
    return { index: at, key }
  }
  const phrases = targets.map((t, i) =>
    t.phrases.map((p) => {
      const { index: at, key } = indexOf(p.text)
      if (p.sources.some((s) => s === 'keyword' || s === 'title' || s === 'h1' || s === 'slug')) {
        const had = names.get(at)
        if (!had) names.set(at, { text: p.text, targets: [i] })
        else if (!had.targets.includes(i)) had.targets.push(i)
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
  const wordings = targets.map((t) => (t.wording ? indexOf(t.wording.text) : null))
  c = { terms: compile(terms), termAt, matcher: compile(variants), phrases, wordings, keys: targets.map((t) => keysOf([t.address, ...t.aliases])), names }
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
  const { terms, termAt, matcher, phrases, wordings, keys, names } = compileTargets(targets)
  const own = keysOf(options.own ?? [])
  const dismissed = keysOf(options.dismissed ?? [])

  const linkedAt = new Map<string, DraftLink>()
  for (const link of [...links].sort((a, b) => a.block - b.block || a.from - b.from)) {
    const key = addressKey(link.address)
    if (key !== null && !linkedAt.has(key)) linkedAt.set(key, link)
  }

  /** The draft's first link to a page. A link with no host names a page by its path. */
  const linkTo = (i: number): DraftLink | undefined =>
    [...keys[i]!].flatMap((k) => [linkedAt.get(k), linkedAt.get(pathOf(k))]).filter((l) => l !== undefined).sort((a, b) => a.block - b.block || a.from - b.from)[0]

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
  // `free` when the writer dismissed every page that goes by it: another page can have the whole name, and still not part of it.
  const named = new Map<number, (Place & { target: number | null; free: boolean })[]>()
  const turnedDown = targets.map((_, i) => dismissed.size > 0 && [...keys[i]!].some((k) => dismissed.has(k)) && !linkTo(i))
  for (const [index, name] of names) {
    const target = name.targets.length === 1 ? name.targets[0]! : null
    const free = name.targets.every((i) => turnedDown[i])
    for (const use of usesOf(index, name.text)) {
      const place = { ...use, target, free }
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
    const link = linkTo(i)
    if (link) {
      suggestions.push({ ...about, state: 'linked', anchor: textAt(link) })
      return
    }
    if (turnedDown[i]) {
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
    unplaced.push({ row: suggestions.length, target: i })
    suggestions.push({ ...about, state: 'no_anchor', phrase: null, source: null })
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
  const isSpare = (u: LinkPlace): boolean => {
    const kept = named.get(u.block)?.some((n) => overlaps(u, n) && !(within(n, u) && (n.free || !within(u, n))))
    return !taken.has(keyOf(u.text)) && isFree(u) && !kept
  }
  const termUses = unplaced.some(({ target }) => targets[target]!.shared.some((s) => s.spellings)) ? usesIn(terms) : new Map<number, Use[]>()
  const placesOf = new Map<string, LinkOption[]>()
  const placesFor = (s: SharedTerm): LinkOption[] => {
    let places = placesOf.get(s.id)
    if (places) return places
    const { index, keys: spelled } = termAt.get(s.id)!
    places = (termUses.get(index) ?? [])
      .map(textAt)
      .filter((u) => {
        const as = s.spellings![spelled.indexOf(keyOf(u.text))]
        return as !== undefined && sameWords(as, u.text) && isSpare(u)
      })
      .map((u) => ({ ...u, phrase: s.term, source: null }))
    placesOf.set(s.id, places)
    return places
  }
  // The phrases of the pages that still want a link. One that is linked or turned down takes no more words.
  const wanted = new Map<string, number | null>()
  for (const { target } of [...found, ...unplaced]) for (const { key } of phrases[target]!) wanted.set(key, wanted.has(key) ? null : target)
  /** Whether another page would be given these words, or some of them, once they are written. */
  const isClaimed = (key: string, target: number): boolean => {
    if (phrases[target]!.some((p) => p.key === key)) return false
    const words = key.split(' ')
    // Null when several pages want it, so it is not this page's alone.
    const isTheirs = (part: string) => wanted.has(part) && wanted.get(part) !== target
    return words.some((_, from) => words.some((_, to) => to >= from && isTheirs(words.slice(from, to + 1).join(' '))))
  }
  const closest: LinkSuggestions['closest'] = {}
  for (const { row, target } of unplaced) {
    const about = targets[target]!
    // The most words found first, then the heaviest: `shared` is in that order already.
    let best: { term: SharedTerm; places: LinkOption[]; words: number } | undefined
    for (const term of about.shared) {
      const places = term.spellings ? placesFor(term) : []
      const words = places.length ? keyOf(places[0]!.text).split(' ').length : 0
      if (words > (best?.words ?? 0)) best = { term, places, words }
    }
    const { address, title, relevance, shared, competes, wording } = about
    const at = wordings[target]
    // Words the writer was told to write have a place once they are there. They are only part of a title, so they can fit no better than a term.
    if (wording && at && at.key.split(' ').length > (best?.words ?? 0)) {
      const places = usesOf(at.index, wording.text).map(textAt).filter(isSpare).map((u) => ({ ...u, phrase: wording.text, source: wording.source }))
      if (places.length) {
        const { block, from, to, text } = places[0]!
        // No id of a term has a space in it.
        const termId = `title ${address}`
        closest[termId] = places
        suggestions[row] = { address, title, relevance, shared, ...(competes ? { competes } : {}), state: 'close', anchor: { block, from, to, text }, term: wording.text, termId, source: wording.source }
        continue
      }
    }
    const why = { address, title, relevance, shared, ...(competes ? { competes } : {}) }
    if (best) {
      const { block, from, to, text } = best.places[0]!
      closest[best.term.id] = best.places
      suggestions[row] = { ...why, state: 'close', anchor: { block, from, to, text }, term: best.term.term, termId: best.term.id }
      continue
    }
    const key = at?.key
    if (!wording || key === undefined || taken.has(key) || offered.has(key) || isClaimed(key, target)) {
      suggestions[row] = { ...why, state: 'no_anchor', phrase: null, source: null }
      continue
    }
    offered.add(key)
    suggestions[row] = { ...why, state: 'no_anchor', phrase: wording.text, source: wording.source }
  }
  return { scorer: SCORER_VERSION, suggestions, closest }
}

type Mark = { type?: string; attrs?: { href?: unknown } | null }

/** Each block's links, and the places no link can go: its code, and the gaps between paragraphs. */
export function marksIn(doc: PMNode, blocks: SourcedBlock[]): { links: DraftLink[]; closed: Place[] } {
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
  const shown = <P extends LinkPlace>(at: P): P => ({ ...at, pieces: piecesOf(blocks[at.block]!, at) })
  for (const [term, places] of Object.entries(result.closest)) result.closest[term] = places.map(shown)
  for (const s of result.suggestions) {
    if (s.state === 'close') s.anchor.pieces = result.closest[s.termId]![0]!.pieces
    else if ('anchor' in s) s.anchor = shown(s.anchor)
    if ('places' in s) s.places = s.places.map(shown)
  }
  return result
}
