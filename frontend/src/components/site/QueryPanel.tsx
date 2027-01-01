// One query beside the table: its figures over time and the pages Google showed for it.
import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { plural, shortAddress, type Measure } from '@/lib/sites'
import type { QueryDetail, Site, SitePageRow, SiteSearch } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Follow } from './Following'
import { NextStep, titleOf } from './Optimize'
import { PerformanceChart } from './PerformanceChart'

export function QueryPanel({ site, query, asked, search, measures, about, hiddenAbout, old, over, why, follow, onOptimize, close }: { site: Site; query: string; asked: string; search: SiteSearch; measures: Measure[]; about: string[]; hiddenAbout: string[]; old: boolean; over: boolean; why?: ReactNode; follow?: ReactNode; onOptimize: (page: SitePageRow) => void; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => closer.current?.focus({ preventScroll: true }), [query])
  const { data, error, fresh, reload } = useLoad(() => api.get<QueryDetail>(`/sites/${site.id}/performance/query?${asked}&${new URLSearchParams({ text: query })}`), [query, asked])
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={`Details for ${query}`}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[400px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <h2 className="min-w-0 flex-1 wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{query}</h2>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-6 px-5 pb-6">
          {follow ?? <Follow key={query} site={site.id} search={query} />}
          {why}
          {error && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
          {!error && (!data || !fresh) && <p className="text-muted-foreground">Loading…</p>}
          {data && fresh && !error && (
            <>
              <PerformanceChart small subject={{ title: query, hidden: 'One query', site, about, hiddenAbout, missing: search.missing, old }} measures={measures} now={data.now} before={data.before} points={data.points} period={search.period!} compared={search.before} height={170} />
              {data.pages.length > 0 && (
                <section>
                  <h3 className="mb-1 font-medium">Pages shown</h3>
                  <ul className="divide-y">
                    {data.pages.map((row) => {
                      const address = shortAddress(row.name, site.home)
                      const title = row.page ? titleOf(row.page, address) : address
                      return (
                        <li key={row.name} className="flex items-center gap-3 py-2.5">
                          <span className="min-w-0 flex-1">
                            <a href={row.name} target="_blank" rel="noreferrer" title={row.name} className="block truncate font-medium hover:underline">{title}</a>
                            <span className="block text-[12.5px] tabular-nums text-muted-foreground">{plural(row.now.clicks, 'click')}, {plural(row.now.impressions, 'impression')}</span>
                          </span>
                          {row.page && <NextStep row={row.page} title={title} onOptimize={() => onOptimize(row.page!)} />}
                        </li>
                      )
                    })}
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
