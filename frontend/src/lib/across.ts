// What is said of a search or page seen across several sites (docs/decisions/0225).
import { spelled } from './days'
import { count, plural } from './sites'
import type { AcrossSites, OfSite } from './types'

export type What = 'searches' | 'pages' | 'competing'
export type Way = 'fell' | 'rose'
export const WHATS: [What, string][] = [['searches', 'Searches'], ['pages', 'Pages'], ['competing', 'Competing']]

/** `3 of 4 sites`, when some of them went the other way, and otherwise how many there are. */
export function howMany(sites: OfSite[], way: Way): string {
  const same = sites.filter((s) => (way === 'fell' ? s.now.clicks < (s.before?.clicks ?? 0) : s.now.clicks > (s.before?.clicks ?? 0))).length
  return same === sites.length ? plural(sites.length, 'site') : `${way === 'fell' ? 'Fell' : 'Rose'} in ${count(same)} of ${count(sites.length)} sites`
}

/** The site's own Search Console screen, on these dates, with the search or page open. */
export function toSite(id: string, name: string, what: What, dates: AcrossSites['dates'], country = ''): string {
  const asked = new URLSearchParams({ by: what === 'pages' ? 'pages' : 'queries', q: name, open: name })
  if (dates?.period) asked.set('range', spelled(dates.period))
  if (dates) asked.set('compare', dates.before ? spelled(dates.before) : 'none')
  if (country) asked.set('country', country)
  return `/sites/${id}/search-console?${asked}`
}

/** Why the list is empty. */
export function nothing({ counted, even, counting, top, dates }: AcrossSites, what: What, way: Way, text: string): string {
  if (counting && !counted.length) return 'Figures are still being added up'
  if (!dates) return 'No sites have figures yet'
  if (what !== 'competing' && !even) {
    if (dates.before) return 'Choose two periods of the same length'
    return dates.compare === 'none' ? 'Choose dates to compare with' : 'No earlier figures to compare with. Try fewer days'
  }
  if (!counted.length) return 'No sites with figures for all of these dates'
  if (text) return `No ${what === 'pages' ? 'pages' : 'searches'} match`
  if (what === 'competing') return top ? 'Your sites only share searches where all are near the top' : 'No two sites compete for a search'
  return `No ${what} ${way}`
}
