// Adding many sites at once from the Search Console properties already connected (decision 0223). Each is asked
// about and added by itself, so one that fails doesn't hold up the rest.
import { useRef, useState } from 'react'
import { Check } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { AT_ONCE, bodyOf, clashes, named, rowOf, sitesOf, type NewRow } from '@/lib/add-several'
import { api } from '@/lib/api'
import { plural, useSites } from '@/lib/sites'
import type { AboutProperty, Market, Site, WorkspaceProperties } from '@/lib/types'

type Property = WorkspaceProperties['properties'][number]
const primary = 'flex h-8 flex-none items-center justify-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40 max-sm:h-10'
const select = 'h-9 w-full rounded-lg border border-input bg-transparent px-2 text-[13.5px] outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50'
const box = 'size-4 flex-none accent-(--brand)'
const said = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong. Try again.')

export function AddSeveral({ properties, markets, onClose, onAdded }: { properties: Property[]; markets: Market[]; onClose: () => void; onAdded: (sites: Site[]) => void }) {
  const { sites } = useSites()
  const [picked, setPicked] = useState(() => new Set<string>())
  const [rows, setRows] = useState<NewRow[] | null>(null)
  const [figures, setFigures] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const made = useRef<Site[]>([])
  const put = (key: string, change: Partial<NewRow>) => setRows((now) => now && now.map((r) => (r.property.site_url === key ? { ...r, ...change } : r)))

  const ask = async () => {
    const wanted = properties.filter((p) => picked.has(p.site_url))
    setRows(wanted.map(rowOf))
    const queue = [...wanted]
    const next = async () => {
      for (let p = queue.shift(); p; p = queue.shift()) {
        const { level, site_url } = p
        try {
          const about = await api.post<AboutProperty>('/search-console/about', { level, site_url })
          put(site_url, { state: 'ready', about, name: about.name, country: about.country ?? '' })
        } catch (e) {
          put(site_url, { state: 'lost', said: said(e), on: false })
        }
      }
    }
    await Promise.all(Array.from({ length: AT_ONCE }, next))
  }

  const clash = clashes(rows ?? [], sites ?? [])
  const chosen = (rows ?? []).filter((r) => r.on && r.state !== 'added' && !clash.has(r.property.site_url))
  const count = chosen.reduce((n, r) => n + sitesOf(r).length, 0)
  const asking = (rows ?? []).filter((r) => r.state === 'asking').length
  const whole = chosen.length > 0 && chosen.every((r) => r.about && (r.split || (r.name.trim() && r.country)))
  const finish = () => (made.current.length ? onAdded(made.current) : onClose())

  const add = async () => {
    setBusy(true)
    let failed = false
    for (const row of chosen) {
      const key = row.property.site_url
      put(key, { state: 'adding', said: '' })
      try {
        made.current.push(...await api.post<Site[]>('/new-sites', bodyOf(row, figures === true)))
        put(key, { state: 'added' })
      } catch (e) {
        failed = true
        put(key, { state: 'ready', said: said(e) })
      }
    }
    setBusy(false)
    if (!failed) finish()
  }

  const all = picked.size === properties.length
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) finish() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[680px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Add several sites</DialogTitle>
          <DialogDescription className="text-[13.5px]">{rows ? 'Check what Google says of each. You can change it all later.' : 'Search Console properties that have no site yet.'}</DialogDescription>
        </DialogHeader>
        {!rows && (
          <>
            <div className="box max-h-[min(420px,55dvh)] divide-y overflow-y-auto">
              <label className="flex cursor-pointer items-center gap-2.5 px-3 py-2.5 font-medium"><input type="checkbox" className={box} checked={all} onChange={() => setPicked(new Set(all ? [] : properties.map((p) => p.site_url)))} />All {properties.length}</label>
              {properties.map((p) => (
                <label key={p.site_url} className="flex cursor-pointer items-center gap-2.5 px-3 py-2.5 hover:bg-muted">
                  <input type="checkbox" className={box} checked={picked.has(p.site_url)} onChange={(e) => setPicked((now) => { const next = new Set(now); if (e.target.checked) next.add(p.site_url); else next.delete(p.site_url); return next })} />
                  <span className="min-w-0 wrap-anywhere">{named(p.site_url)}</span>
                </label>
              ))}
            </div>
            <DialogFooter>
              <button type="button" className="btn justify-center max-sm:h-10!" onClick={onClose}>Cancel</button>
              <button type="button" className={primary} disabled={!picked.size} onClick={() => void ask()}>Next</button>
            </DialogFooter>
          </>
        )}
        {rows && (
          <form className="grid min-w-0 gap-4" onSubmit={(e) => { e.preventDefault(); if (whole && figures !== null && !busy && !asking) void add() }}>
            {asking > 0 && <p role="status" className="text-muted-foreground">Asking Google about {plural(asking, 'more property', 'more properties')}…</p>}
            <ul className="box max-h-[min(400px,45dvh)] divide-y overflow-y-auto">
              {rows.map((r) => <Row key={r.property.site_url} row={r} clash={clash.get(r.property.site_url)} markets={markets} busy={busy} put={(change) => put(r.property.site_url, change)} />)}
            </ul>
            <fieldset disabled={busy} className="grid gap-1.5">
              <legend className="mb-1.5 font-medium">Import their figures now?</legend>
              <label className="flex items-start gap-2.5"><input type="radio" name="figures" className={`mt-0.5 ${box}`} checked={figures === true} onChange={() => setFigures(true)} /><span>Yes, everything Google has. <span className="text-muted-foreground">Free, and a big site can take many hours. The rest wait their turn.</span></span></label>
              <label className="flex items-start gap-2.5"><input type="radio" name="figures" className={`mt-0.5 ${box}`} checked={figures === false} onChange={() => setFigures(false)} /><span>Not yet. <span className="text-muted-foreground">Start them later under Settings → Sites, with Search Console on the site’s row.</span></span></label>
            </fieldset>
            {rows.some((r) => r.said && r.state === 'ready') && <Notice tone="over">{made.current.length ? 'Some could not be added. The others are in.' : 'None could be added.'}</Notice>}
            <DialogFooter>
              <button type="button" className="btn justify-center max-sm:h-10!" disabled={busy} onClick={finish}>{made.current.length ? 'Done' : 'Cancel'}</button>
              <button type="submit" className={primary} disabled={busy || asking > 0 || !whole || figures === null}>{busy ? 'Adding…' : `Add ${plural(count, 'site')}`}</button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

function Row({ row, clash, markets, busy, put }: { row: NewRow; clash?: string; markets: Market[]; busy: boolean; put: (change: Partial<NewRow>) => void }) {
  const { about, state } = row
  const address = named(row.property.site_url)
  const home = about ? named(about.home) : ''
  const open = state === 'ready' && row.on && !clash
  // A country folder can be what clashes, so the choice stays where it can be undone.
  const splits = (open || (state === 'ready' && row.on && row.split)) && !!about?.folders.length
  const off = busy || state !== 'ready' || !!clash
  return (
    <li className="grid gap-2 px-3 py-2.5">
      <label className="flex items-center gap-2.5">
        {state === 'added' ? <Check aria-hidden className="size-4 flex-none text-good" /> : <input type="checkbox" className={box} checked={row.on && !clash} disabled={off} onChange={(e) => put({ on: e.target.checked })} />}
        <span className="min-w-0 flex-1 wrap-anywhere">{address}{about && home !== address && <span className="text-muted-foreground"> as {home}</span>}</span>
        <span className="flex-none text-[12.5px] text-muted-foreground">{{ asking: 'Asking…', adding: 'Adding…', added: 'Added', lost: 'No answer', ready: '' }[state]}</span>
      </label>
      {clash && <p className="pl-[26px] text-[12.5px] text-muted-foreground">{row.split ? 'A folder of it has the same' : 'Same'} address as {clash}, so it is left out.</p>}
      {row.said && <p role="alert" className="pl-[26px] text-[12.5px] text-over">{row.said}</p>}
      {open && !row.split && (
        <div className="grid gap-2 pl-[26px] sm:grid-cols-[1fr_190px]">
          <Input aria-label={`Name for ${address}`} required maxLength={120} className="h-9" value={row.name} disabled={busy} onChange={(e) => put({ name: e.target.value })} />
          <select aria-label={`Main country for ${address}`} required className={select} value={row.country} disabled={busy} onChange={(e) => put({ country: e.target.value })}>
            <option value="" disabled>Main country</option>
            {markets.map((m) => <option key={m.code} value={m.code}>{m.name}</option>)}
          </select>
        </div>
      )}
      {splits && <label className="flex items-center gap-2.5 pl-[26px]"><input type="checkbox" className={box} checked={row.split} disabled={busy} onChange={(e) => put({ split: e.target.checked })} />Make a site for each country: {about.folders.map((f) => new URL(f.home).pathname).join(', ')}</label>}
    </li>
  )
}
