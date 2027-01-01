// Which pages of a site could link to one of them: those that already write its name or its target
// keyword and don't link to it. The same phrases and the same matcher as links in a draft, turned the
// other way round. See docs/methodology ("Pages that could link to a page") and docs/decisions/0208.
import type { Block, Brief } from '../types.ts'
import { keysOf, isHome, addressKey } from './address.ts'
import { sentenceAt } from './draft.ts'
import { suggestLinks, type Place } from './suggest.ts'
import { LINK_SOURCES, keyOf, linkTargets, type LinkSource, type LinkTarget, type SitePage } from './targets.ts'

/** Where a name for the page comes from. A subheading or a distinctive term may be about anything. */
const NAMES: readonly LinkSource[] = LINK_SOURCES.filter((s) => s !== 'h2' && s !== 'term')

/** A page that might link: its text as blocks, and the words of the links it has already. */
export type FromPage = { address: string; blocks: Block[]; anchors?: string[] }

export type InboundMatch = {
  address: string
  /** The page's phrase that was found, and the words to link as they are written there. */
  phrase: string
  source: LinkSource
  words: string
  sentence: string
}

/**
 * The page with the phrases it can be linked by, given every page of its site, or null when it has
 * none. `page` is in `site` already, or stands for one that is not published yet.
 */
export function inboundTarget(page: SitePage, site: SitePage[]): LinkTarget | null {
  const mine = keysOf([page.address, ...(page.aliases ?? [])])
  const others = site.filter((p) => ![...keysOf([p.address, ...(p.aliases ?? [])])].some((k) => mine.has(k)))
  const titled = (p: SitePage) => (p.profile?.anchors ?? []).filter((a) => a.sources.some((s) => s === 'title' || s === 'h1')).map((a) => a.text)
  // A title or H1 other pages have too is the site's, not this page's. The home page keeps the site's name.
  // A draft stands at a made-up address with no path, which is not a home page.
  const home = !page.address.startsWith('https://draft.invalid/') && isHome(addressKey(page.address) ?? page.address)
  const elsewhere = new Set(home ? [] : others.flatMap(titled).map(keyOf))
  const chosen = page.keyword && !page.keyword.suggested ? keyOf(page.keyword.text) : null
  // One word alone is too weak a name, unless a person chose it as the target keyword.
  const own = (text: string) => keyOf(text) === chosen || (!elsewhere.has(keyOf(text)) && keyOf(text).includes(' '))
  // The page's own names stand in for a brief: they are what it shares with itself.
  const names = [page.keyword?.text, ...titled(page).filter(own)]
  const terms = [...new Set(names.filter((n): n is string => !!n?.trim()))].map((term, i) => ({ id: String(i), term, variants: [term], weight: 1 }))
  const brief = { keyword: '', terms } as unknown as Brief
  const found = linkTargets(brief, [...others, page]).targets.find((t) => [...keysOf([t.address])].some((k) => mine.has(k)))
  if (!found) return null
  const phrases = found.phrases.filter((p) => NAMES.includes(p.source) && own(p.text))
  // No term of the stand-in brief may offer words of its own.
  return phrases.length ? { ...found, phrases, shared: [], wording: undefined } : null
}

/** Where these words stand as whole words, so "light" is not found in "flights". */
function placesOf(blocks: Block[], words: string): Place[] {
  const whole = new RegExp(`(?<![\\p{L}\\p{N}])${words.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}])`, 'gu')
  return blocks.flatMap((b, block) => [...b.text.matchAll(whole)].map((m) => ({ block, from: m.index, to: m.index + words.length })))
}

/**
 * Text that is linked already. Only a link's words are stored, not where they are. Words written once are
 * that link, and so is a link holding one of the page's phrases, wherever it is written. A shorter link
 * written more than once could be any of them, so it closes nothing.
 */
function linkedPlaces(blocks: Block[], anchors: string[], phrases: string[]): Place[] {
  return anchors.flatMap((anchor) => {
    const words = anchor.trim()
    if (!words) return []
    const places = placesOf(blocks, words)
    const named = phrases.some((p) => ` ${keyOf(words)} `.includes(` ${p} `))
    return places.length === 1 || named ? places : []
  })
}

/** The pages that write one of the phrases, each with its best place. A page's own order is kept. */
export function inboundLinks(target: LinkTarget, pages: FromPage[]): InboundMatch[] {
  const targets = [target]
  const itself = keysOf([target.address, ...target.aliases])
  const phrases = target.phrases.map((p) => keyOf(p.text))
  return pages.flatMap((page) => {
    if ([...keysOf([page.address])].some((k) => itself.has(k))) return []
    const [found] = suggestLinks(targets, page.blocks, [], {}, linkedPlaces(page.blocks, page.anchors ?? [], phrases)).suggestions
    if (found?.state !== 'suggested') return []
    const { anchor, phrase, source } = found
    return [{ address: page.address, phrase, source, words: anchor.text, sentence: sentenceAt(page.blocks[anchor.block]!.text, anchor) }]
  })
}
