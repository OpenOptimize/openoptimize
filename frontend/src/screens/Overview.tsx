import { Fragment, useState, type ReactNode } from 'react'
import { SlidersHorizontal } from 'lucide-react'
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { ArrangeOverview } from '@/components/site/ArrangeOverview'
import { Blank, Change, primary, SiteHead, Uneven } from '@/components/site/bits'
import { evenly } from '@/lib/days'
import { SearchPicture } from '@/components/site/ChartPicture'
import { Dates } from '@/components/site/Dates'
import { ShareSite } from '@/components/site/ShareSite'
import { Legend, LineChart } from '@/components/site/LineChart'
import { Marked, MarksBar } from '@/components/site/Marks'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { reasonsLine } from '@/components/site/Reasons'
import { PerformanceChart } from '@/components/site/PerformanceChart'
import { SearchStatus } from '@/components/site/SearchStatus'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { arranged, type BoxName } from '@/lib/overview-boxes'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, MEASURES, noFigures, shortAddress, shown, valueOf, type Measure } from '@/lib/sites'
import type { Opportunity, OpportunityList, OverviewLayout, Performance, PerformanceRow, PerformanceTable, Site, SiteSummary } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const ALL: Measure[] = ['clicks', 'impressions', 'ctr', 'position']
/** A picture has no screen around it to say what its figures are. */
const IN_GOOGLE: Record<Measure, string> = { clicks: 'Clicks from Google Search', impressions: 'Impressions in Google Search', ctr: 'Click-through rate in Google Search', position: 'Average position in Google Search' }
const [BEST, QUERIES, MOVERS] = [5, 7, 5]
/** The others go side by side where there is room. */
const WIDE: BoxName[] = ['performance', 'each-figure']

export function Overview() {
  const can = useCan()
  return <WithSite>{(site) => (can('manage') ? <Figures key={site.id} site={site} /> : <Frame site={site}><Pages site={site} /></Frame>)}</WithSite>
}

function Frame({ site, side, children }: { site: Site; side?: ReactNode; children: ReactNode }) {
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Overview">{side}</SiteHead>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6 max-sm:px-4">{children}</div>
    </div>
  )
}

function Figures({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const phone = useNarrow(640)
  const [arranging, setArranging] = useState(false)
  const layout = useLoad(() => api.get<OverviewLayout>('/overview-layout'), [])
  // The usual boxes are better than none when a choice can't be read.
  const boxes = layout.data || layout.error ? arranged(layout.data?.boxes ?? []) : null
  const on = (name: BoxName) => !!boxes?.some((b) => b.name === name && b.shown)
  const [optimizing, setOptimizing] = useState<Opportunity | null>(null)
  const asked = new URLSearchParams()
  for (const key of ['range', 'compare']) if (params.get(key)) asked.set(key, params.get(key)!)
  const dates = asked.toString()
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<Performance>(`/sites/${site.id}/performance?${dates}`), [dates], moving ? 10_000 : null)
  const importing = data?.search.importing ?? false
  if (importing !== moving) setMoving(importing)

  // Every list is asked of the screen it leads to, so the two always agree. A box that is off asks nothing.
  const chart = data?.chart ?? null
  // Dates nothing is known of have no figures to show, and 0 would be wrong.
  const known = !!chart && !chart.absent
  const even = evenly(data?.search)
  // A comparison that never came in is no reason to call anything a gain or a loss.
  const moved = even && !!chart?.before
  const when = [dates, known, moved, data?.search.days_done]
  const table = (more: string, on = true) => (known && on ? api.get<PerformanceTable>(`/sites/${site.id}/performance/table?${dates && `${dates}&`}${more}`) : Promise.resolve(null))
  const best = useLoad(() => (chart && on('work') ? api.get<OpportunityList>(`/sites/${site.id}/opportunities`) : Promise.resolve(null)), [!!chart, on('work'), data?.search.days_done])
  const queries = useLoad(() => table('by=queries', on('queries')), [...when, on('queries')])
  const growing = useLoad(() => table('by=pages&show=growing', moved && on('gaining')), [...when, on('gaining')])
  const declining = useLoad(() => table('by=pages&show=declining', moved && on('losing')), [...when, on('losing')])

  if (!data || !boxes) {
    return (
      <Frame site={site}>
        {error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank> : <p className="text-muted-foreground">Loading…</p>}
      </Frame>
    )
  }
  if (data.search.state === 'connect') return <Frame site={site}><Pages site={site} connect /></Frame>
  const to = (more: string) => `/sites/${site.id}/search-console?${dates && `${dates}&`}${more}`
  const name = (row: PerformanceRow) => (row.page ? titleOf(row.page, shortAddress(row.page.address, site.home)) : shortAddress(row.name, site.home))
  const movers = (title: string, show: string, loaded: { data: PerformanceTable | null; error: Error | null }) => (
    <Panel title={title} to={to(`by=pages&show=${show}`)} loaded={loaded} empty="None">
      {loaded.data && loaded.data.rows.length > 0 && (
        <ul className="divide-y">
          {loaded.data.rows.slice(0, MOVERS).map((row) => (
            <li key={row.name} className="flex items-center gap-4 py-2.5">
              <Link to={to(`by=pages&show=${show}&open=${encodeURIComponent(row.name)}`)} title={row.name} className="min-w-0 flex-1 truncate font-medium hover:underline">{name(row)}</Link>
              <span className="text-right tabular-nums"><span className="sr-only">Clicks: </span>{count(row.now.clicks)}</span>
              <span className="w-12 text-right">{row.before && <Change now={row.now} before={row.before} of="clicks" />}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
  const box: Record<BoxName, (() => ReactNode) | null> = {
    performance: !known ? null : () => <PerformanceChart subject={{ title: 'Google Search performance', site, missing: data.search.missing, old: !fresh }} measures={ALL} now={chart!.now} before={chart!.before} points={chart!.points} period={data.search.period!} compared={data.search.before} height={phone ? 150 : 230} small={phone} more={to('')} />,
    'each-figure': !known ? null : () => (
      <>
        <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1"><Legend period={data.search.period!} before={data.search.before} /><MarksBar className="ml-auto max-sm:-ml-2" /></div>
        <div className="grid gap-4 md:grid-cols-2">
          {ALL.map((m) => (
            <section key={m} aria-label={MEASURES[m]} className="min-w-0 rounded-[12px] border p-4">
              <div className="-mr-1.5 -mt-1.5 flex items-center justify-between">
                <h2 className="font-medium text-muted-foreground"><Link to={to('')} className="hover:text-foreground">{MEASURES[m]}</Link></h2>
                <SearchPicture subject={{ title: IN_GOOGLE[m], site, missing: data.search.missing }} measures={[m]} now={chart!.now} before={chart!.before} points={chart!.points} period={data.search.period!} compared={data.search.before} />
              </div>
              <div className="mb-3 flex items-baseline gap-2">
                <b className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{shown(valueOf(chart!.now, m), m)}</b>
                {chart!.before && <Change now={chart!.now} before={chart!.before} of={m} />}
              </div>
              <LineChart points={chart!.points} of={m} />
            </section>
          ))}
        </div>
      </>
    ),
    work: () => (
      <Panel title="Pages to work on" note={data.search.range === '28' ? '' : 'Last 28 days'} to={`/sites/${site.id}/opportunities`} loaded={best} empty="Nothing needs work right now">
        {best.data && best.data.rows.length > 0 && (
          <ul className="divide-y">
            {best.data.rows.slice(0, BEST).map((row) => {
              const title = titleOf(row, shortAddress(row.address, site.home))
              return (
                <li key={row.id} className="flex items-center gap-4 py-2">
                  <Link to={`/sites/${site.id}/opportunities?open=${row.id}`} className="group min-w-0 flex-1">
                    <span className="block truncate font-medium group-hover:underline">{title}</span>
                    <span className="block truncate text-[12.5px] text-muted-foreground">{reasonsLine(row.why)}</span>
                  </Link>
                  <NextStep row={row} title={title} onOptimize={() => setOptimizing(row)} />
                </li>
              )
            })}
          </ul>
        )}
      </Panel>
    ),
    queries: !known ? null : () => (
      <Panel title="Top queries" to={to('')} loaded={queries} empty="Google anonymizes the queries for this site.">
        {queries.data && queries.data.rows.length > 0 && (
          <table className="ev-table mt-0!">
            <thead><tr><th scope="col">Query</th><th scope="col" className="n">Clicks</th><th scope="col" className="n">Impressions</th><th scope="col" className="n">Position</th></tr></thead>
            <tbody>
              {queries.data.rows.slice(0, QUERIES).map((row) => (
                <tr key={row.name}>
                  <td><Link to={to(`open=${encodeURIComponent(row.name)}`)} title={row.name} className="line-clamp-1 wrap-anywhere hover:underline">{row.name}</Link></td>
                  <td className="n">{count(row.now.clicks)}</td><td className="n">{count(row.now.impressions)}</td><td className="n">{shown(row.now.position, 'position')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    ),
    gaining: known && moved ? () => movers('Gaining clicks', 'growing', growing) : null,
    losing: known && moved ? () => movers('Losing clicks', 'declining', declining) : null,
  }
  const showing = boxes.filter((b) => b.shown && box[b.name])
  return (
    <Uneven value={!!data?.search.before && !even}><Frame
      site={site}
      side={chart && (
        <div className="flex min-w-0 flex-wrap items-center gap-2 max-sm:w-full max-sm:*:first:flex-1">
          <Dates search={data.search} asked={params} change={change} />
          <button type="button" className="btn max-sm:h-10!" aria-label="Customize" title="Customize" onClick={() => setArranging(true)}><SlidersHorizontal aria-hidden className="size-3.5" /><span className="max-sm:sr-only">Customize</span></button>
          <ShareSite site={site} start={{ range: data.search.range || '28', compare: data.search.compare || 'previous' }} />
        </div>
      )}
    >
      <div className={`space-y-4 ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
        {error && <Notice tone="over">{error.message}</Notice>}
        <SearchStatus search={data.search} none={!!chart && !known} />
        {!chart && <Pages site={site} />}
        {chart && !known && (importing || !data.search.missing) && <Notice>{noFigures(importing)}.</Notice>}
        {chart && data.search.period && (
          <Marked site={site} days={data.search.period}>
            <div className="grid gap-4 md:grid-cols-2">
              {showing.map(({ name }) => (WIDE.includes(name) ? <div key={name} className="@container min-w-0 md:col-span-2">{box[name]!()}</div> : <Fragment key={name}>{box[name]!()}</Fragment>))}
            </div>
            {!boxes.some((b) => b.shown) && <p className="text-muted-foreground">Every box is off. Turn some on with Customize.</p>}
            {known && !showing.length && boxes.some((b) => b.shown) && <p className="text-muted-foreground">There is nothing to compare these dates with.</p>}
          </Marked>
        )}
      </div>
      {arranging && <ArrangeOverview boxes={boxes} onClose={() => setArranging(false)} onSaved={(saved) => { layout.set(saved); setArranging(false) }} />}
      {optimizing && best.data && <OptimizeDialog site={site} row={optimizing} title={titleOf(optimizing, shortAddress(optimizing.address, site.home))} cost={best.data.cost} paid={best.data.cost_paid} close={() => setOptimizing(null)} />}
    </Frame></Uneven>
  )
}

function Panel({ title, note, to, loaded, empty, children }: { title: string; note?: string; to: string; loaded: { data: { rows: unknown[] } | null; error: Error | null }; empty: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="min-w-0 rounded-[12px] border p-4">
      <div className="mb-1 flex items-baseline gap-3">
        <h2 className="mr-auto text-[15px] font-semibold">{title}</h2>
        {note && <span className="text-[12.5px] text-muted-foreground">{note}</span>}
        {!!loaded.data?.rows.length && <Link to={to} aria-label={`See all: ${title}`} className="text-muted-foreground hover:text-foreground">See all</Link>}
      </div>
      {children || <p className="py-2.5 text-muted-foreground">{loaded.error ? loaded.error.message : loaded.data ? empty : 'Loading…'}</p>}
    </section>
  )
}

/** What there is to say of a site without its figures. */
function Pages({ site, connect = false }: { site: Site; connect?: boolean }) {
  const { data, error, reload } = useLoad(() => api.get<SiteSummary>(`/sites/${site.id}/summary`), [site.id])
  if (!data) return error ? <Blank title="This didn’t load"><button className="btn" onClick={() => void reload()}>Try again</button></Blank> : <p className="text-muted-foreground">Loading…</p>
  const list = `/sites/${site.id}/pages`
  const scored = `${list}?filters=${encodeURIComponent(JSON.stringify([{ on: 'score', operator: 'at_least', value: '0', to: '' }]))}`
  return (
    <div className="space-y-4">
      {connect && (
        <section className="flex flex-wrap items-center gap-3 rounded-[12px] border p-4">
          <h2 className="mr-auto text-[15px] font-semibold">See how this site does on Google</h2>
          <Link to="/settings/sites" className={primary}>Connect Search Console</Link>
        </section>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {([['Pages found', data.pages, list], ['Pages scored', data.scored, scored]] as const).map(([label, n, to]) => (
          <section key={label} aria-label={label} className="rounded-[12px] border p-4">
            <h2 className="font-medium text-muted-foreground"><Link to={to} className="hover:text-foreground">{label}</Link></h2>
            <b className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{count(n)}</b>
          </section>
        ))}
      </div>
    </div>
  )
}
