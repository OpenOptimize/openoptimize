import { useRef, useState, type ReactNode } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router'
import { X } from 'lucide-react'
import { AlertPanel } from '@/components/alerts/AlertPanel'
import { Actions, Level, Moved, when, type Mark } from '@/components/alerts/bits'
import { Checks } from '@/components/alerts/Checks'
import { Head, Notice } from '@/components/Head'
import { Blank, Foot, Pick, SiteHead } from '@/components/site/bits'
import { WithSite } from '@/components/site/WithSite'
import { SiteMark } from '@/components/SiteIcon'
import { LEVELS, loadCounts } from '@/lib/alerts'
import { api, ApiError } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, dayName, plural, shortAddress, useSites } from '@/lib/sites'
import type { AlertList, AlertRow, AlertStatus, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const STATUSES: [AlertStatus, string][] = [['open', 'Open'], ['snoozed', 'Snoozed'], ['resolved', 'Resolved'], ['dismissed', 'Dismissed']]
const NONE: Record<AlertStatus, string> = { open: 'Nothing needs a look', snoozed: 'Nothing is snoozed', resolved: 'Nothing is resolved yet', dismissed: 'Nothing is dismissed' }

const Refused = () => <div className="card h-full"><Blank title="Only owners and admins can see Alerts"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>

/** Alerts for one site. */
export function Alerts() {
  const can = useCan()
  if (!can('manage')) return <Refused />
  return <WithSite>{(site) => <OfSite key={site.id} site={site} />}</WithSite>
}

function OfSite({ site }: { site: Site }) {
  const [params, setParams] = useSearchParams()
  const { sites } = useSites()
  const settings = params.get('tab') === 'settings'
  const tabs = (
    <span className="seg" role="group" aria-label="Alerts or settings">
      {([[false, 'Alerts'], [true, 'Settings']] as const).map(([v, label]) => <button key={label} aria-pressed={settings === v} className="max-sm:h-9!" onClick={() => setParams(v ? { tab: 'settings' } : {})}>{label}</button>)}
    </span>
  )
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Alerts">{(sites?.length ?? 0) > 1 && <Link to="/alerts" className="btn max-sm:h-10">All sites</Link>}{tabs}</SiteHead>
      {settings ? <Checks site={site} /> : <List sites={[site]} site={site} />}
    </div>
  )
}

/** Alerts for every site, in one list. */
export function AllAlerts() {
  const can = useCan()
  const { sites } = useSites()
  if (!can('manage')) return <Refused />
  if (sites?.length === 1) return <Navigate to={`/sites/${sites[0]!.id}/alerts`} replace />
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="Alerts for all sites" />
      {!sites ? <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p> : <List sites={sites} />}
    </div>
  )
}

function List({ sites, site }: { sites: Site[]; site?: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const status = (STATUSES.find(([s]) => s === get('status'))?.[0] ?? 'open')
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set())
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [changed, setChanged] = useState(0)
  const over = useNarrow(1280)
  const asked = new URLSearchParams({ status })
  for (const key of ['severity', 'check', 'page']) if (get(key)) asked.set(key, get(key))
  const of = site?.id ?? get('site')
  if (of) asked.set('site', of)
  const { data, error, fresh, reload } = useLoad(() => api.get<AlertList>(`/alerts?${asked}`), [asked.toString()])
  const open = get('open')
  const opener = useRef<HTMLElement | null>(null)
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const turn = (next: Record<string, string>) => {
    setTicked(new Set())
    change({ ...next, open: '', page: '' })
  }
  const mark = async (ids: string[], to: AlertStatus, until?: string) => {
    setBusy(true)
    setProblem('')
    try {
      await api.post('/alerts/mark', { alerts: ids, status: to, ...(until && { until }) })
      setTicked(new Set())
      setChanged((n) => n + 1)
      void loadCounts()
      await reload()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  const several: Mark = (to, until) => void mark([...ticked], to, until)
  const narrowed = !!get('severity') || !!get('check') || (!site && !!get('site'))
  if (!data) return error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank> : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
  const checks = Object.entries(data.checks)
  return (
    <>
      <div className="flex-none space-y-3 px-6 pb-3 max-sm:px-4">
        {(error || problem) && <Notice tone="over">{problem || error!.message}</Notice>}
        <div className="flex min-h-8 flex-wrap items-center gap-2">
          {ticked.size > 0 ? (
            <>
              <b className="mr-1 font-semibold" role="status">{count(ticked.size)} selected</b>
              <Actions status={status} busy={busy} mark={several} over={data.rows.every((r) => !ticked.has(r.id) || r.over)} />
              <button aria-label="Clear selection" className="tool tool-touch" onClick={() => setTicked(new Set())}><X className="size-4" /></button>
            </>
          ) : (
            <>
              <Pick label="Status" value={status} set={(s) => turn({ status: s === 'open' ? '' : s })} options={STATUSES.map(([s, name]) => [s, `${name} (${count(data.counts[s])})`])} />
              <Pick label="Level" value={get('severity')} set={(severity) => turn({ severity })} options={[['', 'All levels'], ...Object.entries(LEVELS)]} />
              {(checks.length > 1 || get('check')) && <Pick label="Kind" value={get('check')} set={(check) => turn({ check })} options={[['', 'All kinds'], ...checks]} className="max-w-[240px]" />}
              {!site && <Pick label="Site" value={get('site')} set={(id) => turn({ site: id })} options={[['', 'All sites'], ...sites.map((s): [string, string] => [s.id, s.name])]} className="max-w-[220px]" />}
            </>
          )}
        </div>
        {site && status === 'open' && data.waiting.length > 0 && <Waiting site={site} list={data.waiting} />}
      </div>
      <div className="flex min-h-0 flex-1">
        <div className={`min-w-0 flex-1 overflow-auto ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
          {data.rows.length > 0 ? (
            <ul className="px-3 pb-4 max-sm:px-1">
              {data.rows.map((row) => (
                <Row
                  key={row.id} row={row} home={sites.find((s) => s.id === row.site)?.home ?? ''} site={site ? undefined : sites.find((s) => s.id === row.site)} open={row.id === open} ticked={ticked.has(row.id)}
                  tick={(on) => setTicked((old) => { const next = new Set(old); if (on) next.add(row.id); else next.delete(row.id); return next })}
                  show={(from) => { opener.current = from; change({ open: row.id }) }}
                />
              ))}
            </ul>
          ) : narrowed ? <Blank title="No alerts match"><button className="btn" onClick={() => turn({ severity: '', check: '', site: '' })}>Clear</button></Blank>
            : <None status={status} site={site} data={data} />}
        </div>
        {open && <AlertPanel id={open} sites={sites} one={!!site} changed={changed} over={over} busy={busy} mark={(to, until) => void mark([open], to, until)} close={close} />}
      </div>
      <Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />
    </>
  )
}

/** The pages or searches it is about, which say more than how it was found. */
function behind(row: AlertRow, home: string) {
  const more = row.items_total - row.names.length
  return row.names.map((n) => shortAddress(n, home)).join(', ') + (more > 0 ? ` and ${count(more)} more` : '')
}

function Row({ row, home, site, open, ticked, tick, show }: { row: AlertRow; home: string; site?: Site; open: boolean; ticked: boolean; tick: (on: boolean) => void; show: (from: HTMLElement) => void }) {
  return (
    <li className={`flex items-start gap-3 rounded-[10px] px-3 py-3 ${open ? 'bg-muted' : 'hover:bg-muted'}`}>
      <input type="checkbox" aria-label={`Select ${row.title}`} className="mt-0.5 size-4 flex-none accent-(--brand)" checked={ticked} onChange={(e) => tick(e.target.checked)} />
      <button className="min-w-0 flex-1 text-left" aria-expanded={open} onClick={(e) => show(e.currentTarget)}>
        <span className="block wrap-anywhere font-medium">{row.title}</span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12.5px] text-muted-foreground">
          <Level of={row.severity} />
          {site && <span className="inline-flex items-center gap-1.5"><SiteMark site={site} size={14} />{site.name}</span>}
          {row.figure && <Moved of={row.figure} named />}
          <span className="whitespace-nowrap">{when(row)}</span>
        </span>
        <span className="mt-1 line-clamp-2 wrap-anywhere text-muted-foreground">{row.names.length > 0 ? behind(row, home) : row.what}</span>
      </button>
    </li>
  )
}

/** Checks that have no answer, so that a short list is never read as all being well. */
function Waiting({ site, list }: { site: Site; list: AlertList['waiting'] }) {
  const reasons = [...new Set(list.map((w) => w.why))]
  return (
    <p className="text-[12.5px] text-muted-foreground">
      {plural(list.length, 'check')} can’t answer yet. {reasons.length === 1 ? reasons[0] : <Link to={`/sites/${site.id}/alerts?tab=settings`} className="underline underline-offset-2 hover:text-foreground">See why</Link>}
    </p>
  )
}

function None({ status, site, data }: { status: AlertStatus; site?: Site; data: AlertList }) {
  let said: ReactNode = null
  if (status === 'open' && site) {
    if (data.checked) said = <p className="text-muted-foreground">Checked with the figures up to {dayName(data.checked, true)}.</p>
    else if (data.waiting.length === 0) return <Blank title="No alerts yet"><p className="text-muted-foreground">Alerts start once the site has figures from Search Console.</p><Link to="/settings/sites" className="btn">Site settings</Link></Blank>
  }
  return <Blank title={NONE[status]}>{said}</Blank>
}
