// Which Google Analytics properties a site takes its figures from, and importing them (decision
// 0141). For owners and admins, from the site's row in Settings → Sites.
import { useRef, useState } from 'react'
import { ChartColumn, Download, ListChecks, Square } from 'lucide-react'
import { ANALYTICS_GUIDE } from '@/components/GoogleConnection'
import { ApisOff, unlisted } from '@/components/ApisOff'
import { Notice } from '@/components/Head'
import { EraseHistory, KeepOrDelete, span } from '@/components/SearchHistory'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import type { AnalyticsAvailable, AnalyticsPart, AnalyticsProperty, AnalyticsSummary, AnalyticsWarning, SiteAnalytics as State } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useWatched } from '@/lib/useWatched'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const link = 'underline underline-offset-2'
const BUSY = new Set<AnalyticsProperty['status']>(['queued', 'importing', 'waiting'])

const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
const number = (n: number) => n.toLocaleString('en-AU')
const days = (n: number) => (n === 1 ? '1 day' : `${number(n)} days`)
const visits = (n: number) => (n === 1 ? '1 session' : `${number(n)} sessions`)
/** A day as Google names it, which has no time or zone to shift it. */
const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
const on = (iso: string) => new Date(iso).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })
const at = (iso: string) => new Date(iso).toLocaleString('en-AU', { weekday: 'short', hour: 'numeric', minute: '2-digit' })

const isWorking = (state: State) => state.properties.some((p) => BUSY.has(p.status))

const PROBLEMS: Record<string, string> = {
  reconnect: 'Google no longer accepts one of the connected accounts. Reconnect it in Settings → Integrations to see all its properties.',
  keys: 'Google refused this install’s keys. Check them against the guide.',
  'api-off': 'Google Analytics needs two APIs turned on in this install’s Google project, and one is off. The guide says which.',
  unreachable: 'Google didn’t answer. Try again in a minute.',
}

function progress(p: AnalyticsProperty): string {
  const done = `${number(p.days_done)} of ${days(p.days_total)}`
  if (p.status === 'queued') return p.days_total > 0 ? `Waiting for its turn… ${done}` : 'Waiting to import…'
  if (p.status === 'importing') return p.days_total > 0 ? `Importing, newest day first… ${done}` : 'Asking Google which days it has…'
  if (p.status === 'waiting') return `Waiting for Google. It continues by itself${p.waiting_until ? ` from ${at(p.waiting_until)}` : ''}.${p.days_total > 0 ? ` ${done}` : ''}`
  if (p.status === 'stopped') return p.automatic ? 'Stopped. Import again to continue now, or the next automatic import will.' : 'Stopped. Import again to continue from here.'
  return ''
}

const KINDS: Record<AnalyticsPart['kind'], string> = {
  total: 'Daily totals',
  host: 'Totals by host',
  landing: 'Landing pages',
  'landing-channel': 'Landing pages by channel',
  'landing-source': 'Landing pages by source',
  'landing-country': 'Landing pages by country',
  'landing-device': 'Landing pages by device',
  page: 'Pages viewed',
  event: 'Key events by landing page',
}

/** What isn't whole in one kind, in a few words each. */
function short(part: AnalyticsPart): string {
  return [
    part.sampled > 0 && `estimated by Google from a sample on ${days(part.sampled)}`,
    part.held_back > 0 && `small numbers held back by Google on ${days(part.held_back)}`,
    part.rolled_up > 0 && `smallest rows combined by Google on ${days(part.rolled_up)}`,
    part.why === 'refused' && 'refused by Google',
    part.why === 'no-answer' && 'no usable answer from Google yet, so a later import tries again',
  ].filter(Boolean).join(', ')
}

function Parts({ property: p }: { property: AnalyticsProperty }) {
  if (!p.parts.some((part) => part.days > 0 || part.why)) return null
  return (
    <details className="mt-1 text-[12.5px] text-muted-foreground">
      <summary className="cursor-pointer">What is imported</summary>
      <ul className="mt-1 space-y-1" aria-label={`What is imported from ${p.name}`}>
        {p.parts.map((part) => {
          const said = short(part)
          return (
            <li key={part.kind}>
              <span className="text-foreground">{KINDS[part.kind]}</span> · {part.days > 0 ? days(part.days) : 'none yet'}
              {said && <span className="block pl-3">{said}</span>}
            </li>
          )
        })}
      </ul>
      <p className="mt-1">Each is the same visits split another way, so never add two together.</p>
    </details>
  )
}

/** What is wrong with a site's figures, for its row in the list of sites. */
export function AnalyticsWarnings({ warnings }: { warnings: AnalyticsWarning[] }) {
  return warnings.map((w) => (
    <div key={w.number} className="mt-2 text-[12.5px] wrap-anywhere">
      {w.stops ? (
        <Notice tone="over">
          <p><strong className="font-semibold">Google Analytics, {w.name} ({w.number}):</strong> {w.message}</p>
          <p className="mt-0.5">{w.imported_at ? `Last imported on ${on(w.imported_at)}` : 'Never finished an import'}{w.next_due ? ` · next try ${at(w.next_due)}` : w.under_way ? ' · under way' : ' · not imported automatically'}</p>
        </Notice>
      ) : (
        <p className="text-muted-foreground"><strong className="font-semibold">Google Analytics, {w.name} ({w.number}):</strong> {w.message}</p>
      )}
    </div>
  ))
}

function PropertyRow({ property: p, busy, onAutomatic }: { property: AnalyticsProperty; busy: boolean; onAutomatic: (on: boolean) => void }) {
  const now = progress(p)
  const hidden = Math.max(0, ...p.parts.map((part) => part.revenue_hidden))
  return (
    <div className="px-3 py-2.5">
      <div className="font-medium wrap-anywhere">{p.name}</div>
      <p className="text-[12.5px] text-muted-foreground">
        {p.history ? `${days(p.history.days)} of figures, ${day(p.history.first)} to ${day(p.history.last)}` : 'No figures yet'}
        {p.imported_at && ` · last imported on ${on(p.imported_at)}`}
      </p>
      <p className="text-[12.5px] text-muted-foreground wrap-anywhere">
        Property {p.number}{p.zone && ` · days in ${p.zone.replaceAll('_', ' ')} time`}{p.currency && ` · ${p.currency}`}
      </p>
      {now && <p className="text-[12.5px] text-muted-foreground" aria-live="polite">{now}</p>}
      {p.status === 'failed' && <p className="text-[12.5px] text-(--over-fg)">{p.error}</p>}
      {hidden > 0 && (
        <p className="text-[12.5px] text-muted-foreground">
          Revenue is unknown on {days(hidden)}: the connected account isn’t allowed to see it. Connect one that is, and those days are filled in at the next import.
        </p>
      )}
      <Parts property={p} />
      <label className="mt-1.5 flex items-start gap-2 text-[12.5px] text-muted-foreground">
        <input type="checkbox" className="mt-px size-4 flex-none accent-(--brand)" checked={p.automatic} disabled={busy} onChange={(e) => onAutomatic(e.target.checked)} aria-label={`Import new days of ${p.name} automatically`} />
        <span>
          <span className="text-foreground">Import new days automatically</span>
          {p.automatic && p.next_due && ` · next look ${at(p.next_due)}`}
          {p.shared > 0 && <span className="block">{p.shared === 1 ? 'Another site uses' : `${number(p.shared)} other sites use`} this property, so this changes it there too.</span>}
        </span>
      </label>
    </div>
  )
}

function Summary({ siteId, held }: { siteId: string; held: string }) {
  const { data, error } = useLoad(() => api.get<AnalyticsSummary>(`/sites/${siteId}/analytics/summary`), [siteId, held])
  if (error) return <Notice tone="over">{error.message}</Notice>
  if (!data?.first || !data.last) return null
  return (
    <div className="box px-3 py-2.5">
      <div className="font-medium tabular-nums">{visits(data.sessions)}</div>
      <p className="text-[12.5px] text-muted-foreground">That began on this site’s pages, {day(data.first)} to {day(data.last)}</p>
      {data.missing > 0 && <p className="text-[12.5px] text-muted-foreground">{data.missing === 1 ? '1 of these days isn’t' : `${number(data.missing)} of these days aren’t`} in, so this can be too low.</p>}
      {data.nowhere > 0 && <p className="text-[12.5px] text-muted-foreground">Another {visits(data.nowhere)} came to its host with no page named by Google, so no page counts them.</p>}
    </div>
  )
}

function Choose({ siteId, chosen, onClose, onSaved, change }: {
  siteId: string
  chosen: AnalyticsProperty[]
  onClose: () => void
  /** With the properties whose history the person then wants deleted. */
  onSaved: (erase: string[]) => void
  change: (ask: () => Promise<State>) => Promise<void>
}) {
  const { data, error, loading, reload } = useLoad(() => api.get<AnalyticsAvailable>(`/sites/${siteId}/analytics/available`), [siteId])
  const [picked, setPicked] = useState(() => new Set(chosen.map((p) => p.number)))
  // As it stood when this opened, which is what the selections started from.
  const [seen] = useState(chosen)
  const [find, setFind] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const home = useRef<HTMLParagraphElement>(null)
  const offered = data?.properties ?? []
  // One chosen earlier stays on the list when Google can't be asked, so saving never drops it unseen.
  const kept = chosen.filter((p) => !offered.some((o) => o.number === p.number)).map((p) => ({ number: p.number, name: p.name, in_account: '', history: null }))
  const rows = [...kept, ...offered]
  const words = find.trim().toLowerCase()
  const shown = rows.filter((p) => picked.has(p.number) || `${p.name} ${p.in_account} ${p.number}`.toLowerCase().includes(words))

  // What only this site uses, and would be left with no site.
  const left = chosen.flatMap((p) => (!picked.has(p.number) && p.shared === 0 && p.history ? [{ id: p.id, number: p.number, name: p.name, history: p.history }] : []))
  const [erase, setErase] = useState(false)

  const flip = (one: string) => setPicked((prev) => {
    const next = new Set(prev)
    if (!next.delete(one)) next.add(one)
    return next
  })
  const save = async () => {
    setBusy(true)
    setProblem('')
    try {
      await change(() => api.put<State>(`/sites/${siteId}/analytics`, { properties: [...picked], seen: seen.map((p) => p.id) }))
      onSaved(erase ? left.map((p) => p.id) : [])
    } catch (e) {
      setProblem(failed(e))
      setBusy(false)
    }
  }

  return (
    <>
      <p ref={home} tabIndex={-1} className="text-muted-foreground outline-none">
        Select every property that counts visits to this site. Only visits that begin on the site’s own pages are used, and a new property starts importing when you save.
      </p>
      {error && <Notice tone="over">{error.message}</Notice>}
      {data && [...new Set(data.problems.map((p) => p.problem))].map((p) => (
        <Notice key={p} tone="over">
          {p === 'api-off' ? <ApisOff apis={data.problems.find((one) => one.apis?.length)?.apis} fallback={PROBLEMS[p]} again={reload} home={home} /> : PROBLEMS[p] ?? PROBLEMS.unreachable}
        </Notice>
      ))}
      {loading && !data && <p className="py-3 text-muted-foreground">Asking Google…</p>}
      {data && rows.length === 0 && unlisted(data.problems).length === 0 && (
        <p className="py-3 text-muted-foreground">No connected Google account can read any Google Analytics property. Connect one that can in Settings → Integrations.</p>
      )}
      {rows.length > 10 && (
        <input type="search" className="h-8 w-full rounded-lg border border-input bg-transparent px-2.5" placeholder="Find a property" aria-label="Find a property" value={find} onChange={(e) => setFind(e.target.value)} />
      )}
      {(data || error) && rows.length > 0 && (
        <fieldset>
          <legend className="sr-only">Properties</legend>
          <div className="box max-h-[40vh] divide-y overflow-y-auto">
            {shown.length === 0 && <p className="px-3 py-3 text-muted-foreground">None match.</p>}
            {shown.map((p) => (
              <label key={p.number} className="flex items-start gap-2.5 px-3 py-2.5">
                <input type="checkbox" className="mt-0.5 size-4 flex-none accent-(--brand)" checked={picked.has(p.number)} onChange={() => flip(p.number)} />
                <span className="min-w-0 wrap-anywhere">
                  {p.name}
                  <span className="block text-[12.5px] text-muted-foreground">{[p.in_account, p.number].filter(Boolean).join(' · ')}</span>
                  {p.history && <span className="block text-[12.5px] text-muted-foreground">History kept: {span(p.history)}</span>}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {left.length > 0 && <KeepOrDelete product="analytics" histories={left} erase={erase} onChange={setErase} disabled={busy} />}
      {problem && <Notice tone="over">{problem}</Notice>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
        <button type="button" className={primary} disabled={busy || (!data && !error)} onClick={() => void save()}>{busy ? 'Saving…' : 'Save properties'}</button>
      </div>
    </>
  )
}

function AnalyticsDialog({ site, onClose }: { site: { id: string; name: string }; onClose: () => void }) {
  const { data, error, loading, change, reload } = useWatched<State>(`/sites/${site.id}/analytics`, isWorking)
  const [choosing, setChoosing] = useState(false)
  const [erasing, setErasing] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const properties = data?.properties ?? []

  const send = async (path: string, body: object = {}) => {
    setBusy(true)
    setProblem('')
    try {
      await change(() => api.post<State>(`/sites/${site.id}/analytics/${path}`, body))
    } catch (e) {
      setProblem(failed(e))
    }
    setBusy(false)
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[560px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold wrap-anywhere">Google Analytics for {site.name}</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            What people do once they reach this site: visits, engagement, key events and revenue. Google can still change the last 12 days.
          </DialogDescription>
        </DialogHeader>
        {erasing.length > 0 && <EraseHistory product="analytics" key={erasing[0]} id={erasing[0]} onClose={() => { setErasing(erasing.slice(1)); void reload() }} />}
        {error && !data && <Notice tone="over">{error.message}</Notice>}
        {loading && !data && <p className="py-3 text-muted-foreground">Loading…</p>}
        {data && choosing && <Choose siteId={site.id} chosen={properties} onClose={() => setChoosing(false)} onSaved={(ids) => { setErasing(ids); setChoosing(false) }} change={change} />}
        {data && !choosing && (
          <>
            {!data.connected && (
              <Notice tone="over">
                No Google account is connected for Google Analytics{properties.length > 0 ? ', so nothing new can be imported' : ''}. Connect one in Settings → Integrations.{' '}
                <a className={link} href={ANALYTICS_GUIDE} target="_blank" rel="noreferrer">How it works</a>
              </Notice>
            )}
            {properties.length > 0
              ? <div className="box divide-y">{properties.map((p) => <PropertyRow key={p.id} property={p} busy={busy} onAutomatic={(on) => void send('automatic', { property_id: p.id, on })} />)}</div>
              : data.connected && <div className="box px-3 py-4 text-muted-foreground">No properties chosen yet.</div>}
            {properties.some((p) => p.history) && <Summary siteId={site.id} held={properties.map((p) => `${p.id} ${p.history?.parts ?? 0} ${p.imported_at}`).join()} />}
            {problem && <Notice tone="over">{problem}</Notice>}
            <div className="flex flex-wrap items-center justify-end gap-2">
              <button type="button" className={properties.length > 0 || !data.connected ? 'btn mr-auto flex items-center gap-1.5' : primary} disabled={busy} onClick={() => setChoosing(true)}>
                <ListChecks className="size-3.5" /> Choose properties
              </button>
              {isWorking(data) && (
                <button type="button" className="btn flex items-center gap-1.5" disabled={busy} onClick={() => void send('stop')}>
                  <Square className="size-3.5" /> Stop
                </button>
              )}
              {data.connected && properties.some((p) => !BUSY.has(p.status) || p.by_itself) && (
                <button type="button" className={primary} disabled={busy} onClick={() => void send('import')}>
                  <Download className="size-3.5" /> Import
                </button>
              )}
            </div>
            {properties.length > 0 && data.connected && (
              <p className="text-[12.5px] text-muted-foreground">
                Everything Google has is imported, newest day first. A long history can take days, as Google limits how much is read at once. You can close this: it continues.
              </p>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

export function SiteAnalytics({ site, onChanged }: { site: { id: string; name: string }; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className="btn flex items-center gap-1.5" onClick={() => setOpen(true)} aria-label={`Google Analytics for ${site.name}`}>
        <ChartColumn className="size-3.5" /> Analytics
      </button>
      {open && <AnalyticsDialog site={site} onClose={() => { setOpen(false); onChanged() }} />}
    </>
  )
}
