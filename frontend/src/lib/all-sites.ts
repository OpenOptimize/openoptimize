// The All sites list: which sites are on it, in what order, and what is said of one whose figures
// can't be compared (docs/decisions/0220).
import { spelled } from './days'
import { dayName } from './sites'
import type { AllSites, LeftSite, Site, SiteChoice, SiteFigures } from './types'

export type SortSites = 'clicks' | 'fall' | 'name'
export const SORTS: [SortSites, string][] = [['clicks', 'Clicks'], ['fall', 'Biggest fall'], ['name', 'Name']]

export type Line = { site: Site; figures: SiteFigures | null; pinned: boolean; hidden: boolean }

const byName = (a: Line, b: Line) => a.site.name.localeCompare(b.site.name)
/** Clicks lost. Null when that can't be said, so such a site is never above one that did fall. */
const lost = ({ figures }: Line) => (figures?.now && figures.before ? figures.before.clicks - figures.now.clicks : null)
/** Most first, and those without one last. */
const most = (a: number | null, b: number | null) => (a === null || b === null ? Number(a === null) - Number(b === null) : b - a)

export function linesOf(sites: Site[], found: SiteFigures[], choices: SiteChoice[]): Line[] {
  const figures = new Map(found.map((f) => [f.id, f]))
  const chosen = new Map(choices.map((c) => [c.site_id, c]))
  return sites.map((site) => ({ site, figures: figures.get(site.id) ?? null, pinned: chosen.get(site.id)?.pinned ?? false, hidden: chosen.get(site.id)?.hidden ?? false }))
}

/** Pinned sites first, then as sorted. A tie goes by clicks, then by name, so the order never jumps about. */
export function sorted(lines: Line[], by: SortSites): Line[] {
  const clicks = (l: Line) => l.figures?.now?.clicks ?? null
  return [...lines].sort((a, b) =>
    Number(b.pinned) - Number(a.pinned)
    || (by === 'name' ? 0 : (by === 'fall' && most(lost(a), lost(b))) || most(clicks(a), clicks(b)))
    || byName(a, b))
}

/** Those whose name or address has every word typed. */
export function matching(lines: Line[], text: string): Line[] {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean)
  return lines.filter(({ site }) => words.every((w) => `${site.name} ${site.home}`.toLowerCase().includes(w)))
}

/** Its Overview over the days shown here. A range with a name ends on each site's own last day, so
 * for a site with a different one the days are spelled out. */
export function overviewOf(id: string, figures: SiteFigures | null, dates: AllSites['dates']): string {
  const to = `/sites/${id}/overview`
  if (!dates?.period || !figures?.now) return to
  const asked = new URLSearchParams()
  const same = figures.last === dates.last && figures.first === dates.first
  const held = !!figures.first && !!figures.last && dates.period.start >= figures.first && dates.period.end <= figures.last
  const range = same || !held ? dates.range : spelled(dates.period)
  if (range !== '28') asked.set('range', range)
  if (dates.compare !== 'previous') asked.set('compare', dates.compare)
  return asked.size ? `${to}?${asked}` : to
}

/** Why there is no change to show, or no figures. */
export function unfairness({ unfair, first, last }: SiteFigures): string {
  if (unfair === 'stopped') return last ? `No figures after ${dayName(last)}` : ''
  if (unfair === 'started') return first ? `Figures start ${dayName(first, true)}` : ''
  if (unfair === 'gaps') return 'Some days are missing'
  return unfair === 'none' ? 'No figures for these dates' : ''
}

/** Why a site isn't in its group's total. */
export function whyLeft({ why, by }: LeftSite, name: (id: string) => string, figures: SiteFigures | null): string {
  const others = by.map(name).join(', ')
  if (why === 'inside') return `already counted in ${others}`
  if (why === 'overlaps') return `shares pages with ${others}`
  if (!figures && why !== 'waiting') return { stopped: 'its figures end before these dates do', started: 'its figures start after these dates do', gaps: 'some days are missing', none: 'no figures for these dates' }[why]
  if (why === 'waiting' || !figures) return figures?.state === 'counting' ? 'still being added up' : 'no figures yet'
  const said = unfairness({ ...figures, unfair: why }) || 'No figures for these dates'
  return said[0]!.toLowerCase() + said.slice(1)
}
