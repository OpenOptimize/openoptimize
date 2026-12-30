// The suggestions for someone who works through the API and not in the editor: each place by a name of its own, with
// the sentence it is in, and the document with a link put in it.
import { piecesOf, type Piece } from '../locate.ts'
import { sentencesOf } from '../reading.ts'
import { sourcedBlocksFromDoc, type PMNode } from '../tiptap.ts'
import { marksIn, suggestLinksFromDoc, type LinkPlace, type LinkSuggestion, type Place, type SuggestOptions } from './suggest.ts'
import { addressKey, keysOf, pathOf } from './address.ts'
import type { LinkSource, LinkTarget } from './targets.ts'

/** Words in the draft, the sentence around them, and what they are in: "p", "h2", "li", "quote", or "other" as in a table. */
export type PlaceShown = { words: string; sentence: string; block: string }

export type LinkPage = {
  address: string
  title: string
  /** `good` has the page's own words, `check` only a term of the brief or a few words that its title has, `no_words` none that are free. */
  state: 'good' | 'check' | 'no_words' | 'linked' | 'skipped'
  /** The brief's terms the page is about, the heaviest first: why it is listed. */
  terms: string[]
  /** The brief's own keyword is the page's target keyword. */
  competes: boolean
  /** The best place, or where the link is already. */
  place: string | null
  /** Every place, in reading order. */
  places: string[]
  /** What was looked for and where it came from. `source` is null for a term of the brief. For `no_words`, words to try writing. */
  phrase: string | null
  source: LinkSource | null
}

export type DraftLinks = { pages: LinkPage[]; /** Each place by its name, once, as many pages can share one. */ places: Record<string, PlaceShown> }

/** A place by name: its block and its characters there. It holds for one revision of the draft. */
const nameOf = (p: Place): string => `${p.block}:${p.from}-${p.to}`

type Stretch = { from: number; to: number }

/** Where each sentence of a text is. */
function stretchesOf(text: string): Stretch[] {
  const out: Stretch[] = []
  let at = 0
  for (const sentence of sentencesOf(text)) {
    const from = text.indexOf(sentence, at)
    if (from < 0) break
    at = from + sentence.length
    out.push({ from, to: at })
  }
  return out
}

/** The sentence a place is in, or the whole text when it is in no one sentence. */
function stretchAt(text: string, sentences: Stretch[], at: Stretch): Stretch {
  let low = 0
  let high = sentences.length
  while (low < high) {
    const middle = (low + high) >> 1
    if (sentences[middle]!.to > at.from) high = middle
    else low = middle + 1
  }
  const found = sentences[low]
  return found && at.from >= found.from && at.to <= found.to ? found : { from: 0, to: text.length }
}

/** The sentence around a place in a block's text. */
export function sentenceAt(text: string, at: { from: number; to: number }): string {
  const { from, to } = stretchAt(text, stretchesOf(text), at)
  return text.slice(from, to).trim()
}

/** How much of a very long sentence is kept on each side of the words. */
const AROUND = 200

/** The sentence, cut to the words nearest the place when it goes on: a paragraph with no full stops can be all of a draft. */
function shortSentence(text: string, sentence: Stretch, at: Stretch): string {
  const cutFrom = at.from - sentence.from > AROUND
  const cutTo = sentence.to - at.to > AROUND
  // At a space where there is one, so no word is left in half, and never inside a character.
  const before = text.slice(cutFrom ? at.from - AROUND : sentence.from, at.from).replace(cutFrom ? /^(\S*\s+(?=\S)|[\uDC00-\uDFFF])/ : '', '')
  const after = text.slice(at.to, cutTo ? at.to + AROUND : sentence.to).replace(cutTo ? /((?<=\S)\s+\S*|[\uD800-\uDBFF])$/ : '', '')
  return `${cutFrom ? '… ' : ''}${`${before}${text.slice(at.from, at.to)}${after}`.trim()}${cutTo ? ' …' : ''}`
}

/** A link the draft has to the site. `target` is the listed page it leads to, if it is one. */
export type SiteLink = LinkPlace & { address: string; target: LinkTarget | null }

/** The draft's links to the site the targets are on, in reading order. `at` is any other address of the site, for a site with none listed. */
export function siteLinksIn(targets: LinkTarget[], doc: PMNode, at: string[] = []): SiteLink[] {
  const pages = new Map<string, LinkTarget>()
  const hosts = new Set<string>()
  const hostOf = (key: string) => key.slice(0, key.indexOf('/'))
  for (const key of keysOf(at)) hosts.add(hostOf(key))
  // The most related first, as when a page is looked for in the draft.
  for (const t of targets) {
    for (const key of keysOf([t.address, ...t.aliases])) {
      hosts.add(hostOf(key))
      for (const k of [key, pathOf(key)]) if (!pages.has(k)) pages.set(k, t)
    }
  }
  const blocks = sourcedBlocksFromDoc(doc)
  return marksIn(doc, blocks).links.flatMap((link) => {
    const key = addressKey(link.address)
    // A link with no host is to this site.
    if (key === null || !(key.startsWith('/') || hosts.has(hostOf(key)))) return []
    const block = blocks[link.block]!
    return [{ ...link, text: block.text.slice(link.from, link.to), pieces: piecesOf(block, link), target: pages.get(key) ?? null }]
  })
}

const STATES = { suggested: 'good', close: 'check', no_anchor: 'no_words', linked: 'linked', dismissed: 'skipped' } as const

export function linksIn(targets: LinkTarget[], doc: PMNode, options: SuggestOptions = {}): DraftLinks {
  const blocks = sourcedBlocksFromDoc(doc)
  const { suggestions, closest } = suggestLinksFromDoc(targets, doc, options)
  const places: DraftLinks['places'] = {}
  const sentences = new Map<number, Stretch[]>()
  const named = (p: LinkPlace): string => {
    const name = nameOf(p)
    const { text, type } = blocks[p.block]!
    if (places[name]) return name
    // Once for each block, however many places it has.
    if (!sentences.has(p.block)) sentences.set(p.block, stretchesOf(text))
    places[name] = { words: p.text, sentence: shortSentence(text, stretchAt(text, sentences.get(p.block)!, p), p), block: type }
    return name
  }
  const pages = suggestions.map((s) => ({
    address: s.address,
    title: s.title,
    state: STATES[s.state],
    terms: s.shared.map((t) => t.term),
    competes: s.competes ?? false,
    place: 'anchor' in s ? named(s.anchor) : null,
    places: optionsOf(s, closest).map(named),
    phrase: s.state === 'close' ? s.term : 'phrase' in s ? s.phrase : null,
    source: 'source' in s ? (s.source ?? null) : null,
  }))
  return { pages, places }
}

const optionsOf = (s: LinkSuggestion, closest: Record<string, LinkPlace[]>): LinkPlace[] => (s.state === 'suggested' ? s.places : s.state === 'close' ? closest[s.termId]! : [])

export type LinkAdded = { doc: PMNode; place: string } & PlaceShown
export type LinkRefused = { refused: 'unknown' | 'linked' | 'skipped' | 'no_words' | 'choose' | 'place' }

/** The document with a page linked from one of the places it is offered. A `good` page can be left to its best. The rest of it is as it was. */
export function addLink(targets: LinkTarget[], doc: PMNode, address: string, place: string | null = null, options: SuggestOptions = {}): LinkAdded | LinkRefused {
  const { pages, places } = linksIn(targets, doc, options)
  const page = pages.find((p) => p.address === address)
  if (!page) return { refused: 'unknown' }
  if (page.state === 'linked' || page.state === 'skipped' || page.state === 'no_words') return { refused: page.state }
  // Its words may mean something wider than the page, so someone has to have read the sentence.
  if (place === null && page.state === 'check') return { refused: 'choose' }
  const name = place ?? page.place!
  if (!page.places.includes(name)) return { refused: 'place' }
  const [block, from, to] = name.split(/[:-]/).map(Number) as [number, number, number]
  return { doc: linked(doc, piecesOf(sourcedBlocksFromDoc(doc)[block]!, { from, to }), address), place: name, ...places[name]! }
}

type Node = PMNode & { marks?: { type: string; attrs?: object }[] }

/** A copy of the document with a link on these pieces of its text. */
function linked(doc: PMNode, pieces: Piece[], href: string): PMNode {
  const put = (node: Node, at: number[], piece: Piece): Node => {
    const [index, ...rest] = at as [number, ...number[]]
    const child = node.content![index]! as Node
    const now = rest.length ? [put(child, rest, piece)] : cut(child, piece)
    return { ...node, content: [...node.content!.slice(0, index), ...now, ...node.content!.slice(index + 1)] as PMNode[] }
  }
  const cut = (node: Node, { from, to }: Piece): Node[] => {
    const text = node.text!
    const part = (a: number, b: number, marks = node.marks): Node[] => (a < b ? [{ ...node, text: text.slice(a, b), ...(marks ? { marks } : {}) }] : [])
    // The link goes first, as the editor orders its marks.
    return [...part(0, from), ...part(from, to, [{ type: 'link', attrs: { href } }, ...(node.marks ?? [])]), ...part(to, text.length)]
  }
  // From the end, so a cut never moves a piece still to come.
  return [...pieces].reverse().reduce<Node>((now, piece) => put(now, piece.path, piece), doc)
}
