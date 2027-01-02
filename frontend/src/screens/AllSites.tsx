import { useState, type ReactNode } from 'react'
import { Link, Navigate } from 'react-router'
import { ChevronRight, Ellipsis, LayoutGrid, Pin, Plus, Rows3, Search } from 'lucide-react'
import { Head, Notice } from '@/components/Head'
import { SiteMark } from '@/components/SiteIcon'
import { Blank, Change, Figure, primary, SortBy, Uneven } from '@/components/site/bits'
import { Dates } from '@/components/site/Dates'
import { Legend } from '@/components/site/LineChart'
import { EditGroup, GroupTotal, PickGroup } from '@/components/site/SiteGroups'
import { NeedsAttention } from '@/components/site/NeedsAttention'
import { MoveSite } from '@/components/site/MoveSite'
import { Spark } from '@/components/site/Spark'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { linesOf, matching, overviewOf, sorted, SORTS, unfairness, type Line, type SortSites } from '@/lib/all-sites'
import { movesOf, type MoveOf } from '@/lib/site-moves'
import { api } from '@/lib/api'
import { evenly } from '@/lib/days'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, loadSites, MEASURES, plural, shown, useSites, type Measure } from '@/lib/sites'
import type { AllSites as Answer, Attention, Numbers, Site, SiteChoice, GroupOfSites } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const ALL: Measure[] = ['clicks', 'impressions', 'ctr', 'position']
type View = 'table' | 'cards'
const VIEW = 'openoptimize.all-sites'
const kept = (): View | null => {
  try {
    const view = localStorage.getItem(VIEW)
    return view === 'table' || view === 'cards' ? view : null
  } catch {
    return null
  }
}
const keep = (view: View) => {
  try {
    localStorage.setItem(VIEW, view)
  } catch {
    // Private windows and full storage refuse. It is only forgotten.
  }
}

export function AllSites() {
  const can = useCan()
  const { sites, failed } = useSites()
  // One site has nothing to choose from.
  if (sites?.length === 1) return <Navigate to={`/sites/${sites[0]!.id}/overview`} replace />
  if (sites?.length) return <List sites={sites} />
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="All sites" />
      {sites ? <Blank title="No sites yet">{can('manage') && <AddSite />}</Blank>
        : failed ? <Blank title="This didn’t load"><button className="btn" onClick={() => void loadSites()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>}
    </div>
  )
}

const AddSite = () => <Link to="/settings/sites?add=" className={primary}><Plus aria-hidden className="size-3.5" />Add site</Link>

function List({ sites }: { sites: Site[] }) {
  const manage = useCan()('manage')
  const phone = useNarrow(640)
  const [params, change] = useAddress()
  const [view, setView] = useState(kept)
  const [showHidden, setShowHidden] = useState(false)
  const [failed, setFailed] = useState('')
  const [moving, setMoving] = useState<Site | null>(null)
  const [editing, setEditing] = useState<GroupOfSites | 'new' | null>(null)
  const text = params.get('q') ?? ''
  const asked = new URLSearchParams()
  for (const key of ['range', 'compare', 'group']) if (params.get(key)) asked.set(key, params.get(key)!)

  const [every, setEvery] = useState<number | null>(null)
  const { data, error, fresh, reload, change: put } = useLoad(() => api.get<Answer>(`/all-sites?${asked}`), [asked.toString(), sites.length], every)
  const next = data?.sites.some((s) => s.state === 'counting') ? 3000 : data?.counting || data?.sites.some((s) => s.importing) ? 10_000 : null
  if (next !== every) setEvery(next)

  // Judged again once more figures are added up, when a group's sites change, and when a site is hidden or shown.
  const marks = [params.get('group') ?? '', data?.groups.find((g) => g.id === params.get('group'))?.sites.join(), data?.counting, data?.choices.filter((c) => c.hidden).map((c) => c.site_id).join()].join(' ')
  const first = useLoad(() => (manage ? api.get<Attention>(`/all-sites/attention${params.get('group') ? `?group=${params.get('group')}` : ''}`) : Promise.resolve(null)), [marks, manage, sites.length])

  const choose = async (site: Site, choice: Omit<SiteChoice, 'site_id'>) => {
    setFailed('')
    try {
      const choices = await api.put<SiteChoice[]>(`/all-sites/${site.id}/choice`, choice)
      put((d) => ({ ...d, choices }))
    } catch (e) {
      setFailed(e instanceof Error ? e.message : 'That didn’t save')
    }
  }

  const dates = data?.dates ?? null
  const even = evenly(dates)
  // A week beside a month would be a fall for nearly every site.
  const sorts = SORTS.filter(([s]) => s !== 'fall' || !dates || even)
  const sort: SortSites = manage ? sorts.find(([s]) => s === params.get('sort'))?.[0] ?? 'clicks' : 'name'
  const group = data?.groups.find((g) => g.id === params.get('group')) ?? null
  const all = linesOf(sites, data?.sites ?? [], data?.choices ?? []).filter((l) => !group || group.sites.includes(l.site.id))
  // A group's total counts every site in it, so all of them are listed.
  const hidden = group ? 0 : all.filter((l) => l.hidden).length
  // Looking for one by name finds it even when it is hidden.
  const lines = sorted(matching(all.filter((l) => !l.hidden || group || showHidden || text.trim()), text), sort)
  const cards = (view ?? (phone ? 'cards' : 'table')) === 'cards'
  const switchTo = (to: View) => {
    keep(to)
    setView(to)
  }
  const row = (line: Line): RowProps => ({ line, to: overviewOf(line.site.id, line.figures, dates), loaded: fresh, moves: movesOf(line.site.id, data?.moves ?? [], sites), move: manage && sites.length > 1 ? () => setMoving(line.site) : undefined, choose: (choice) => void choose(line.site, choice) })
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="All sites">
        {dates && <Dates search={{ ...dates, empty: [] }} asked={params} change={change} />}
        {/* A phone is for looking: the list comes first there, and Settings adds sites too. */}
        {manage && <span className="max-sm:hidden"><AddSite /></span>}
      </Head>
      <div className="flex flex-none flex-wrap items-center gap-2 px-6 pb-3 max-sm:px-4">
        <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:-order-1 max-sm:h-10 max-sm:basis-[calc(100%-96px)]">
          <Search aria-hidden className="size-3.5 flex-none" />
          <input value={text} onChange={(e) => change({ q: e.target.value })} placeholder="Search sites" aria-label="Search sites" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
        </label>
        {data && <PickGroup groups={data.groups} value={group} set={(id) => change({ group: id })} make={() => setEditing('new')} />}
        {group?.can_change && <button type="button" className="btn max-sm:h-10!" onClick={() => setEditing(group)}>Edit</button>}
        {manage && (
          <>
            <span className="flex max-sm:[&>span>span:first-child]:hidden"><SortBy value={sort} set={(s) => change({ sort: s === 'clicks' ? '' : s })} options={sorts} /></span>
            <span role="group" aria-label="Show as" className="seg ml-auto max-sm:-order-1">
              {([['table', 'Table', Rows3], ['cards', 'Cards', LayoutGrid]] as const).map(([v, label, Icon]) => (
                <button key={v} type="button" aria-label={label} title={label} aria-pressed={cards === (v === 'cards')} className="grid place-items-center max-sm:h-9!" onClick={() => switchTo(v)}><Icon className="size-4" /></button>
              ))}
            </span>
          </>
        )}
      </div>
      <div className={`min-h-0 flex-1 overflow-y-auto pb-4 ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
        <Uneven value={!!dates?.before && !even}>
          <div className="space-y-3 px-6 empty:hidden max-sm:px-4">
            {(error || failed) && <Notice tone="over">{failed || error!.message}{error && !failed && <button className="ml-3 font-medium underline underline-offset-2" onClick={() => (error.status === 404 ? change({ group: '' }) : void reload())}>{error.status === 404 ? 'See all sites' : 'Try again'}</button>}</Notice>}
            {first.error && !text.trim() && <Notice tone="over">What needs attention didn’t load. <button type="button" className="font-medium underline underline-offset-2" onClick={() => void first.reload()}>Try again</button></Notice>}
            {first.data && first.fresh && !text.trim() && <NeedsAttention found={first.data} sites={sites} />}
            {group && data?.total && fresh && <GroupTotal name={group.name} total={data.total} dates={dates} sites={sites} figures={data.sites} />}
            {manage && dates && sites.length > 1 && !text.trim() && <Link to={`/across${asked.size ? `?${asked}` : ''}`} className="flex w-fit items-center gap-1 text-muted-foreground hover:text-foreground max-sm:min-h-10">Compare searches and pages across {group ? 'this group' : 'all sites'}<ChevronRight aria-hidden className="size-3.5" /></Link>}
            {dates?.period && !(group && data?.total?.now) && <Legend period={dates.period} before={dates.before} />}
          </div>
          {lines.length === 0 ? <Blank title={text.trim() ? 'No sites match' : group ? 'No sites in this group' : 'Every site is hidden'} />
            : cards && manage ? <ul className="grid gap-3 px-6 pt-3 max-sm:px-4 sm:grid-cols-[repeat(auto-fill,minmax(284px,1fr))]">{lines.map((l) => <Card key={l.site.id} {...row(l)} />)}</ul>
              : <Table rows={lines.map(row)} figures={manage} phone={phone} />}
          {hidden > 0 && !text.trim() && <button type="button" className="mx-6 mt-3 text-muted-foreground hover:text-foreground max-sm:mx-4 max-sm:min-h-10" aria-expanded={showHidden} onClick={() => setShowHidden(!showHidden)}>{showHidden ? 'Hide hidden sites' : `Show ${plural(hidden, 'hidden site')}`}</button>}
        </Uneven>
      </div>
      {moving && <MoveSite site={moving} sites={sites} onClose={() => setMoving(null)} />}
      {editing && (
        <EditGroup
          key={editing === 'new' ? 'new' : editing.id} group={editing === 'new' ? null : editing} sites={sites} onClose={() => setEditing(null)}
          onSaved={(id) => {
            setEditing(null)
            // Another group is asked for by the address, and the same one has to be asked for again.
            if (id !== (params.get('group') ?? '')) change({ group: id })
            else void reload()
          }}
        />
      )}
    </div>
  )
}

type RowProps = { line: Line; to: string; loaded: boolean; moves: MoveOf[]; move?: () => void; choose: (choice: Omit<SiteChoice, 'site_id'>) => void }

function Table({ rows, figures, phone }: { rows: RowProps[]; figures: boolean; phone: boolean }) {
  const measures = phone ? ALL.slice(0, 1) : ALL
  const head = 'px-3 py-2 font-medium'
  return (
    <div className="px-3 max-sm:px-1">
      <table className="w-full text-left">
        <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
          <tr>
            <th scope="col" className={head}>Site</th>
            {figures && !phone && <th scope="col" className={`${head} max-lg:hidden`}>Clicks over time</th>}
            {figures && measures.map((m) => <th key={m} scope="col" className={`${head} text-right`}>{MEASURES[m]}</th>)}
            <th scope="col" className="w-10"><span className="sr-only">Options</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const { site, figures: f } = r.line
            return (
              <tr key={site.id} className="align-top hover:bg-muted [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]">
                <td className="px-3 py-2.5"><Name {...r} figures={figures} /></td>
                {figures && !phone && <td className="w-[180px] px-3 py-2.5 max-lg:hidden">{f && <Spark now={f.clicks} before={f.clicks_before} className="w-[156px]" />}</td>}
                {figures && measures.map((m) => <td key={m} className="px-3 py-2.5 text-right tabular-nums"><Said now={f?.now} before={f?.before} of={m} partial={f?.partial} /></td>)}
                <td className="py-2 pr-2 text-right"><Options {...r} /></td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Card(r: RowProps) {
  const f = r.line.figures
  return (
    <li className="min-w-0 rounded-[12px] border p-4">
      <div className="flex items-start gap-2"><div className="min-w-0 flex-1"><Name {...r} figures /></div><span className="-mr-2 -mt-1.5"><Options {...r} /></span></div>
      {f?.now && (
        <>
          <div className="my-3"><Spark now={f.clicks} before={f.clicks_before} className="w-full" /></div>
          <dl className="flex flex-wrap justify-between gap-x-3 gap-y-2">
            {ALL.map((m) => <div key={m}><dt className="text-[12.5px] text-muted-foreground">{MEASURES[m]}</dt><dd className="font-medium tabular-nums"><Said now={f.now} before={f.before} of={m} partial={f.partial} /></dd></div>)}
          </dl>
        </>
      )}
    </li>
  )
}

function Said({ now, before, of, partial }: { now?: Numbers | null; before?: Numbers | null; of: Measure; partial?: boolean }) {
  if (!now) return '–'
  if (!partial || (of !== 'clicks' && of !== 'impressions')) return <Figure now={now} before={before ?? null} of={of} />
  return (
    <>
      <span className="block" title="There could be more: some of these days are missing or cut short">{shown(now[of], of)}<span aria-hidden>+</span><span className="sr-only"> or more</span></span>
      {before && <Change now={now} before={before} of={of} />}
    </>
  )
}

function Name({ line: { site, figures: f, pinned }, to, loaded, moves, figures }: RowProps & { figures: boolean }) {
  return (
    <span className="flex items-start gap-2.5">
      <span className="mt-0.5 flex"><SiteMark site={site} size={22} /></span>
      <span className="min-w-0">
        <span className="flex items-center gap-1.5">
          <Link to={to} className="wrap-anywhere font-medium hover:underline">{site.name}</Link>
          {pinned && <Pin aria-label="Pinned" className="size-3 flex-none text-muted-foreground" />}
        </span>
        <span className="block wrap-anywhere text-[12.5px] text-muted-foreground">{site.home.replace(/^https?:\/\//, '').replace(/\/$/, '')}</span>
        {moves.map((m) => <Link key={m.id} to={`/moves/${m.id}`} className="block wrap-anywhere text-[12.5px] text-muted-foreground underline underline-offset-2 hover:text-foreground">{m.said}</Link>)}
        {figures && loaded && <Standing figures={f} />}
      </span>
    </span>
  )
}

/** What needs doing or is still going. Nothing when all is well. */
function Standing({ figures: f }: { figures: Line['figures'] }) {
  const line = (said: ReactNode) => <span className="block text-[12.5px] text-muted-foreground">{said}</span>
  const link = 'underline underline-offset-2'
  if (!f) return line(<Link to="/settings/sites" className={link}>Connect Search Console</Link>)
  if (f.problem) return line(<Link to="/settings/sites" title={f.problem} className={`font-medium text-over ${link}`}>Needs attention</Link>)
  if (f.importing) return line(f.days_total > 0 ? `Importing ${count(f.days_done)} of ${plural(f.days_total, 'day')}` : 'Importing')
  if (f.state === 'counting') return line('Calculating…')
  if (f.state !== 'ready') return line('No data yet')
  const why = unfairness(f)
  return why ? line(why) : null
}

function Options({ line: { site, pinned, hidden }, move, choose }: RowProps) {
  const [open, setOpen] = useState(false)
  const set = (choice: Omit<SiteChoice, 'site_id'>) => {
    setOpen(false)
    choose(choice)
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button type="button" aria-label={`Options for ${site.name}`} title="Options" className="tool tool-touch inline-grid" />}><Ellipsis className="size-[18px]" /></PopoverTrigger>
      <PopoverContent align="end" className="w-40 gap-0 p-1 text-[13.5px]">
        <button type="button" className="nav-item max-sm:h-10" onClick={() => set({ pinned: !pinned, hidden: false })}>{pinned ? 'Unpin' : 'Pin to top'}</button>
        <button type="button" className="nav-item max-sm:h-10" onClick={() => set({ pinned: false, hidden: !hidden })}>{hidden ? 'Unhide' : 'Hide'}</button>
        {move && <button type="button" className="nav-item max-sm:h-10" onClick={() => { setOpen(false); move() }}>Record a site move</button>}
      </PopoverContent>
    </Popover>
  )
}
