import { useEffect, useSyncExternalStore } from 'react'
import { api } from './api'
import type { Numbers, SearchType, Site, Sites, SiteSearch } from './types'

// The workspace's sites, held once: the menu, the site screens and Settings all show them, and one
// added in Settings is in the menu at once. The menu asks for them; the rest only read.
type Held = { sites: Site[] | null; failed: boolean }
const NONE: Held = { sites: null, failed: false }
let held = NONE
let asked = 0
const watchers = new Set<() => void>()
const subscribe = (tell: () => void) => {
  watchers.add(tell)
  return () => watchers.delete(tell)
}
function hold(next: Held) {
  held = next
  for (const tell of watchers) tell()
}

export const holdSites = (sites: Site[]) => {
  asked++
  hold({ sites, failed: false })
}

/** Look again. A failure keeps what was there. */
export async function loadSites() {
  const at = ++asked
  try {
    const next = await api.get<Sites | null>('/sites')
    if (at === asked) hold({ sites: next?.sites ?? [], failed: false })
  } catch {
    if (at === asked) hold({ ...held, failed: true })
  }
}

/** For the menu, which is always there: asks when it opens, and again in another workspace. */
export function useLoadSites(workspace: string, on: boolean) {
  useEffect(() => {
    asked++
    hold(NONE)
    if (on) void loadSites()
  }, [workspace, on])
}

/** `sites` is null until they are known. */
export const useSites = (): Held => useSyncExternalStore(subscribe, () => held, () => NONE)

const LAST = 'openoptimize.site'
/** The site last looked at in this browser, so the menu keeps to it on every other screen. */
export function lastSite(): string {
  try {
    return localStorage.getItem(LAST) ?? ''
  } catch {
    return ''
  }
}
export function keepSite(id: string) {
  try {
    localStorage.setItem(LAST, id)
  } catch {
    // Private windows and full storage refuse. The default site is shown instead.
  }
}

/** The site the address names, or the last one looked at, or the default. */
export function siteFor(sites: Site[], id: string | undefined): Site | undefined {
  const by = (wanted: string | undefined) => sites.find((s) => s.id === wanted)
  return by(id) ?? by(lastSite()) ?? sites.find((s) => s.is_default) ?? sites[0]
}

/** An address as a person says it: only its path when it is on the site's own host. */
export function shortAddress(address: string, home: string): string {
  try {
    const url = new URL(address)
    const bare = (host: string) => host.replace(/^www\./, '')
    const path = decodeURI(url.pathname) + url.search
    return bare(url.host) === bare(new URL(home).host) ? path : url.host + path
  } catch {
    return address
  }
}

// --- figures ---------------------------------------------------------------------------------

export type Measure = 'clicks' | 'impressions' | 'ctr' | 'position'
export const MEASURES: Record<Measure, string> = { clicks: 'Clicks', impressions: 'Impressions', ctr: 'CTR', position: 'Position' }

/** Search Console's own names, so a figure can be looked for there. The short one is for beside the type it is a part of. */
export const TYPES: Record<SearchType, { name: string; short: string }> = {
  web: { name: 'Web: text-based', short: 'Web: text-based' },
  'web-ai': { name: 'Web: Generative AI', short: 'Generative AI' },
  multimodal: { name: 'Web: multimodal', short: 'Web: multimodal' },
  'multimodal-ai': { name: 'Multimodal: Generative AI', short: 'Generative AI' },
  image: { name: 'Image', short: 'Image' },
  video: { name: 'Video', short: 'Video' },
  news: { name: 'News', short: 'News' },
  discover: { name: 'Discover', short: 'Discover' },
  'discover-ai': { name: 'Discover: Generative AI', short: 'Generative AI' },
  'google-news': { name: 'Google News', short: 'Google News' },
}

export const count = (n: number) => n.toLocaleString('en-AU')
export const plural = (n: number, one: string, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`

/** A figure as it is drawn: CTR in percent. */
export const valueOf = (n: Numbers, m: Measure): number | null => (m === 'ctr' ? (n.ctr === null ? null : n.ctr * 100) : n[m])

export function shown(value: number | null, m: Measure): string {
  if (value === null) return '–'
  if (m === 'position') return value.toFixed(1)
  if (m === 'ctr') return `${value.toFixed(1)}%`
  return count(value)
}

/** How a figure moved, or null when it didn't or can't be said. `better` is up, but for a position. */
export function moved(now: Numbers, before: Numbers, m: Measure): { by: string; better: boolean; was: string } | null {
  const [a, b] = [valueOf(now, m), valueOf(before, m)]
  if (a === null || b === null) return null
  // As they are shown, or 4.04 to 3.96 would be a change nobody can see.
  const tenth = (n: number) => (m === 'ctr' || m === 'position' ? Math.round(n * 10) / 10 : n)
  const by = tenth(a) - tenth(b)
  if (Math.abs(by) < 0.05) return null
  return { by: shown(Math.abs(by), m), better: m === 'position' ? by < 0 : by > 0, was: shown(b, m) }
}

const dayOnly = (iso: string, year: boolean) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', timeZone: 'UTC', ...(year ? { year: 'numeric' as const } : {}) })
/** "3 Mar", or "3 Mar 2026". The days are Google's, so no time zone moves them. */
export const dayName = (iso: string, year = false) => dayOnly(iso, year)
/** "3 Mar to 30 Mar 2026", or one day. */
export const daysName = (start: string, end: string) =>
  start === end ? dayName(end, true) : `${dayName(start, start.slice(0, 4) !== end.slice(0, 4))} to ${dayName(end, true)}`

export const noFigures = (importing: boolean) => (importing ? 'Figures for these dates are still importing' : 'No figures for these dates')

/** The days whose figures never came in, and what that does to the rest. */
export const missingSaid = ({ days, first, last }: NonNullable<SiteSearch['missing']>) =>
  `${days === 1 ? `${daysName(first, last)} is missing` : `${plural(days, 'day')} between ${daysName(first, last).replace(' to ', ' and ')} are missing`}, so figures can be too low.`
