// Which Search Console properties a site takes its figures from, and importing them (decision
// 0071). For owners and admins, from the site's row in Settings → Sites. An install without
// Google keys never shows it.
import { useEffect, useRef, useState } from 'react'
import { ChartLine, Download, ListChecks, Square } from 'lucide-react'
import { GOOGLE_GUIDE } from '@/components/GoogleConnection'
import { Notice } from '@/components/Head'
import { EraseHistory, KeepOrDelete, span } from '@/components/SearchHistory'
import { SiteSearchFigures } from '@/components/SiteSearchFigures'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import type { GoogleLevel, SearchPart, SearchProperties, SearchProperty, SearchWarning, SiteSearchConsole as State } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const link = 'underline underline-offset-2'
const MONTHS = [3, 6, 12, 16]
const BUSY = new Set<SearchProperty['status']>(['queued', 'importing', 'waiting'])

const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
const number = (n: number) => n.toLocaleString('en-AU')
const days = (n: number) => (n === 1 ? '1 day' : `${number(n)} days`)
/** A day as Google names it, which has no time or zone to shift it. */
const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
const on = (iso: string) => new Date(iso).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })
const at = (iso: string) => new Date(iso).toLocaleString('en-AU', { weekday: 'short', hour: 'numeric', minute: '2-digit' })

/** `sc-domain:example.com` as people know it. */
const named = (siteUrl: string) => (siteUrl.startsWith('sc-domain:') ? `${siteUrl.slice(10)} (whole domain)` : siteUrl)

const PROBLEMS: Record<string, string> = {
  reconnect: 'Google no longer accepts the connection. Reconnect it under Google Search Console, then come back.',
  keys: 'Google refused this install’s keys. Check them against the guide.',
  'api-off': 'The Search Console API isn’t turned on in this install’s Google project. The guide says how.',
  unreachable: 'Google didn’t answer. Try again in a minute.',
}

function progress(p: SearchProperty): string {
  const done = `${number(p.days_done)} of ${days(p.days_total)}`
  if (p.status === 'queued') return p.days_total > 0 ? `Waiting for its turn… ${done}` : 'Waiting to import…'
  const what = p.stage === 'rest' ? 'everything else' : 'web search'
  if (p.status === 'importing') return p.days_total > 0 ? `Importing ${what}… ${done}` : 'Asking Google which days it has…'
  if (p.status === 'waiting') return `Waiting for Google. It carries on by itself${p.waiting_until ? ` from ${at(p.waiting_until)}` : ''}. ${done}`
  if (p.status === 'stopped') return p.automatic ? 'Stopped. Import again to carry on now, or the next automatic import will.' : 'Stopped. Import again to carry on from here.'
  return ''
}

const SOURCES: Record<SearchPart['source'], string> = {
  web: 'Web search, in every split',
  'web-ai': 'Generative AI in web search',
  multimodal: 'Multimodal web search',
  'multimodal-ai': 'Generative AI in multimodal search',
  image: 'Image search',
  video: 'Video search',
  news: 'News tab in Search',
  discover: 'Discover',
  'discover-ai': 'Generative AI in Discover',
  'google-news': 'Google News',
}
const KINDS: Record<SearchPart['kind'], string> = {
  '': 'All of it',
  total: 'Daily totals',
  property: 'Totals by country and device',
  'own-query': 'Searches of the whole property',
  'own-query-device': 'Searches of the whole property by device',
  'page-total': 'Pages',
  page: 'Pages by country and device',
  query: 'Searches by page',
  'query-device': 'Searches by page and device',
  'query-split': 'Searches by page, country and device',
  'own-query-split': 'Searches of the whole property by country and device',
  'appearance-total': 'Search appearance totals',
  appearance: 'Search appearance by page',
  'appearance-split': 'Search appearance by country and device',
  'appearance-query': 'Search appearance by search',
  brand: 'Branded and other searches',
  'brand-page': 'Branded and other searches by page',
  'brand-query': 'Which searches are branded',
  hour: 'Totals by hour',
  'hour-page': 'Pages by hour',
}

/** What isn't whole: kinds with fewer days than the source has, or that Google cut short or didn't give. */
function short(part: SearchPart): string[] {
  const held = part.days < part.of && part.kind ? [`${number(part.days)} of ${days(part.of)}`] : []
  const cut = part.capped > 0 ? [`cut short by Google on ${days(part.capped)}`] : []
  const low = part.short > 0 ? [`far below Google’s own total on ${days(part.short)}`] : []
  const why = { '': [], refused: ['Google refused some or all of it'], 'no-answer': ['Google gave no usable answer for some or all of it, so a later import tries again'] }[part.why]
  const said = [...held, ...cut, ...low, ...why]
  return said.length > 0 ? [`${KINDS[part.kind]}: ${said.join(', ')}`] : []
}

/** Everything held besides web pages and searches, which have the lines above to themselves. */
function Rest({ property: p }: { property: SearchProperty }) {
  const sources = (Object.keys(SOURCES) as SearchPart['source'][]).map((source) => ({ source, parts: p.parts.filter((part) => part.source === source) }))
  const there = sources.filter((s) => s.parts.length > 0)
  const quiet = sources.filter((s) => s.parts.length === 0)
  if (there.length === 0) return null
  return (
    <details className="mt-1 text-[12.5px] text-muted-foreground">
      <summary className="cursor-pointer">What else is imported</summary>
      <ul className="mt-1 space-y-1" aria-label={`What else is imported from ${named(p.site_url)}`}>
        {there.map(({ source, parts }) => {
          const held = Math.max(...parts.map((part) => part.days))
          return (
            <li key={source}>
              <span className="text-foreground">{SOURCES[source]}</span> · {held > 0 ? days(held) : 'none yet'}
              {parts.flatMap((part) => short(part)).map((line) => <span key={line} className="block pl-3">{line}</span>)}
            </li>
          )
        })}
      </ul>
      {p.status === 'done' && quiet.length > 0 && <p className="mt-1">No figures at Google: {quiet.map((s) => SOURCES[s.source]).join(', ')}.</p>}
      <p className="mt-1">Kept for later reports. The totals here are web search only. Pages split by country, device, hour or search leave out rare searches, so they add up to less.</p>
    </details>
  )
}

/** Whether the property is imported by itself, with when that next happens. */
function Automatic({ property: p, busy, onSwitch }: { property: SearchProperty; busy: boolean; onSwitch: (on: boolean) => void }) {
  return (
    <div className="mt-1.5 text-[12.5px] text-muted-foreground">
      <label className="flex items-start gap-2">
        <input type="checkbox" className="mt-px size-4 flex-none accent-(--brand)" checked={p.automatic} disabled={busy} onChange={(e) => onSwitch(e.target.checked)} aria-label={`Import new days of ${named(p.site_url)} automatically`} />
        <span>
          <span className="text-foreground">Import new days automatically</span>
          {p.automatic && p.next_due && ` · next look ${at(p.next_due)}`}
          {p.shared > 0 && <span className="block">{p.shared === 1 ? 'Another site uses' : `${number(p.shared)} other sites use`} this property, so this changes it there too.</span>}
        </span>
      </label>
    </div>
  )
}

/** What is keeping a site's figures from coming in, for its row in the list of sites. */
export function SearchWarnings({ warnings }: { warnings: SearchWarning[] }) {
  return warnings.map((w) => (
    <div key={w.site_url} className="mt-2 text-[12.5px] wrap-anywhere">
      <Notice tone="over">
        <p><strong className="font-semibold">Search Console, {named(w.site_url)}:</strong> {w.message}</p>
        <p className="mt-0.5">{w.imported_at ? `Last imported on ${on(w.imported_at)}` : 'Never finished an import'}{w.next_due ? ` · next try ${at(w.next_due)}` : w.under_way ? ' · under way' : ' · not imported automatically'}</p>
      </Notice>
    </div>
  ))
}

function PropertyRow({ property: p, busy, onAutomatic }: { property: SearchProperty; busy: boolean; onAutomatic: (on: boolean) => void }) {
  const now = progress(p)
  return (
    <div className="px-3 py-2.5">
      <div className="font-medium wrap-anywhere">{named(p.site_url)}</div>
      <p className="text-[12.5px] text-muted-foreground">
        {p.first && p.last ? `${days(p.days)} of figures, ${day(p.first)} to ${day(p.last)}` : 'No figures yet'}
        {p.imported_at && ` · last imported on ${on(p.imported_at)}`}
      </p>
      {p.provisional && (
        <p className="text-[12.5px] text-muted-foreground">
          {p.provisional.first === p.provisional.last ? `${day(p.provisional.first)} is` : `${day(p.provisional.first)} to ${day(p.provisional.last)} are`} provisional: Google can still change those figures, so nothing counts them yet.
        </p>
      )}
      {now && <p className="text-[12.5px] text-muted-foreground" aria-live="polite">{now}</p>}
      {p.status === 'failed' && <p className="text-[12.5px] text-(--over-fg)">{p.error}</p>}
      {p.capped > 0 && (
        <p className="text-[12.5px] text-muted-foreground">
          On {days(p.capped)} Google had more rows than it gives out, so the smallest are missing. Adding a property for just a section of the site gets more of them.
        </p>
      )}
      {p.partial > 0 && (
        <p className="text-[12.5px] text-muted-foreground">
          {days(p.partial)} came in without rare searches, so clicks and impressions are too low. Import again, going back far enough, to replace the ones Google still has.
        </p>
      )}
      {p.short > 0 && (
        <p className="text-[12.5px] text-(--over-fg)">
          On {days(p.short)} the pages Google gave add up to far less than its own total, so clicks or impressions are too low.
        </p>
      )}
      <Rest property={p} />
      {(p.status !== 'idle' || p.automatic) && <Automatic property={p} busy={busy} onSwitch={onAutomatic} />}
    </div>
  )
}

function Choose({ siteId, chosen, onCancel, change, onSaved }: {
  siteId: string
  chosen: SearchProperty[]
  onCancel: () => void
  /** Sends a change and shows what it answers. */
  change: (ask: () => Promise<State>) => Promise<void>
  /** With the properties whose history the person then wants deleted. */
  onSaved: (erase: string[]) => void
}) {
  const { data, error, loading } = useLoad(() => api.get<SearchProperties>(`/sites/${siteId}/search-console/available`), [siteId])
  const [picked, setPicked] = useState<Map<string, GoogleLevel>>(() => new Map(chosen.map((p) => [p.site_url, p.level])))
  // As it stood when this opened, which is what the ticks started from.
  const [seen] = useState(chosen)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const offered = data?.properties ?? []
  // One chosen earlier stays on the list when Google can't be asked, so saving never drops it unseen.
  const kept = chosen.filter((p) => !offered.some((o) => o.site_url === p.site_url)).map((p) => ({ level: p.level, site_url: p.site_url, covers: true }))
  const rows = [...kept.map((p) => ({ ...p, history: null })), ...offered]
  // What only this site uses, and would be left with no site.
  const left = chosen.flatMap((p) => (!picked.has(p.site_url) && p.shared === 0 && p.history ? [{ id: p.id, name: named(p.site_url), history: p.history }] : []))
  const [erase, setErase] = useState(false)

  const flip = (siteUrl: string, level: GoogleLevel) => setPicked((prev) => {
    const next = new Map(prev)
    if (!next.delete(siteUrl)) next.set(siteUrl, level)
    return next
  })
  const save = async () => {
    setBusy(true)
    setProblem('')
    try {
      await change(() => api.put<State>(`/sites/${siteId}/search-console`, {
        // Through the account that can read it now, which may not be the one it was first chosen with.
        properties: [...picked].map(([site_url, level]) => ({ site_url, level: offered.find((o) => o.site_url === site_url)?.level ?? level })),
        seen: seen.map((p) => ({ id: p.id, level: p.level })),
      }))
      onSaved(erase ? left.map((p) => p.id) : [])
    } catch (e) {
      setProblem(failed(e))
      setBusy(false)
    }
  }

  return (
    <>
      <p className="text-muted-foreground">
        Tick every property that holds this site’s pages. A whole domain is cut down to what the site covers, and pages in two properties are counted once.
      </p>
      {error && <Notice tone="over">{error.message}</Notice>}
      {data && Object.values(data.problems).map((p) => <Notice key={p} tone="over">{PROBLEMS[p] ?? PROBLEMS.unreachable}</Notice>)}
      {loading && !data && <p className="py-3 text-muted-foreground">Asking Google…</p>}
      {data && rows.length === 0 && Object.keys(data.problems).length === 0 && (
        <p className="py-3 text-muted-foreground">The connected Google account has no properties. Add the site in Search Console, or connect an account that can see it.</p>
      )}
      {(data || error) && rows.length > 0 && (
        <fieldset>
          <legend className="sr-only">Properties</legend>
          <div className="box max-h-[40vh] divide-y overflow-y-auto">
            {rows.map((p) => (
              <label key={p.site_url} className="flex items-start gap-2.5 px-3 py-2.5">
                <input type="checkbox" className="mt-0.5 size-4 flex-none accent-(--brand)" checked={picked.has(p.site_url)} onChange={() => flip(p.site_url, picked.get(p.site_url) ?? p.level)} />
                <span className="min-w-0 wrap-anywhere">
                  {named(p.site_url)}
                  {p.history && <span className="block text-[12.5px] text-muted-foreground">History kept: {span(p.history)}</span>}
                  {!p.covers && <span className="block text-[12.5px] text-muted-foreground">Doesn’t look like part of this site</span>}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {left.length > 0 && <KeepOrDelete histories={left} erase={erase} onChange={setErase} disabled={busy} />}
      {problem && <Notice tone="over">{problem}</Notice>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>Cancel</button>
        <button type="button" className={primary} disabled={busy || (!data && !error)} onClick={() => void save()}>{busy ? 'Saving…' : 'Save properties'}</button>
      </div>
    </>
  )
}

/** Whether figures are coming in, or still to be matched to pages. */
function isWorking(state: State): boolean {
  return state.joining || state.refreshing || state.properties.some((p) => BUSY.has(p.status))
}

function SearchConsoleDialog({ site, onClose }: { site: { id: string; name: string }; onClose: (working: boolean) => void }) {
  const [working, setWorking] = useState(false)
  // When a change's answer was lost: it looks again until a look sent after that is answered.
  const [unsure, setUnsure] = useState(0)
  // The latest answer, and when it was asked for: an earlier look, answered late, says what is no longer so.
  const sent = useRef(0)
  const latest = useRef<{ at: number; state: State } | null>(null)
  const { data, error, loading, set, reload } = useLoad(async () => {
    const at = ++sent.current
    const state = await api.get<State>(`/sites/${site.id}/search-console`)
    if (!latest.current || latest.current.at < at) latest.current = { at, state }
    setUnsure((since) => (at > since ? 0 : since))
    return latest.current.state
  }, [site.id], working || unsure > 0 ? 3000 : null)
  const change = async (ask: () => Promise<State>) => {
    const at = ++sent.current
    try {
      const state = await ask()
      // It was cut off on the way back.
      if (!state) throw new ApiError(0, 'Cannot reach OpenOptimize. Check your connection.')
      if (!latest.current || latest.current.at < at) {
        latest.current = { at: ++sent.current, state }
        set(state)
      }
    } catch (e) {
      // A refusal is an answer: nothing changed.
      if (!(e instanceof ApiError) || e.status === 0 || e.status >= 500) setUnsure(sent.current)
      throw e
    } finally {
      // Looks sent before this answer say what was so before, or may already know more, and an answer
      // that was lost may still have changed something. So one is always sent after it.
      void reload()
    }
  }
  const [choosing, setChoosing] = useState(false)
  const [erasing, setErasing] = useState<string[]>([])
  const [months, setMonths] = useState(16)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const properties = data?.properties ?? []
  const running = properties.some((p) => BUSY.has(p.status))
  const checking = data ? isWorking(data) : false
  if (checking !== working) setWorking(checking)

  const send = async (path: string, body: object) => {
    setBusy(true)
    setProblem('')
    try {
      await change(() => api.post<State>(`/sites/${site.id}/search-console/${path}`, body))
    } catch (e) {
      setProblem(failed(e))
    }
    setBusy(false)
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(working || unsure > 0) }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[560px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold wrap-anywhere">Search Console for {site.name}</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            The searches that show this site’s pages in Google, with clicks, impressions and position. Google’s figures run two or three days behind.
          </DialogDescription>
        </DialogHeader>
        {erasing.length > 0 && <EraseHistory key={erasing[0]} id={erasing[0]} onClose={() => { setErasing(erasing.slice(1)); void reload() }} />}
        {error && !data && <Notice tone="over">{error.message}</Notice>}
        {loading && !data && <p className="py-3 text-muted-foreground">Loading…</p>}
        {data && choosing && (
          <Choose siteId={site.id} chosen={properties} onCancel={() => setChoosing(false)} change={change} onSaved={(ids) => { setErasing(ids); setChoosing(false) }} />
        )}
        {data && !choosing && (
          <>
            {!data.connected && (
              <Notice tone="over">
                No Google account is connected{properties.length > 0 ? ', so nothing new can be imported' : ''}. Connect one under Google Search Console on this page.{' '}
                <a className={link} href={GOOGLE_GUIDE} target="_blank" rel="noreferrer">How it works</a>
              </Notice>
            )}
            {properties.length > 0
              ? <div className="box divide-y">{properties.map((p) => <PropertyRow key={p.id} property={p} busy={busy} onAutomatic={(on) => void send('automatic', { property_id: p.id, on })} />)}</div>
              : data.connected && <div className="box px-3 py-4 text-muted-foreground">No properties chosen yet.</div>}
            {/* While days of web search are coming in the totals would only be part of the story. */}
            {!properties.some((p) => BUSY.has(p.status) && p.stage !== 'rest') && properties.some((p) => p.days > 0) && (
              <SiteSearchFigures siteId={site.id} joining={data.joining} held={`${properties.map((p) => `${p.id} ${p.days}`).join()} ${data.joining}`} />
            )}
            {problem && <Notice tone="over">{problem}</Notice>}
            <div className="flex flex-wrap items-center justify-end gap-2">
              {(data.connected || data.kept || properties.length > 0) && (
                <button type="button" className={properties.length > 0 ? 'btn mr-auto flex items-center gap-1.5' : primary} disabled={busy} onClick={() => setChoosing(true)}>
                  <ListChecks className="size-3.5" /> Choose properties
                </button>
              )}
              {running && (
                <button type="button" className="btn flex items-center gap-1.5" disabled={busy} onClick={() => void send('stop', {})}>
                  <Square className="size-3.5" /> Stop
                </button>
              )}
              {properties.length > 0 && data.connected && properties.some((p) => !BUSY.has(p.status) || p.by_itself) && (
                <>
                  <label className="flex items-center gap-2">
                    <span className="text-muted-foreground">Go back</span>
                    <select className="h-8 rounded-lg border border-input bg-transparent px-2" value={months} onChange={(e) => setMonths(Number(e.target.value))}>
                      {MONTHS.map((m) => <option key={m} value={m}>{m === 16 ? '16 months (all)' : `${m} months`}</option>)}
                    </select>
                  </label>
                  <button type="button" className={primary} disabled={busy} onClick={() => void send('import', { months })}>
                    <Download className="size-3.5" /> Import
                  </button>
                </>
              )}
            </div>
            {properties.length > 0 && data.connected && (
              <p className="text-[12.5px] text-muted-foreground">
                Only days not imported yet are fetched. You can close this: it carries on. After the first import, new days come in by themselves.
              </p>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

export function SiteSearchConsole({ site, onChanged }: { site: { id: string; name: string }; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  // Closed while figures were coming in. They can add pages to the site, so its row is looked up
  // again when they are done.
  const [waiting, setWaiting] = useState(false)
  useEffect(() => {
    if (!waiting) return
    const look = async () => {
      const state = await api.get<State>(`/sites/${site.id}/search-console`).catch(() => null)
      if (!state || isWorking(state)) return
      setWaiting(false)
      onChanged()
    }
    const timer = window.setInterval(() => void look(), 5000)
    return () => window.clearInterval(timer)
  }, [waiting, site.id, onChanged])
  return (
    <>
      <button type="button" className="btn flex items-center gap-1.5" onClick={() => setOpen(true)} aria-label={`Search Console for ${site.name}`}>
        <ChartLine className="size-3.5" /> Search Console
      </button>
      {open && <SearchConsoleDialog site={site} onClose={(working) => { setOpen(false); setWaiting((was) => was || working); onChanged() }} />}
    </>
  )
}
