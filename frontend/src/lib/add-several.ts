// What is sent for each property when many sites are added at once (docs/decisions/0223).
import type { AboutProperty, Site, WorkspaceProperties } from './types'

/** How many properties Google is asked about at a time. */
export const AT_ONCE = 4

export type NewRow = {
  property: WorkspaceProperties['properties'][number]
  state: 'asking' | 'lost' | 'ready' | 'adding' | 'added'
  about: AboutProperty | null
  name: string
  country: string
  /** A site for each of its country folders, not one for all of it. */
  split: boolean
  on: boolean
  said: string
}
export const rowOf = (property: NewRow['property']): NewRow => ({ property, state: 'asking', about: null, name: '', country: '', split: false, on: true, said: '' })
export const named = (siteUrl: string) => siteUrl.replace(/^sc-domain:/, '').replace(/^https?:\/\//, '').replace(/\/$/, '')

const place = (home: string) => {
  const url = new URL(home)
  return url.hostname.replace(/^www\./, '') + url.pathname.replace(/\/$/, '')
}

/** By property, what has its address already: a site there is, or a property further up. A domain and an
 * address of the same website are two properties, and would make the same site twice. So would a country
 * folder that is also a property of its own. */
export function clashes(rows: NewRow[], sites: Site[]): Map<string, string> {
  const taken = new Map(sites.map((s) => [place(s.home), s.name]))
  const found = new Map<string, string>()
  const madeFirst = [...rows].sort((a, b) => Number(b.state === 'added') - Number(a.state === 'added'))
  for (const row of madeFirst) {
    const { property, about, state, on } = row
    if (!about) continue
    const places = sitesOf(row).map((s) => place(s.home))
    const take = () => places.forEach((at) => taken.set(at, named(property.site_url)))
    // Made a moment ago, so its twin is still left out when the rest are tried again.
    if (state === 'added') {
      take()
      continue
    }
    const by = places.map((at) => taken.get(at)).find(Boolean)
    if (by) found.set(property.site_url, by)
    else if (on) take()
  }
  return found
}

export const sitesOf = ({ about, name, country, split }: NewRow) => (!about ? [] : split ? about.folders : [{ name: name.trim(), home: about.home, country }])
export const bodyOf = (row: NewRow, figures: boolean) => ({
  sites: sitesOf(row), property: { level: row.property.level, site_url: row.property.site_url }, import_figures: figures,
})
