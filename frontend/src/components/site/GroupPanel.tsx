// One group beside the list: its figures over time, and what in it rises and falls.
import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { make, type Field, type Filter } from '@/lib/filters'
import { count, plural, shortAddress, type Measure } from '@/lib/sites'
import type { Performance, PerformanceTable, Site, SiteGroup, SiteSearch } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { evenly } from '@/lib/days'
import { Change } from './bits'
import { Marked } from './Marks'
import { PerformanceChart } from './PerformanceChart'

const MEASURES: Measure[] = ['clicks', 'impressions', 'ctr', 'position']
const MOST = 5

export function GroupPanel({ site, group, search, dates, over, round, compared, onEdit, close }: { site: Site; group: SiteGroup; /** Another one asks again. */ round: string; /** Not when a day is missing, as in the list. */ compared: boolean; search: SiteSearch | null; /** The dates in the address, which other screens read too. */ dates: Record<string, string>; over: boolean; onEdit: () => void; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => closer.current?.focus({ preventScroll: true }), [group.id])
  const page = group.kind === 'page'
  const within = make(page ? 'page_group' : 'query_group', 'is', group.id)
  const to = (screen: string, filter: Filter, more: Record<string, string> = {}) => `/sites/${site.id}/${screen}?${new URLSearchParams({ ...dates, ...more, filters: JSON.stringify([filter]) })}`
  const by = page ? 'pages' : 'queries'
  const asked = new URLSearchParams({ ...dates, filters: JSON.stringify([within]) }).toString()
  const ready = !!search?.period
  const { data, error, fresh, reload } = useLoad(() => (ready ? api.get<Performance>(`/sites/${site.id}/performance?${asked}`) : Promise.resolve(null)), [asked, ready, round])
  const chart = data?.chart ?? null
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={`Details for ${group.name}`}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[400px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <h2 className="min-w-0 flex-1 wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{group.name}</h2>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-6 px-5 pb-6">
          <div className="flex flex-wrap gap-2">
            {page && <Link className="btn max-sm:h-10" to={to('pages', within)}>See its pages</Link>}
            {ready && <Link className="btn max-sm:h-10" to={to('search-console', within, { by })}>{page ? 'See in Search Console' : 'See its queries'}</Link>}
            {group.can_change && <button className="btn max-sm:h-10" onClick={onEdit}>Edit</button>}
          </div>
          {error && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
          {ready && !error && (!data || !fresh) && <p className="text-muted-foreground">Loading…</p>}
          {ready && chart && fresh && !error && (chart.absent ? <p className="text-muted-foreground">Figures for this group aren’t imported yet.</p> : (
            <>
              <Marked site={site} days={{ start: search.period!.start, end: chart.changing.at(-1)?.day ?? search.period!.end }}><PerformanceChart small subject={{ title: group.name, hidden: page ? 'A page group' : 'A keyword group', site, missing: search.missing }} measures={MEASURES} now={chart.now} before={compared ? chart.before : null} points={compared ? chart.points : chart.points.map((p) => ({ ...p, before: null, before_start: null, before_end: null }))} changing={chart.changing} period={search.period!} compared={compared ? search.before : null} height={170} /></Marked>
              {compared && evenly(search) && <>
                <Movers site={site} title="Rising" show="growing" by={by} asked={asked} round={round} to={to} />
                <Movers site={site} title="Falling" show="declining" by={by} asked={asked} round={round} to={to} />
              </>}
            </>
          ))}
        </div>
      </aside>
    </>
  )
}

function Movers({ site, title, show, by, asked, round, to }: { site: Site; round: string; title: string; show: string; by: 'pages' | 'queries'; asked: string; to: (screen: string, filter: Filter, more?: Record<string, string>) => string }) {
  const { data, error } = useLoad(() => api.get<PerformanceTable>(`/sites/${site.id}/performance/table?${asked}&${new URLSearchParams({ by, show })}`), [asked, by, show, round])
  const on: Field = by === 'pages' ? 'address' : 'query'
  return (
    <section>
      <h3 className="mb-1 flex items-baseline gap-2 font-medium">{title}{data && data.total > 0 && <span className="font-normal tabular-nums text-muted-foreground">{count(data.total)}</span>}</h3>
      {error ? <p className="text-over">{error.message}</p>
        : !data ? <p className="text-muted-foreground">Loading…</p>
          : data.rows.length === 0 ? <p className="text-muted-foreground">None on these dates.</p>
            : (
              <ul className="divide-y">
                {data.rows.slice(0, MOST).map((row) => (
                  <li key={row.name} className="flex items-baseline gap-3 py-2">
                    <Link to={to('search-console', make(on, 'is', row.name), { by, open: row.name })} title={row.name} className="min-w-0 flex-1 truncate hover:underline">{by === 'pages' ? shortAddress(row.name, site.home) : row.name}</Link>
                    <span className="flex-none tabular-nums text-muted-foreground">{plural(row.now.clicks, 'click')} {row.before && <Change now={row.now} before={row.before} of="clicks" />}</span>
                  </li>
                ))}
              </ul>
            )}
    </section>
  )
}
