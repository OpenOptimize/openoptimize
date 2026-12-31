// What is said of a site that moved (docs/decisions/0224).
import { count, dayName, plural } from './sites'
import type { MovedPage, MoveReport, Site, SiteMove } from './types'

export type MoveOf = { id: string; said: string }

/** The moves a site is part of, as its row on All sites names them. */
export function movesOf(id: string, moves: SiteMove[], sites: Site[]): MoveOf[] {
  const name = (of: string) => sites.find((s) => s.id === of)?.name ?? 'another site'
  return moves.filter((m) => m.old === id || m.new === id)
    .map((m) => ({ id: m.id, said: `Moved ${m.old === id ? `to ${name(m.new)}` : `from ${name(m.old)}`}, ${dayName(m.moved_on, true)}` }))
}

export function stateOf({ state }: MovedPage): string {
  if (state === 'missing') return 'No new page found'
  if (state === 'home') return 'Sent to the new home page'
  if (state === 'elsewhere') return 'Leads to another site'
  if (state === 'broken') return 'Its new page doesn’t open'
  if (state === 'unseen') return 'Not shown by Google yet'
  return state === 'waiting' ? 'New page found' : 'Across'
}

/** How it changed, as `12% fewer`. Empty when that can't be said. */
export function changed(before: number | null, now: number | null): string {
  if (!before || now === null) return ''
  const by = Math.round((now / before - 1) * 100)
  return by === 0 ? 'the same' : `${count(Math.abs(by))}% ${by < 0 ? 'fewer' : 'more'}`
}

/** Of both sites. Unknown when one of them is, as half of it would look like a loss. */
export const clicksNow = ({ clicks_old, clicks_new }: MoveReport) => (clicks_old === null || clicks_new === null ? null : clicks_old + clicks_new)

/** Of an old page and its new one. */
export function pageNow({ now_old, now_new, state }: MovedPage): number | null {
  if (now_old === null) return null
  // Only a page that came across, or could, has clicks on the new site to know of.
  if (now_new === null) return state === 'waiting' ? null : now_old
  return now_old + now_new
}

/** How much is across, in pages and in the clicks they had. */
export function progress({ counts, clicks, clicks_before, clicks_new }: MoveReport): string {
  const sum = (of: Partial<Record<string, number>>) => Object.values(of).reduce<number>((n, v) => n + (v ?? 0), 0)
  const all = sum(counts), had = sum(clicks)
  if (clicks_before === null) return 'No figures from before the move, so the old pages aren’t known.'
  if (!all) return 'Google showed none of the old pages just before the move.'
  if (clicks_new === null) return `${plural((counts.waiting ?? 0), 'old page has', 'old pages have')} a new page, of ${count(all)}.`
  const share = had ? `, with ${Math.round(((clicks.across ?? 0) / had) * 100)}% of the clicks before the move` : ''
  return `${count(counts.across ?? 0)} of ${plural(all, 'old page is', 'old pages are')} across${share}.`
}
