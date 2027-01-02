// How a move to another site went, and which pages haven't come across (docs/decisions/0224).
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { Ellipsis } from 'lucide-react'
import { Head, Notice } from '@/components/Head'
import { Blank, Foot } from '@/components/site/bits'
import { MoveChart } from '@/components/site/MoveChart'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api } from '@/lib/api'
import { changed, clicksNow, pageNow, progress, stateOf } from '@/lib/site-moves'
import { useAddress, useTitle } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, dayName, daysName, plural, shortAddress, useSites } from '@/lib/sites'
import type { MovedPage, MoveReport, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const FOUND_BY = { redirect: 'its redirect', person: 'being joined to it under Changes, so check that it redirects there too', address: 'having the same URL' }

export function SiteMoveScreen() {
  const { id = '' } = useParams()
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins see how a move went" /></div>
  return <Report key={id} id={id} />
}

function Report({ id }: { id: string }) {
  const { sites } = useSites()
  const [params, change] = useAddress()
  const show = params.get('show') === 'all' ? 'all' : 'left'
  const page = Math.max(1, Number(params.get('page')) || 1)
  const { data, error, fresh, reload } = useLoad(() => api.get<MoveReport>(`/site-moves/${id}?show=${show}&page=${page}`), [id, show, page])
  const site = (of?: string) => sites?.find((s) => s.id === of)
  const [old, next] = [site(data?.move.old), site(data?.move.new)]
  const title = old && next ? `${old.name} to ${next.name}` : 'Site move'
  useTitle(title)
  if (!data || !old || !next) {
    return (
      <div className="card flex h-full flex-col overflow-hidden"><Head title="Site move" />
        {error ? <Blank title={error.status === 404 ? 'That move is gone' : 'This didn’t load'}>{error.status === 404 ? <Link to="/sites" className="btn">See all sites</Link> : <button className="btn" onClick={() => void reload()}>Try again</button>}</Blank> : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>}
      </div>
    )
  }
  const waiting = data.waiting.flatMap((w) => site(w) ?? [])
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title={title} />
      <div className={`min-h-0 flex-1 space-y-5 overflow-y-auto px-6 pb-6 max-sm:px-4 ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
        <p className="-mt-2 flex items-center gap-1 text-muted-foreground">Moved {dayName(data.move.moved_on, true)}<Options id={id} movedOn={data.move.moved_on} saved={() => void reload()} /></p>
        {error && <Notice tone="over">{error.message}</Notice>}
        {data.shared && <Notice tone="over">These sites now share pages, so clicks would be counted twice. <Link to="/settings/sites" className="font-medium underline underline-offset-2">Change what one of them covers</Link></Notice>}
        {waiting.length > 0 && data.counting && <Notice>Data is still being added up. <button type="button" className="font-medium underline underline-offset-2" onClick={() => void reload()}>Refresh</button></Notice>}
        {waiting.length > 0 && !data.counting && <Notice>No data yet for {waiting.map((s) => s.name).join(' and ')}. <Link to={`/sites/${waiting[0]!.id}/search-console`} className="font-medium underline underline-offset-2">Open Search Console</Link></Notice>}
        {data.before && <Clicks data={data} old={old} next={next} also={data.also.flatMap((s) => site(s)?.name ?? [])} split={data.split.flatMap((s) => site(s)?.name ?? [])} />}
        {data.points.length > 0 && <MoveChart points={data.points} movedOn={data.move.moved_on} names={{ old: old.name, new: next.name }} />}
        {data.before && (
          <section aria-labelledby="pages" className="min-w-0">
            <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-2">
              <h2 id="pages" className="mr-auto min-w-0"><span className="block font-semibold">Pages</span><span className="text-[12.5px] text-muted-foreground">{progress(data)}</span></h2>
              <span role="group" aria-label="Pages to show" className="seg">
                {([['left', 'Not moved yet'], ['all', 'All']] as const).map(([v, label]) => <button key={v} type="button" aria-pressed={show === v} className="max-sm:h-9!" onClick={() => change({ show: v === 'all' ? v : '', page: '' })}>{label}</button>)}
              </span>
            </div>
            {data.unread > 0 && (
              <p className="mb-2 text-[12.5px] text-muted-foreground">
                {plural(data.unread, 'page without a new one hasn’t', 'pages without a new one haven’t')} been read since the move, so a redirect may be missed here. <Link to={`/sites/${old.id}/pages`} className="underline underline-offset-2 hover:text-foreground">Read the old site’s pages</Link>
              </p>
            )}
            {data.pages.length ? <Pages rows={data.pages} old={old} next={next} has={data.clicks_old !== null || data.clicks_new !== null} /> : <p className="border-t py-4 text-muted-foreground">{show === 'left' && data.clicks_new !== null && data.clicks_before !== null && Object.keys(data.counts).length > 0 ? 'Google now shows the new URL for every old page.' : 'None'}</p>}
          </section>
        )}
      </div>
      <Foot total={data.total} page={data.page} size={data.size} set={(n) => change({ page: n > 1 ? String(n) : '' })} />
    </div>
  )
}

function Clicks({ data, old, next, also, split }: { data: MoveReport; old: Site; next: Site; also: string[]; split: string[] }) {
  const now = clicksNow(data)
  const by = changed(data.clicks_before, now)
  const box = (label: ReactNode, value: number | null, note?: ReactNode) => (
    <div className="min-w-0"><dt className="wrap-anywhere text-[12.5px] text-muted-foreground">{label}</dt><dd><b className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{value === null ? '–' : count(value)}</b>{note && <span className="block text-[12.5px] text-muted-foreground">{note}</span>}</dd></div>
  )
  return (
    <section aria-label="Clicks" className="rounded-[12px] border p-4">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {box('Clicks before', data.clicks_before, daysName(data.before!.start, data.before!.end))}
        {box('Both sites now', now, data.now ? <>{daysName(data.now.start, data.now.end)}{by && <span className="block font-medium text-foreground">{by}</span>}</> : 'No full days since the move yet')}
        {box(next.name, data.clicks_new)}
        {box(old.name, data.clicks_old)}
      </dl>
      {(data.last_year !== null || data.partial || also.length > 0 || split.length > 0) && (
        <p className="mt-3 text-[12.5px] text-muted-foreground">
          {data.last_year !== null && (data.last_year === 0 ? 'Clicks were the same between these dates a year before. ' : `Between the same dates a year before, clicks ${data.last_year < 0 ? 'fell' : 'rose'} ${count(Math.abs(data.last_year))}%. `)}
          {data.partial && 'There could be more: some days are missing or cut short. '}
          {also.length > 0 && `${also.join(' and ')} moved to ${next.name} too, so its clicks include theirs. `}
          {split.length > 0 && `${old.name} also moved to ${split.join(' and ')}, whose clicks aren’t counted here.`}
        </p>
      )}
    </section>
  )
}

function Pages({ rows, old, next, has }: { rows: MovedPage[]; old: Site; next: Site; has: boolean }) {
  const open = (site: Site, address: string) => `/sites/${site.id}/search-console?by=pages&open=${encodeURIComponent(address)}`
  const head = 'px-2 py-2 font-medium first:pl-0 last:pr-0'
  const cell = 'px-2 py-2.5 first:pl-0 last:pr-0'
  return (
    <table className="w-full text-left">
      <thead className="border-b text-[12.5px] text-muted-foreground">
        <tr>
          <th scope="col" className={head}>Old page</th>
          <th scope="col" className={`${head} text-right`}><span className="sr-only">Clicks </span>Before</th>
          {has && <th scope="col" className={`${head} text-right`}><span className="sr-only">Clicks </span>Now</th>}
          <th scope="col" className={`${head} max-sm:hidden`}>New page</th>
        </tr>
      </thead>
      <tbody className="divide-y">
        {rows.map((row) => {
          const where = (
            <>
              <span className={row.state === 'across' || row.state === 'waiting' ? '' : 'font-medium text-over'}>{stateOf(row)}</span>
              {row.to && row.state === 'elsewhere' && <span title={row.to} className="block wrap-anywhere text-muted-foreground">{row.to.replace(/^https?:\/\//, '')}</span>}
              {row.to && row.state !== 'home' && row.state !== 'elsewhere' && <Link to={open(next, row.to)} title={`${row.to}, found by ${FOUND_BY[row.by || 'address']}`} className="block wrap-anywhere text-muted-foreground hover:underline">{shortAddress(row.to, next.home)}</Link>}
            </>
          )
          const now = pageNow(row)
          return (
            <tr key={row.old[0]} className="align-top">
              <td className={cell}>
                {row.old.map((address) => <Link key={address} to={open(old, address)} title={address} className="block wrap-anywhere font-medium hover:underline">{shortAddress(address, old.home)}</Link>)}
                {row.more > 0 && <span className="text-[12.5px] text-muted-foreground">and {count(row.more)} more</span>}
                <span className="block text-[12.5px] sm:hidden">{where}</span>
              </td>
              <td className={`${cell} text-right tabular-nums`}>{count(row.before)}</td>
              {has && <td className={`${cell} text-right tabular-nums`} title={row.now_old ? `${count(row.now_old)} still on the old page` : undefined}>{now === null ? '–' : count(now)}</td>}
              <td className={`${cell} max-sm:hidden`}>{where}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function Options({ id, movedOn, saved }: { id: string; movedOn: string; saved: () => void }) {
  const go = useNavigate()
  const [open, setOpen] = useState(false)
  const [day, setDay] = useState(movedOn)
  const [sure, setSure] = useState(false)
  const [error, setError] = useState('')
  const send = async (work: () => Promise<unknown>, then: () => void) => {
    setError('')
    try {
      await work()
      setOpen(false)
      then()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That didn’t save')
    }
  }
  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); setSure(false); setDay(movedOn); setError('') }}>
      <PopoverTrigger render={<button type="button" aria-label="Options for this move" title="Options" className="tool tool-touch inline-grid" />}><Ellipsis className="size-[18px]" /></PopoverTrigger>
      <PopoverContent align="start" className="w-64 gap-3 p-3 text-[13.5px]">
        <form className="grid gap-1.5" onSubmit={(e) => { e.preventDefault(); void send(() => api.put(`/site-moves/${id}`, { moved_on: day }), saved) }}>
          <label className="font-medium" htmlFor="moved-on">Day it moved</label>
          <span className="flex gap-2"><Input id="moved-on" type="date" required value={day} onChange={(e) => setDay(e.target.value)} className="h-8 min-w-0 max-sm:h-10" /><button className="btn max-sm:h-10!" disabled={!day || day === movedOn}>Save</button></span>
        </form>
        {error && <Notice tone="over">{error}</Notice>}
        {sure
          ? <button type="button" className="btn justify-center text-over max-sm:h-10!" onClick={() => void send(() => api.delete(`/site-moves/${id}`), () => void go('/sites'))}>Delete the move, keep both sites</button>
          : <button type="button" className="btn justify-center max-sm:h-10!" onClick={() => setSure(true)}>Delete</button>}
      </PopoverContent>
    </Popover>
  )
}
