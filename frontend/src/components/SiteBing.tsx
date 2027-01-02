// Which Bing site a site takes its figures from, and importing them (decision 0180). For owners
// and admins, from the site's row in Settings → Sites.
import { useEffect, useState } from 'react'
import { Download, ListChecks, ScanSearch, Square, Trash2 } from 'lucide-react'
import { day, days, failed, number, on, PROBLEMS, span } from '@/components/bing'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import type { BingFoundList, BingKept, BingSite, BingWarning, SiteBing as State } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const hint = 'text-[12.5px] text-muted-foreground'
const BUSY = new Set<BingSite['status']>(['queued', 'importing', 'waiting'])

const LISTS: Record<string, string> = {
  GetRankAndTrafficStats: 'Daily totals',
  GetQueryStats: 'Searches',
  GetPageStats: 'Pages',
  GetCrawlStats: 'Crawling',
  GetCrawlIssues: 'Crawl errors',
  GetFeeds: 'Sitemaps',
  GetLinkCounts: 'Pages with links to them',
}

const at = (iso: string) => new Date(iso).toLocaleString('en-GB', { weekday: 'short', hour: 'numeric', minute: '2-digit' })

function progress(b: BingSite): string {
  const done = b.total > 0 ? `${number(b.done)} of ${number(b.total)} requests` : ''
  if (b.status === 'queued') return 'Waiting to import…'
  if (b.status === 'importing') return `Importing… ${done}`
  if (b.status === 'waiting') return `Waiting for Bing. It continues by itself${b.waiting_until ? ` from ${at(b.waiting_until)}` : ''}. ${done}`
  if (b.status === 'stopped') return b.automatic ? 'Stopped. Import now to continue, or the next automatic import will.' : 'Stopped. Import now to continue.'
  return ''
}

function Figures({ bing: b }: { bing: BingSite }) {
  const now = progress(b)
  const empty = b.lists.filter((l) => !l.error && l.rows === 0).map((l) => LISTS[l.method] ?? l.method)
  return (
    <div className="box px-3 py-2.5">
      <div className="font-medium wrap-anywhere">{b.url}</div>
      <p className={hint}>
        {b.totals ? `Daily totals for ${span(b.totals)}` : 'No figures yet'}
        {b.imported_at && ` · last imported on ${on(b.imported_at)}`}
      </p>
      {b.searches && (
        <p className={hint}>
          Searches and pages: {day(b.searches.first)} to {day(b.searches.last)}
          {b.searches.grain === 'week' && ', by week'}
          {b.searches.grain === 'day' && ', by day'}
        </p>
      )}
      {(b.crawl_days > 0 || b.linked_pages > 0) && (
        <p className={hint}>Also held: {days(b.crawl_days)} of crawling, and {b.linked_pages === 1 ? '1 page' : `${number(b.linked_pages)} pages`} with links from other sites.</p>
      )}
      {now && <p className={hint} aria-live="polite">{now}</p>}
      {b.status === 'failed' && <p className="text-[12.5px] text-(--over-fg)">{b.error}</p>}
      {b.totals && b.totals.missing > 0 && (
        <p className={hint}>No total for {days(b.totals.missing)} in between. Bing gave none, which is not the same as zero.</p>
      )}
      {b.lists.filter((l) => l.error).map((l) => (
        <p key={l.method} className="text-[12.5px] text-(--over-fg)">{LISTS[l.method] ?? l.method}: {l.error}</p>
      ))}
      {b.skipped > 0 && (
        <p className={hint}>Bing wouldn’t answer {b.skipped === 1 ? '1 request' : `${number(b.skipped)} requests`} about single pages or searches, so those figures are missing.</p>
      )}
      {b.status === 'done' && empty.length > 0 && <p className={hint}>Nothing at Bing: {empty.join(', ')}.</p>}
      {b.covers_more && <p className={hint}>This Bing site takes in more pages than the site covers. Bing’s daily totals include them all.</p>}
    </div>
  )
}

function Choose({ siteId, chosen, onCancel, onSave }: { siteId: string; chosen: string; onCancel: () => void; onSave: (url: string) => Promise<void> }) {
  const { data, error, loading } = useLoad(() => api.get<BingFoundList>(`/sites/${siteId}/bing/available`), [siteId])
  const [picked, setPicked] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  // The one in use stays on the list when Bing can't be asked.
  const rows = data?.sites ?? []
  const value = picked ?? (chosen || rows.find((r) => r.matches && r.verified)?.url || '')
  const options = chosen && !rows.some((r) => r.url === chosen) ? [{ url: chosen, verified: true, matches: true, sites: [], key_id: null, kept: false }, ...rows] : rows
  const save = async () => {
    setBusy(true)
    setProblem('')
    try {
      await onSave(value)
    } catch (e) {
      setProblem(failed(e))
      setBusy(false)
    }
  }
  return (
    <>
      {error && <Notice tone="over">{error.message}</Notice>}
      {data && [...new Set(Object.values(data.problems))].map((p) => <Notice key={p} tone="over">{PROBLEMS[p]}</Notice>)}
      {loading && !data && <p className="py-3 text-muted-foreground">Asking Bing…</p>}
      {data && options.length === 0 && <p className="py-3 text-muted-foreground">The keys can read no sites. Add and verify this site in Bing Webmaster Tools.</p>}
      {options.length > 0 && (
        <fieldset>
          <legend className="sr-only">Bing site</legend>
          <div className="box max-h-[40vh] divide-y overflow-y-auto">
            {[...options, { url: '', verified: true, matches: true, sites: [], key_id: null, kept: false }].map((r) => (
              <label key={r.url} className="flex items-start gap-2.5 px-3 py-2.5">
                <input type="radio" name="bing-site" className="mt-0.5 size-4 flex-none accent-(--brand)" checked={value === r.url} disabled={!r.verified && !r.kept && r.url !== chosen} onChange={() => setPicked(r.url)} />
                <span className="min-w-0 wrap-anywhere">
                  {r.url || 'None'}
                  {!r.matches && <span className={`block ${hint}`}>Doesn’t look like part of this site</span>}
                  {r.kept && <span className={`block ${hint}`}>History kept</span>}
                  {!r.verified && !r.kept && <span className={`block ${hint}`}>Not verified at Bing</span>}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {chosen && value !== chosen && <p className={hint}>What was imported for {chosen} is kept, and can be used again.</p>}
      {problem && <Notice tone="over">{problem}</Notice>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>Cancel</button>
        <button type="button" className={primary} disabled={busy || options.length === 0 || value === chosen} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</button>
      </div>
    </>
  )
}

function BingDialog({ site, onClose }: { site: { id: string; name: string }; onClose: () => void }) {
  const [running, setRunning] = useState(false)
  const { data, error, loading, set } = useLoad(() => api.get<State>(`/sites/${site.id}/bing`), [site.id], running ? 3000 : null)
  const [choosing, setChoosing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const bing = data?.bing ?? null
  const working = !!bing && BUSY.has(bing.status)
  if (working !== running) setRunning(working)

  const send = async (path: string, body: object) => {
    setBusy(true)
    setProblem('')
    try {
      set(await api.post<State>(`/sites/${site.id}/bing/${path}`, body))
    } catch (e) {
      setProblem(failed(e))
    }
    setBusy(false)
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[560px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold wrap-anywhere">Bing for {site.name}</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            Searches, pages, crawling and links from Bing Webmaster Tools. Bing has no figures for AI answers in its API.
          </DialogDescription>
        </DialogHeader>
        {error && !data && <Notice tone="over">{error.message}</Notice>}
        {loading && !data && <p className="py-3 text-muted-foreground">Loading…</p>}
        {data && choosing && (
          <Choose siteId={site.id} chosen={bing?.url ?? ''} onCancel={() => setChoosing(false)} onSave={async (url) => { set(await api.put<State>(`/sites/${site.id}/bing`, { url })); setChoosing(false) }} />
        )}
        {data && !choosing && (
          <>
            {!data.keys && <Notice tone="over">No Bing API key is added, so nothing new can be imported. Add one in Settings → Integrations.</Notice>}
            {bing ? <Figures bing={bing} /> : data.keys && <div className="box px-3 py-4 text-muted-foreground">No Bing site chosen yet.</div>}
            {bing?.asked && (
              <div className={hint}>
                <label className="flex items-start gap-2">
                  <input type="checkbox" className="mt-px size-4 flex-none accent-(--brand)" checked={bing.automatic} disabled={busy} onChange={(e) => void send('automatic', { on: e.target.checked })} />
                  <span>
                    <span className="text-foreground">Import new figures every day</span>
                    {bing.automatic && bing.next_due && ` · next look ${at(bing.next_due)}`}
                    {bing.shared > 0 && <span className="block">{bing.shared === 1 ? 'Another site uses' : `${number(bing.shared)} other sites use`} this Bing site, so this changes it there too.</span>}
                  </span>
                </label>
              </div>
            )}
            {problem && <Notice tone="over">{problem}</Notice>}
            <div className="flex flex-wrap items-center justify-end gap-2">
              {(data.keys || data.kept || bing) && (
                <button type="button" className={bing ? 'btn mr-auto flex items-center gap-1.5' : primary} disabled={busy} onClick={() => { setProblem(''); setChoosing(true) }}>
                  <ListChecks className="size-3.5" /> Choose Bing site
                </button>
              )}
              {working && (
                <button type="button" className="btn flex items-center gap-1.5" disabled={busy} onClick={() => void send('stop', {})}>
                  <Square className="size-3.5" /> Stop
                </button>
              )}
              {bing && data.keys && (!working || bing.status === 'waiting') && (
                <button type="button" className={primary} disabled={busy} onClick={() => void send('import', {})}>
                  <Download className="size-3.5" /> Import
                </button>
              )}
            </div>
            {bing && data.keys && (
              <p className={hint}>Bing only gives recent months, and everything imported is kept. You can close this: the import continues.</p>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

export function SiteBing({ site, onChanged }: { site: { id: string; name: string }; onChanged: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className="btn flex items-center gap-1.5" onClick={() => setOpen(true)} aria-label={`Bing for ${site.name}`}>
        <ScanSearch className="size-3.5" /> Bing
      </button>
      {open && <BingDialog site={site} onClose={() => { setOpen(false); onChanged() }} />}
    </>
  )
}

/** What is keeping a site's Bing figures from coming in, for its row in the list of sites. */
export function BingWarnings({ warnings }: { warnings: BingWarning[] }) {
  return warnings.map((w) => (
    <div key={w.url} className="mt-2 text-[12.5px] wrap-anywhere">
      <Notice tone="over">
        <p><strong className="font-semibold">Bing, {w.url}:</strong> {w.message}</p>
        <p className="mt-0.5">{w.imported_at ? `Last imported on ${on(w.imported_at)}` : 'Never finished an import'}</p>
      </Notice>
    </div>
  ))
}

function Erase({ row, onClose, onErased }: { row: BingKept; onClose: () => void; onErased: () => void }) {
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const erase = async () => {
    setBusy(true)
    setProblem('')
    try {
      await api.post(`/bing/kept/${row.id}/delete`, { name: typed.trim() })
      onErased()
    } catch (e) {
      setProblem(failed(e))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Delete this history for good?</DialogTitle>
          <DialogDescription className="text-[13.5px] wrap-anywhere">Everything imported from Bing for {row.url}.</DialogDescription>
        </DialogHeader>
        <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void erase() }}>
          <Notice tone="over"><strong className="font-semibold">This can’t be undone.</strong> Bing only gives recent months, so older figures can’t be imported again.</Notice>
          <label className="flex flex-col gap-1.5">
            <span className="wrap-anywhere">Type <strong className="font-semibold">{row.url}</strong> to confirm</span>
            <Input value={typed} onChange={(e) => setTyped(e.target.value)} disabled={busy} autoComplete="off" autoCapitalize="none" spellCheck={false} className="h-9 font-mono text-[12.5px]" />
          </label>
          {problem && <Notice tone="over">{problem}</Notice>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="btn" disabled={busy} onClick={onClose}>Keep it</button>
            <button type="submit" className={danger} disabled={busy || typed.trim() !== row.url}>
              <Trash2 className="size-3.5" /> {busy ? 'Deleting…' : 'Delete for good'}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Below the list of sites, while there is any. */
export function KeptBingHistory({ rows, onChanged }: { rows: BingKept[]; onChanged: () => void }) {
  const [erasing, setErasing] = useState<BingKept | null>(null)
  // A row that is gone takes its dialog with it.
  useEffect(() => { if (erasing && !rows.some((r) => r.id === erasing.id)) setErasing(null) }, [rows, erasing])
  if (rows.length === 0) return null
  return (
    <section aria-label="Kept Bing history" className="mt-6">
      <h2 className="text-[15px] font-semibold">Kept Bing history</h2>
      <p className="mt-0.5 text-muted-foreground">No site uses these, so nothing new is imported. To use one again, open Bing on a site and choose it.</p>
      <div className="box mt-3 divide-y">
        {rows.map((k) => (
          <div key={k.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
            <div className="min-w-0">
              <div className="font-medium wrap-anywhere">{k.url}</div>
              <p className={hint}>{k.totals ? span(k.totals) : 'No daily totals'}</p>
            </div>
            <button type="button" className="btn flex items-center gap-1.5" onClick={() => setErasing(k)} aria-label={`Delete the history of ${k.url}`}>
              <Trash2 className="size-3.5" /> Delete
            </button>
          </div>
        ))}
      </div>
      {erasing && <Erase row={erasing} onClose={() => setErasing(null)} onErased={() => { setErasing(null); onChanged() }} />}
    </section>
  )
}
