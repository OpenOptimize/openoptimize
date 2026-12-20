// The websites the workspace writes for (decision 0053). Owners and admins change them;
// members and viewers see them. A site is a name, the parts of the web it covers and the
// countries it is written for: nothing is read from the web yet.
import { cloneElement, useEffect, useId, useState, type FormEvent, type ReactElement } from 'react'
import { FileSearch, Pencil, Plus, Trash2 } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { usd } from '@/lib/format'
import type { Market, Site, SiteScope, Sites as SitesList } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useSession } from '@/lib/session'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-white hover:opacity-90 disabled:opacity-40'
const area = 'w-full rounded-lg border border-input bg-transparent px-2.5 py-1.5 font-mono text-[12.5px] leading-normal outline-none placeholder:font-sans placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50'
const DEFAULT_EXCLUDE = ['/tag/', '/author/', '/page/', '/category/']

const lines = (text: string) => text.split('\n').map((l) => l.trim()).filter(Boolean)

/** `example.com/au/` (with or without https://) as the host and path a scope covers. */
export function parseScope(line: string, kind: SiteScope['kind']): SiteScope {
  const bare = line.replace(/^[a-z]+:\/\//i, '')
  const slash = bare.indexOf('/')
  return slash < 0
    ? { host: bare, path: '/', kind }
    : { host: bare.slice(0, slash), path: bare.slice(slash) || '/', kind }
}

export const scopeText = (s: SiteScope) => `${s.host}${s.path}`

type Draft = {
  name: string
  home: string
  covers: string
  leavesOut: string
  markets: string[]
  primaryMarket: string
  sitemaps: string
  pages: string
  rate: string
  respectRobots: boolean
  include: string
  exclude: string
  isDefault: boolean
}

function draftOf(site: Site | null, fallbackCountry: string, first: boolean): Draft {
  if (!site) {
    return {
      name: '', home: '', covers: '', leavesOut: '', markets: [fallbackCountry], primaryMarket: fallbackCountry,
      sitemaps: '', pages: '', rate: '2', respectRobots: true, include: '', exclude: DEFAULT_EXCLUDE.join('\n'), isDefault: first,
    }
  }
  return {
    name: site.name,
    home: site.home,
    covers: site.scopes.filter((s) => s.kind === 'include').map(scopeText).join('\n'),
    leavesOut: site.scopes.filter((s) => s.kind === 'exclude').map(scopeText).join('\n'),
    markets: site.markets.map((m) => m.country),
    primaryMarket: site.markets.find((m) => m.is_primary)?.country ?? site.markets[0]?.country ?? fallbackCountry,
    sitemaps: site.sitemaps.join('\n'),
    pages: site.pages.join('\n'),
    rate: String(site.rate),
    respectRobots: site.respect_robots,
    include: site.include.join('\n'),
    exclude: site.exclude.join('\n'),
    isDefault: site.is_default,
  }
}

function bodyOf(d: Draft) {
  return {
    name: d.name,
    home: d.home,
    scopes: [...lines(d.covers).map((l) => parseScope(l, 'include')), ...lines(d.leavesOut).map((l) => parseScope(l, 'exclude'))],
    markets: d.markets.map((country) => ({ country, language: 'en', is_primary: country === d.primaryMarket })),
    sitemaps: lines(d.sitemaps),
    pages: lines(d.pages),
    rate: Number(d.rate),
    respect_robots: d.respectRobots,
    include: lines(d.include),
    exclude: lines(d.exclude),
    is_default: d.isDefault,
  }
}

// The hint sits outside the label and describes the control, so it is read after the
// field's name rather than as part of it.
function Field({ label, hint, children }: { label: string; hint?: string; children: ReactElement<{ 'aria-describedby'?: string }> }) {
  const id = useId()
  return (
    <div className="flex flex-col gap-1.5">
      <label className="flex flex-col gap-1.5">
        <span className="font-medium">{label}</span>
        {hint ? cloneElement(children, { 'aria-describedby': `${id}-hint` }) : children}
      </label>
      {hint && <span id={`${id}-hint`} className="text-[12.5px] text-muted-foreground">{hint}</span>}
    </div>
  )
}

function SiteDialog({ site, first, markets, onClose, onSaved }: {
  site: Site | null
  first: boolean
  markets: Market[]
  onClose: () => void
  onSaved: () => void
}) {
  const [d, setD] = useState<Draft>(() => draftOf(site, markets[0]?.code ?? 'AU', first))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setD((prev) => ({ ...prev, [key]: value }))

  const flipMarket = (code: string) => {
    const on = d.markets.includes(code)
    const next = on ? d.markets.filter((c) => c !== code) : [...d.markets, code]
    setD((prev) => ({ ...prev, markets: next, primaryMarket: next.includes(prev.primaryMarket) ? prev.primaryMarket : next[0] ?? '' }))
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      // Sent as true only when this edit makes the site the default: one that already was
      // when the dialog opened sends false, so a move made meanwhile by someone else stands.
      if (site) await api.put(`/sites/${site.id}`, { ...bodyOf(d), is_default: d.isDefault && !site.is_default })
      // The first site is the default whatever is sent. Sending true for it would, if another
      // admin's first site landed meanwhile, take the default from theirs unasked.
      else await api.post('/sites', { ...bodyOf(d), is_default: d.isDefault && !first })
      onSaved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[560px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">{site ? `Edit ${site.name}` : 'Add a site'}</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            A site is the part of the web a brief is written for. Two sites can overlap, such as a whole domain and its /au/ section.
          </DialogDescription>
        </DialogHeader>
        <form className="flex flex-col gap-4" onSubmit={(e) => void submit(e)}>
          <Field label="Name">
            <Input required autoFocus maxLength={120} value={d.name} onChange={(e) => set('name', e.target.value)} placeholder="Example AU" className="h-9" />
          </Field>
          <Field label="Home page">
            <Input required maxLength={2000} value={d.home} onChange={(e) => set('home', e.target.value)} placeholder="https://example.com/au/" className="h-9" />
          </Field>
          <Field label="Covers" hint="One per line, such as example.com/au/ or help.example.com. Leave it empty to cover the home page and everything under it.">
            <textarea rows={2} className={area} value={d.covers} onChange={(e) => set('covers', e.target.value)} placeholder="example.com/au/" />
          </Field>
          <Field label="Leaves out" hint="Parts inside what it covers that belong to no brief here, one per line.">
            <textarea rows={2} className={area} value={d.leavesOut} onChange={(e) => set('leavesOut', e.target.value)} placeholder="example.com/au/careers/" />
          </Field>

          <fieldset className="flex flex-col gap-1.5">
            <legend className="mb-1.5 font-medium">Countries</legend>
            <div className="box divide-y">
              {markets.map((m) => {
                const on = d.markets.includes(m.code)
                return (
                  <div key={m.code} className="flex items-center gap-3 px-3 py-2">
                    <label className="flex flex-1 items-center gap-2.5">
                      <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={on} onChange={() => flipMarket(m.code)} />
                      {m.name}
                    </label>
                    {on && (
                      <label className="flex items-center gap-1.5 text-[12.5px] text-muted-foreground">
                        <input type="radio" name="primary-market" className="accent-(--brand)" checked={d.primaryMarket === m.code} onChange={() => set('primaryMarket', m.code)} />
                        Main
                      </label>
                    )}
                  </div>
                )
              })}
            </div>
            <span className="text-[12.5px] text-muted-foreground">English only in this release. The main country is the one its searches use first.</span>
          </fieldset>

          <Field label="Sitemaps" hint="One address per line. Nothing is read yet: finding pages comes in a later release.">
            <textarea rows={2} className={area} value={d.sitemaps} onChange={(e) => set('sitemaps', e.target.value)} placeholder="https://example.com/sitemap.xml" />
          </Field>
          <Field label="Pages" hint="Page addresses to add by hand, one per line.">
            <textarea rows={2} className={area} value={d.pages} onChange={(e) => set('pages', e.target.value)} placeholder="https://example.com/au/gutter-guards" />
          </Field>

          <details className="box px-3 py-2">
            <summary className="cursor-pointer font-medium">Reading the site</summary>
            <div className="mt-3 flex flex-col gap-3 pb-1">
              <Field label="Pages a second" hint="How fast pages will be read, at most. Between 0.1 and 10.">
                <Input type="number" inputMode="decimal" min={0.1} max={10} step="any" value={d.rate} onChange={(e) => set('rate', e.target.value)} className="h-9 w-28" />
              </Field>
              <label className="flex items-center gap-2.5">
                <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={d.respectRobots} onChange={(e) => set('respectRobots', e.target.checked)} />
                Follow the site's robots.txt
              </label>
              <Field label="Only paths under" hint="Leave empty to read every path the site covers.">
                <textarea rows={2} className={area} value={d.include} onChange={(e) => set('include', e.target.value)} placeholder="/au/" />
              </Field>
              <Field label="Skip paths under" hint="Usually lists of other pages rather than pages to link to.">
                <textarea rows={3} className={area} value={d.exclude} onChange={(e) => set('exclude', e.target.value)} />
              </Field>
            </div>
          </details>

          <label className="flex items-center gap-2.5">
            <input
              type="checkbox"
              className="size-4 flex-none accent-(--brand)"
              checked={d.isDefault || first}
              disabled={first || Boolean(site?.is_default)}
              onChange={(e) => set('isDefault', e.target.checked)}
            />
            Default site for new briefs
          </label>

          {error && <Notice tone="over">{error}</Notice>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
            <button type="submit" className={primary} disabled={busy || d.markets.length === 0}>
              {busy ? 'Saving…' : site ? 'Save changes' : 'Add site'}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function DeleteSite({ site, onClose, onDeleted }: { site: Site; onClose: () => void; onDeleted: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const remove = async () => {
    setBusy(true)
    setError('')
    try {
      await api.delete(`/sites/${site.id}`)
      onDeleted()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  const briefs = site.briefs === 1 ? 'Its brief stays' : `Its ${site.briefs} briefs stay`
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Delete {site.name}?</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            {site.briefs > 0 ? `${briefs}, written for no site.` : 'No brief is written for it.'}
            {site.is_default ? ' The oldest site left becomes the default.' : ''}
          </DialogDescription>
        </DialogHeader>
        {error && <Notice tone="over">{error}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={danger} disabled={busy} onClick={() => void remove()}>
            <Trash2 className="size-3.5" /> {busy ? 'Deleting…' : 'Delete site'}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

const BUSY = new Set<Site['find_status']>(['queued', 'finding'])

function found(site: Site): string {
  if (BUSY.has(site.find_status)) return 'Finding pages…'
  if (site.find_status === 'idle') return 'Pages not found yet'
  const count = site.page_count === 1 ? '1 page' : `${site.page_count.toLocaleString('en-AU')} pages`
  const when = site.found_at ? new Date(site.found_at).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' }) : ''
  return `${count} found${when ? ` on ${when}` : ''}`
}

function SiteRow({ site, manage, countryName, onEdit, onDelete, onFind }: {
  site: Site
  manage: boolean
  countryName: (code: string) => string
  onEdit: () => void
  onDelete: () => void
  onFind: () => void
}) {
  const covers = site.scopes.filter((s) => s.kind === 'include').map(scopeText)
  const out = site.scopes.filter((s) => s.kind === 'exclude').map(scopeText)
  const markets = site.markets.map((m) => countryName(m.country) + (m.is_primary && site.markets.length > 1 ? ' (main)' : ''))
  return (
    <div className="flex items-start gap-3 px-4 py-3.5 max-sm:flex-wrap max-sm:px-3.5">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{site.name}</span>
          {site.is_default && <span className="tag h-[20px]! px-2! text-[11px]!">Default</span>}
        </div>
        <p className="truncate font-mono text-[12.5px] text-muted-foreground" title={[covers.join(', '), out.length > 0 ? `leaves out ${out.join(', ')}` : ''].filter(Boolean).join(' · ')}>
          {covers.join(', ')}{out.length > 0 && <span> · leaves out {out.join(', ')}</span>}
        </p>
        <p className="text-[12.5px] text-muted-foreground">
          {markets.join(', ')} · {site.briefs === 1 ? '1 brief' : `${site.briefs} briefs`}
        </p>
        <p className="text-[12.5px] text-muted-foreground" aria-live="polite">
          {found(site)}
          {site.page_count > 0 && !BUSY.has(site.find_status) && (
            <span> · reading them all costs at most {usd(site.read_cost_max)}, and nothing when the site allows plain reads</span>
          )}
        </p>
        {site.find_status === 'failed' && site.find_error && (
          <p className="text-[12.5px] text-(--over-fg)">{site.find_error}</p>
        )}
        <details className="mt-1 text-[12.5px] text-muted-foreground">
          <summary className="cursor-pointer">Details</summary>
          <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            <dt>Home page</dt>
            <dd className="min-w-0 break-all font-mono">{site.home}</dd>
            <dt>Covers</dt>
            <dd className="min-w-0 break-all font-mono">{covers.join(', ')}</dd>
            {out.length > 0 && (<><dt>Leaves out</dt><dd className="min-w-0 break-all font-mono">{out.join(', ')}</dd></>)}
            <dt>Sitemaps</dt>
            <dd className="min-w-0 break-all font-mono">{site.sitemaps.length > 0 ? site.sitemaps.join(', ') : 'None'}</dd>
            <dt>Pages</dt>
            <dd className="min-w-0 break-all font-mono">{site.pages.length > 0 ? site.pages.join(', ') : 'None added by hand'}</dd>
            <dt>Reading</dt>
            <dd>
              {site.rate} {site.rate === 1 ? 'page' : 'pages'} a second · {site.respect_robots ? 'follows' : 'ignores'} robots.txt
            </dd>
            {site.include.length > 0 && (<><dt>Reads only</dt><dd className="font-mono">{site.include.join(', ')}</dd></>)}
            {site.exclude.length > 0 && (<><dt>Skips</dt><dd className="font-mono">{site.exclude.join(', ')}</dd></>)}
            {site.find_problems.length > 0 && (
              <><dt>Couldn't read</dt><dd className="min-w-0 break-all">{site.find_problems.join('; ')}</dd></>
            )}
          </dl>
        </details>
      </div>
      {manage && (
        <div className="flex flex-none gap-1.5">
          <button
            type="button"
            className="btn flex items-center gap-1.5"
            onClick={onFind}
            disabled={BUSY.has(site.find_status)}
            aria-label={`Find pages for ${site.name}`}
          >
            <FileSearch className="size-3.5" /> Find pages
          </button>
          <button type="button" className="btn flex items-center gap-1.5" onClick={onEdit} aria-label={`Edit ${site.name}`}>
            <Pencil className="size-3.5" /> Edit
          </button>
          <button type="button" className="btn grid place-items-center" onClick={onDelete} aria-label={`Delete ${site.name}`}>
            <Trash2 className="size-3.5" />
          </button>
        </div>
      )}
    </div>
  )
}

export function Sites() {
  const { data, error, loading, reload } = useLoad(() => api.get<SitesList>('/sites'), [])
  const { meta } = useSession()
  const markets = meta?.markets ?? [{ code: 'AU', name: 'Australia' }]
  const countryName = (code: string) => markets.find((m) => m.code === code)?.name ?? code
  const [editing, setEditing] = useState<Site | 'new' | null>(null)
  const [deleting, setDeleting] = useState<Site | null>(null)
  const [findError, setFindError] = useState('')
  const manage = data?.can_manage ?? false
  const sites = data?.sites ?? []
  const working = sites.some((s) => BUSY.has(s.find_status))

  // Check back every few seconds while a site's pages are being found.
  useEffect(() => {
    if (!working) return
    const timer = window.setInterval(() => void reload(), 3000)
    return () => window.clearInterval(timer)
  }, [working, reload])

  const findPages = async (site: Site) => {
    setFindError('')
    try {
      await api.post(`/sites/${site.id}/find-pages`, {})
    } catch (err) {
      setFindError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    }
    void reload()
  }

  return (
    <section className="mt-10" aria-labelledby="sites-heading">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="sites-heading" className="font-semibold">Sites</h2>
        {manage && (
          <button type="button" className={primary} onClick={() => setEditing('new')}>
            <Plus className="size-3.5" /> Add site
          </button>
        )}
      </div>
      <p className="mt-1 text-muted-foreground">
        The websites this workspace writes for. Everyone in the workspace sees every site; a site doesn't limit who sees which brief.
        {!manage && ' Only an owner or admin can change them.'}
      </p>
      {error && <div className="mt-3"><Notice tone="over">{error.message}</Notice></div>}
      {findError && <div className="mt-3"><Notice tone="over">{findError}</Notice></div>}
      {!data && loading ? (
        <p className="py-6 text-muted-foreground">Loading…</p>
      ) : data && (
        sites.length === 0 ? (
          <div className="box mt-4 px-4 py-5 text-muted-foreground">
            No sites yet.{manage ? ' Add one to say which website briefs are written for.' : ''}
          </div>
        ) : (
          <div className="box mt-4 divide-y">
            {sites.map((site) => (
              <SiteRow key={site.id} site={site} manage={manage} countryName={countryName} onEdit={() => setEditing(site)} onDelete={() => setDeleting(site)} onFind={() => void findPages(site)} />
            ))}
          </div>
        )
      )}
      {editing && (
        <SiteDialog
          site={editing === 'new' ? null : editing}
          first={sites.length === 0}
          markets={markets}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); void reload() }}
        />
      )}
      {deleting && <DeleteSite site={deleting} onClose={() => setDeleting(null)} onDeleted={() => { setDeleting(null); void reload() }} />}
    </section>
  )
}
