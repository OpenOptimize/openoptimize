// Google Analytics figures: a chart with a tile for each, how each moved, and one landing page beside its list.
import { useContext, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { Check, ExternalLink, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { timeShown, visitMoved, VISITS, visitShown, visitValue } from '@/lib/analytics'
import { api } from '@/lib/api'
import { lengthOf } from '@/lib/days'
import { plural, shortAddress } from '@/lib/sites'
import type { DayRange, PageVisits, Site, SiteSearch, VisitDay, VisitList, VisitMeasure, VisitPoint, VisitRow, Visits, VisitsAbout, VisitsBeside } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Uneven } from './bits'
import { named } from './LineChart'
import { NextStep, titleOf } from './Optimize'
import { Mark, Plot, type Line, type Moment } from './Plot'

export function VisitChange({ now, before, of, currency }: { now: Visits; before: Visits; of: VisitMeasure; currency: string }) {
  const change = visitMoved(now, before, of, currency)
  const uneven = useContext(Uneven)
  if (!change) return null
  // Compared with more or fewer days, so only a rate can have gained or lost.
  if (uneven && of !== 'engagement') return <span className="whitespace-nowrap text-[12.5px] tabular-nums text-muted-foreground">was {change.was}</span>
  return (
    <span title={`Was ${change.was}`} className={`whitespace-nowrap text-[12.5px] font-medium tabular-nums ${change.better ? 'text-good' : 'text-over'}`}>
      <span aria-hidden>{change.better ? '↑' : '↓'}</span>
      <span className="sr-only">{change.better ? 'better by ' : 'worse by '}</span>
      {change.by}
    </span>
  )
}

export function VisitFigure({ now, before, of, currency }: { now: Visits; before: Visits | null; of: VisitMeasure; currency: string }) {
  return (
    <>
      <span className="block">{visitShown(visitValue(now, of), of, currency)}</span>
      {before && <VisitChange now={now} before={before} of={of} currency={currency} />}
    </>
  )
}

const GRIDS: Record<number, string> = { 1: 'grid-cols-1', 2: 'grid-cols-2', 3: 'grid-cols-2 @min-[640px]:grid-cols-3', 4: 'grid-cols-2 @min-[640px]:grid-cols-4', 5: 'grid-cols-2 @min-[640px]:grid-cols-5' }

type ChartProps = { measures: VisitMeasure[]; now: Visits; before: Visits | null; points: VisitPoint[]; changing?: VisitDay[]; period: DayRange; compared: DayRange | null; currency: string; height: number; small?: boolean }

export function VisitsChart({ measures, now, before, points, changing = [], period, compared, currency, height, small = false }: ChartProps) {
  const [on, setOn] = useState<VisitMeasure[]>(['sessions', 'key_events'])
  const live = measures.filter((m) => on.includes(m))
  const drawn = live.length ? live : measures.slice(0, 1)
  const flip = (m: VisitMeasure) => {
    const next = drawn.includes(m) ? drawn.filter((o) => o !== m) : [...drawn, m]
    if (next.length) setOn(next)
  }
  const moments: Moment[] = [
    ...points.map((p) => ({ ...p, missing: p.now === null })),
    ...changing.map((c) => ({ start: c.day, end: c.day, before_start: null, before_end: null, part: false, changing: !c.missing, missing: c.missing })),
  ]
  const lines: Line[] = drawn.map((m) => ({
    id: m, label: VISITS[m].label, color: VISITS[m].color, most: m === 'engagement' ? 100 : undefined,
    now: [...points.map((p) => p.now && visitValue(p.now, m)), ...changing.map((c) => visitValue(c, m))],
    before: [...points.map((p) => p.before && visitValue(p.before, m)), ...changing.map(() => null)],
    shown: (v) => visitShown(v, m, currency),
    tick: (v) => (m === 'engagement' ? `${v}%` : visitShown(v, m, currency)),
  }))
  // An odd number leaves a gap at two to a row, so the first takes the whole of one.
  const wide = measures.length % 2 === 1 && measures.length > 1
  return (
    <section aria-label="Visits" className="min-w-0 overflow-hidden rounded-[12px] border">
      <div className={`grid gap-px border-b bg-border ${small ? (measures.length > 1 ? 'grid-cols-2' : '') : GRIDS[measures.length]}`}>
        {measures.map((m, n) => {
          const yes = drawn.includes(m)
          const about = VISITS[m]
          return (
            <button key={m} aria-pressed={yes} title={about.why} onClick={() => flip(m)} className={`flex min-w-0 flex-col justify-start px-4 py-3 text-left ${wide && n === 0 ? (small ? 'col-span-2' : 'col-span-2 @min-[640px]:col-span-1') : ''} ${yes ? 'bg-panel' : 'bg-muted text-muted-foreground hover:text-foreground'}`} style={{ boxShadow: yes ? `inset 0 3px 0 ${about.color}` : undefined }}>
              <span className="flex items-center gap-2 text-[12.5px] font-medium">
                <span aria-hidden className={`grid size-4 flex-none place-items-center rounded-[4px] ${yes ? '' : 'border border-muted-foreground'}`} style={yes ? { background: about.color, color: 'var(--panel)' } : undefined}>{yes && <Check className="size-3" strokeWidth={3} />}</span>
                <span className="truncate">{about.label}</span>
              </span>
              <span className="mt-1 flex flex-wrap items-baseline gap-x-2">
                <span className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{visitShown(visitValue(now, m), m, currency)}</span>
                {before && <VisitChange now={now} before={before} of={m} currency={currency} />}
              </span>
            </button>
          )
        })}
      </div>
      <div className="px-4 pb-3 pt-3">
        <Plot lines={lines} points={moments} height={height} />
        {(compared || changing.length > 0) && (
          <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-muted-foreground">
            <span className="flex items-center gap-2"><Mark color="currentColor" />{named(period)}</span>
            {compared && <span className="flex items-center gap-2"><Mark color="currentColor" look="dashed" />{named(compared)}</span>}
            {changing.length > 0 && <span className="flex items-center gap-2"><Mark color="currentColor" look="dotted" />May still change</span>}
          </div>
        )}
      </div>
    </section>
  )
}

/** One page's visits, wherever a page is shown. `name` is its address without `https://`. */
export function PageVisitsSection({ site, name, search }: { site: Site; name: string; search: SiteSearch }) {
  const asked = new URLSearchParams({ range: search.range, compare: search.compare || 'none', name }).toString()
  const { data, error, fresh, reload } = useLoad(() => api.get<PageVisits>(`/sites/${site.id}/visits/page?${asked}`), [site.id, asked])
  if (error) return <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>
  if (!data || !fresh) return <p className="text-muted-foreground">Loading…</p>
  return <PageVisitsBody data={data} period={data.period} compared={data.before_period} />
}

function PageVisitsBody({ data, period, compared }: { data: Pick<PageVisits, 'now' | 'before' | 'points' | 'measures' | 'currency' | 'channels' | 'sources' | 'events' | 'lacks'>; period: DayRange; compared: DayRange | null }) {
  const lack = (by: VisitList) => data.lacks.find((l) => l.by === by)
  return (
    <div className="space-y-6">
      <VisitsChart small measures={data.measures} now={data.now} before={data.before} points={data.points} period={period} compared={compared} currency={data.currency} height={150} />
      {data.now.time !== null && <p className="text-muted-foreground">The site was in view for <b className="font-semibold tabular-nums text-foreground">{timeShown(data.now.time)}</b> in an average visit that began here.</p>}
      <Split title="Channels" head="Channel" rows={data.channels} of="sessions" lack={lack('channels')} />
      <Split title="Sources" head="Source / medium" rows={data.sources} of="sessions" lack={lack('sources')} />
      <Split title="Key events" head="Event" rows={data.events} of="key_events" lack={lack('events')} />
    </div>
  )
}

/** What the figures beside search leave out, or nothing. */
export function VisitsLack({ about, period, compared, revenue }: { about: Pick<VisitsAbout, 'missing' | 'short' | 'revenue_unknown'> & { compared: boolean }; period: DayRange; compared: boolean; revenue: boolean }) {
  const all = about.missing >= lengthOf(period)
  const said = [
    all ? 'Google Analytics has no figures for these dates.' : about.missing > 0 && `Google Analytics has no figures for ${plural(about.missing, 'day')} of these dates, so its figures can be too low.`,
    !all && about.short > 0 && `On ${plural(about.short, 'day')} only some of the site’s properties are in, so figures can be too low.`,
    !all && compared && !about.compared && 'It hasn’t every day of both dates, so its figures aren’t compared.',
    !all && revenue && about.revenue_unknown && (about.revenue_unknown === 'hidden' ? 'The Google account can’t see revenue.' : 'Revenue came in more than one currency, so it isn’t added up.'),
  ].filter(Boolean)
  return said.length ? <p className="text-[12.5px] text-muted-foreground">{said.join(' ')}</p> : null
}

const BESIDE: VisitMeasure[] = ['sessions', 'key_events', 'revenue']
type Dates = { period: DayRange; before: DayRange | null }
function useBeside(site: Site, { period, before }: Dates, more: Record<string, string>, on = true) {
  const asked = new URLSearchParams({ start: period.start, end: period.end, ...(before && { before_start: before.start, before_end: before.end }), ...more }).toString()
  return useLoad(() => (on ? api.get<VisitsBeside>(`/sites/${site.id}/visits/beside?${asked}`) : Promise.resolve(null)), [site.id, asked, on])
}
const Failed = ({ error, again }: { error: Error; again: () => void }) => <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={again}>Try again</button></Notice>

/** One page's visits under its Search Console figures, on the same dates. Nothing for a site without a property. */
export function PageBeside({ site, page, period, before }: Dates & { site: Site; page: string }) {
  const { data, error, fresh, reload } = useBeside(site, { period, before }, { page })
  if (!error && fresh && !data?.connected) return null
  return (
    <section aria-label="Google Analytics" className="space-y-3 border-t pt-5">
      <div>
        <h3 className="font-medium">Google Analytics</h3>
        <p className="mt-0.5 text-[12.5px] text-muted-foreground">Visits that began on this page, from everywhere. Google doesn’t say which query a visit or a key event came from.</p>
      </div>
      {error ? <Failed error={error} again={() => void reload()} /> : !data || !fresh ? <p className="text-muted-foreground">Loading…</p> : data.queried ? <p className="text-muted-foreground">Google Analytics leaves out what follows the “?” in an address, so this page’s visits can’t be told from another’s.</p> : (
        <>
          <VisitsLack about={{ ...data, compared: !!data.before }} period={period} compared={!!before} revenue={data.measures.includes('revenue')} />
          {data.now && <PageVisitsBody data={{ ...data, now: data.now }} period={period} compared={data.before && before} />}
        </>
      )}
    </section>
  )
}

/** The site's visits under its Search Console chart, with the same days one above the other. */
export function SiteBeside({ site, period, before, until, narrowed, height }: Dates & { site: Site; until?: string; narrowed: boolean; height: number }) {
  const { data, error, fresh, reload } = useBeside(site, { period, before }, until ? { until } : {}, !narrowed)
  if (narrowed) return <Notice>Google Analytics can’t be narrowed to what is chosen here, so its figures are hidden. Clear the filters and choose web search to see them.</Notice>
  if (error) return <Failed error={error} again={() => void reload()} />
  if (!data) return <p className="text-muted-foreground">Loading…</p>
  if (!data.connected) return <Notice>This site has no Google Analytics property. <Link to="/settings/sites" className="font-semibold underline underline-offset-2">Choose one</Link></Notice>
  return (
    <section aria-label="Google Analytics" aria-busy={!fresh} className={`space-y-2 ${fresh ? '' : 'opacity-60'}`}>
      {data.now && <VisitsChart measures={BESIDE.filter((m) => data.measures.includes(m))} now={data.now} before={data.before} points={data.points} changing={data.changing} period={period} compared={data.before && before} currency={data.currency} height={height} />}
      <VisitsLack about={{ ...data, compared: !!data.before }} period={period} compared={!!before} revenue={data.measures.includes('revenue')} />
      <p className="text-[12.5px] text-muted-foreground">From Google Analytics: visits from everywhere, not only from Google Search. Its days are in the property’s time zone, and Search Console’s in Pacific time, so the two never match exactly. <Link to={`/sites/${site.id}/analytics`} className="underline underline-offset-2 hover:text-foreground">Open Analytics</Link></p>
    </section>
  )
}

const FEW = 10
function Split({ title, head, rows, of, lack }: { title: string; head: string; rows: VisitRow[]; of: 'sessions' | 'key_events'; lack?: PageVisits['lacks'][number] }) {
  const [all, setAll] = useState(false)
  if (lack?.absent) return <section><h3 className="mb-1 font-medium">{title}</h3><p className="text-muted-foreground">Google hasn’t given these for these dates.</p></section>
  if (!rows.length) return lack ? <section><h3 className="mb-1 font-medium">{title}</h3><p className="text-muted-foreground">None on the days that are in. {plural(lack.missing, 'day')} {lack.missing === 1 ? 'is' : 'are'} missing.</p></section> : null
  return (
    <section>
      <h3 className="mb-1 font-medium">{title}</h3>
      {lack && <p className="text-[12.5px] text-muted-foreground">{plural(lack.missing, 'day')} {lack.missing === 1 ? 'is' : 'are'} missing, so these can be too low.</p>}
      <table className="ev-table mt-0!">
        <thead><tr><th scope="col">{head}</th><th scope="col" className="n">{VISITS[of].label}</th></tr></thead>
        <tbody>{(all ? rows : rows.slice(0, FEW)).map((r) => <tr key={r.name}><td className="wrap-anywhere">{r.name || 'Unknown'}</td><td className="n">{visitShown(r.now[of], of)}</td></tr>)}</tbody>
      </table>
      {rows.length > FEW && <button className="mt-2 font-semibold underline underline-offset-2" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</button>}
    </section>
  )
}

export function VisitsPanel({ site, row, search, cut, over, close, onOptimize }: { site: Site; row: VisitRow; search: SiteSearch; cut: string; over: boolean; close: () => void; onOptimize: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => closer.current?.focus({ preventScroll: true }), [row.name])
  const address = shortAddress(row.address, site.home)
  const title = row.page ? titleOf(row.page, address) : address
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={`Details for ${title}`}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[400px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <div className="min-w-0 flex-1">
            <h2 className="wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{title}</h2>
            <a href={row.address} target="_blank" rel="noreferrer" className="mt-0.5 inline-flex max-w-full items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground"><span className="wrap-anywhere">{address}</span><ExternalLink aria-hidden className="size-3 flex-none" /></a>
          </div>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-5 px-5 pb-6">
          {row.page && <NextStep row={row.page} title={title} onOptimize={onOptimize} wide />}
          <p className="text-muted-foreground">Visits that began on this page{cut ? `, not only from ${cut}` : ''}.</p>
          <PageVisitsSection site={site} name={row.name} search={search} />
        </div>
      </aside>
    </>
  )
}
