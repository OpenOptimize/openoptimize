// Which pages of a site could link to one of them: those that already write its name or its target
// keyword and don't link to it. The same phrases and the same matcher as links in a draft, turned the
// other way round. See docs/methodology ("Pages that could link to a page") and docs/decisions/0208.
import type { Block, Brief } from '../types.ts'
import { keysOf } from './address.ts'
import { sentenceAt } from './draft.ts'
import { suggestLinks, type Place } from './suggest.ts'
import { LINK_SOURCES, linkTargets, type LinkSource, type LinkTarget, type SitePage } from './targets.ts'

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
  // The page's own names stand in for a brief: they are what it shares with itself.
  const names = [page.keyword?.text, ...(page.profile?.anchors ?? []).filter((a) => a.sources.some((s) => s === 'title' || s === 'h1')).map((a) => a.text)]
  const terms = [...new Set(names.filter((n): n is string => !!n?.trim()))].map((term, i) => ({ id: String(i), term, variants: [term], weight: 1 }))
  const brief = { keyword: '', terms } as unknown as Brief
  const found = linkTargets(brief, [...others, page]).targets.find((t) => [...keysOf([t.address])].some((k) => mine.has(k)))
  if (!found) return null
  const phrases = found.phrases.filter((p) => NAMES.includes(p.source))
  // No term of the stand-in brief may offer words of its own.
  return phrases.length ? { ...found, phrases, shared: [], wording: undefined } : null
}

/** Where each of these words stands in a text, so none is offered twice over. */
function linkedPlaces(blocks: Block[], anchors: string[]): Place[] {
  const wanted = anchors.map((a) => a.trim()).filter(Boolean)
  return blocks.flatMap((b, block) =>
    wanted.flatMap((words) => {
      const at = b.text.indexOf(words)
      return at < 0 ? [] : [{ block, from: at, to: at + words.length }]
    }),
  )
}

/** The pages that write one of the phrases, each with its best place. A page's own order is kept. */
export function inboundLinks(target: LinkTarget, pages: FromPage[]): InboundMatch[] {
  const targets = [target]
  const itself = keysOf([target.address, ...target.aliases])
  return pages.flatMap((page) => {
    if ([...keysOf([page.address])].some((k) => itself.has(k))) return []
    const [found] = suggestLinks(targets, page.blocks, [], {}, linkedPlaces(page.blocks, page.anchors ?? [])).suggestions
    if (found?.state !== 'suggested') return []
    const { anchor, phrase, source } = found
    return [{ address: page.address, phrase, source, words: anchor.text, sentence: sentenceAt(page.blocks[anchor.block]!.text, anchor) }]
  })
}
