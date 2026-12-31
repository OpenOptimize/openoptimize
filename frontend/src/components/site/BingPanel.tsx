// One search or one page beside the Bing table: its figures over time, and what it goes with.
import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { count, plural, shortAddress, shown } from '@/lib/sites'
import type { BingDetail, Site, SiteSearch } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { PerformanceChart } from './PerformanceChart'

/** Where a page of the site's is looked at and worked on. */
export const pageLink = (site: Site, address: string, id: string) => `/sites/${site.id}/pages?${new URLSearchParams({ q: address, open: id })}`
const action = 'btn flex-none max-sm:h-10'

export function BingPanel({ more, site, by, name, asked, search, over, close }: { more: string; site: Site; by: 'queries' | 'pages'; name: string; asked: string; search: SiteSearch; over: boolean; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => closer.current?.focus({ preventScroll: true }), [name])
  const { data, error, fresh, reload } = useLoad(() => api.get<BingDetail>(`/sites/${site.id}/bing/performance/one?${asked}&${new URLSearchParams({ by, name })}`), [by, name, asked])
  const title = by === 'pages' ? shortAddress(name, site.home) : name
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={`Details for ${title}`}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[400px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <h2 className="min-w-0 flex-1 wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{title}</h2>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-6 px-5 pb-6">
          {error && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
          {!error && (!data || !fresh) && <p className="text-muted-foreground">Loading…</p>}
          {data && fresh && !error && (
            <>
              {by === 'pages' && (
                <div className="flex flex-wrap gap-2">
                  {data.page_id && <Link className={action} to={pageLink(site, data.page_address ?? name, data.page_id)}>Open page</Link>}
                  <a className={action} href={name} target="_blank" rel="noreferrer">Visit</a>
                </div>
              )}
              {data.now && (
                <p className="tabular-nums text-muted-foreground">{plural(data.now.clicks, 'click')}, {plural(data.now.impressions, 'impression')}{data.now.position !== null && `, position ${shown(data.now.position, 'position')}`}</p>
              )}
              {data.points.length > 0 && <PerformanceChart small subject={{ title, hidden: by === 'pages' ? 'One page' : 'One query', source: 'Bing Webmaster Tools', site, about: more ? [`All of ${more}`] : [], hiddenAbout: more ? ['Takes in more than this site'] : [], missing: search.missing, old: !fresh }} measures={['clicks', 'impressions', 'ctr']} now={data.now!} before={null} points={data.points} period={search.period!} compared={null} height={170} />}
              {data.rows.length === 0 ? <p className="text-muted-foreground">Bing lists no {by === 'pages' ? 'queries for this page' : 'pages for this query'} on these dates.</p> : (
                <section>
                  <h3 className="mb-1 font-medium">{by === 'pages' ? 'Queries' : 'Pages shown'}</h3>
                  <ul className="divide-y">
                    {data.rows.map((row) => (
                      <li key={row.name} className="flex items-center gap-3 py-2.5">
                        <span className="min-w-0 flex-1">
                          {by === 'pages' ? <span className="block wrap-anywhere font-medium">{row.name}</span>
                            : <a href={row.name} target="_blank" rel="noreferrer" title={row.name} className="block truncate font-medium hover:underline">{shortAddress(row.name, site.home)}</a>}
                          <span className="block text-[12.5px] tabular-nums text-muted-foreground">{count(row.now.clicks)} {row.now.clicks === 1 ? 'click' : 'clicks'}, {plural(row.now.impressions, 'impression')}{row.now.position !== null && `, position ${shown(row.now.position, 'position')}`}</span>
                        </span>
                        {row.page_id && <Link className={action} to={pageLink(site, row.page_address ?? row.name, row.page_id)}>Open page</Link>}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </>
          )}
        </div>
      </aside>
    </>
  )
}
