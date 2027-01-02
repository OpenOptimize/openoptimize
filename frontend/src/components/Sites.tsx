// The websites the workspace writes for (decision 0053). Owners and admins change them;
// members and viewers see them. A site is a name, the parts of the web it covers and the
// countries it is written for. Its pages are found from its sitemaps, then read and profiled
// (issue #259).
import { useCallback, cloneElement, useEffect, useId, useState, type FormEvent, type ReactElement } from 'react'
import { BookOpen, FileSearch, Pencil, Plus, Trash2 } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { AddSite } from '@/components/AddSite'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { EraseHistory, KeepOrDelete, KeptHistory } from '@/components/SearchHistory'
import { AnalyticsWarnings, SiteAnalytics } from '@/components/SiteAnalytics'
import { BingWarnings, KeptBingHistory, SiteBing } from '@/components/SiteBing'
import { SearchWarnings, SiteSearchConsole } from '@/components/SiteSearchConsole'
import { Input } from '@/components/ui/input'
import { readPages as askToRead } from '@/components/site/Titles'
import { api, ApiError } from '@/lib/api'
import { usd } from '@/lib/format'
import type { BingKept, BingKey, BingWarning, AnalyticsWarning, GoogleProduct, GoogleStatus, KeptAnalytics, SiteAnalytics as AnalyticsState, KeptHistory as Kept, Market, SearchWarning, Site, SiteLimits, SiteScope, Sites as SitesList, SiteSearchConsole as SearchState } from '@/lib/types'
import { holdSites } from '@/lib/sites'
import { useLoad } from '@/lib/useLoad'
import { useSession } from '@/lib/session'
import { TurnedAway } from './site/TurnedAway'
import { SiteIcon } from './SiteIcon'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const area = 'w-full rounded-lg border border-input bg-transparent px-2.5 py-1.5 font-mono text-[12.5px] leading-normal outline-none placeholder:font-sans placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50'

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
  titleSuffix: string
  suffixFound: boolean
  /** Whether the ending was set by hand when the form opened. */
  suffixWasSet: boolean
  limits: Record<keyof SiteLimits, string>
}

function draftOf(site: Site, fallbackCountry: string): Draft {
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
    titleSuffix: site.title_suffix,
    suffixFound: !site.title_suffix_set,
    suffixWasSet: site.title_suffix_set,
    limits: Object.fromEntries(Object.entries(site.limits).map(([k, v]) => [k, String(v)])) as Draft['limits'],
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
    limits: Object.fromEntries(Object.entries(d.limits).map(([k, v]) => [k, Number(v)])),
    // Null: found again from the page titles each time they are read. Left out when it was
    // found already, so saving other changes keeps the ending found last.
    ...(d.suffixFound ? (d.suffixWasSet ? { title_suffix: null } : {}) : { title_suffix: d.titleSuffix }),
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

const LIMITS: [string, string, [keyof SiteLimits, string, number, 'any' | 1][]][] = [
  ['Losing clicks', 'Over 28 days, against the 28 before. A page has to pass both.', [
    ['losing_percent', 'Lost at least this % of its own clicks', 0.1, 'any'],
    ['losing_share', 'And at least this % of the site’s clicks', 0, 'any'],
    ['losing_least', 'But never fewer clicks than', 1, 1],
    ['losing_most', 'And never needing more than', 1, 1],
  ]],
  ['Close to the top', 'Over 28 days.', [
    ['close_from', 'Position from', 1, 'any'],
    ['close_to', 'Position to', 1, 'any'],
    ['close_impressions', 'Impressions, at least', 1, 1],
  ]],
]

function SiteDialog({ site, markets, onClose, onSaved }: {
  site: Site
  markets: Market[]
  onClose: () => void
  onSaved: () => void
}) {
  const [d, setD] = useState<Draft>(() => draftOf(site, markets[0]?.code ?? 'AU'))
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
      await api.put(`/sites/${site.id}`, { ...bodyOf(d), is_default: d.isDefault && !site.is_default })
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
          <DialogTitle className="text-[16px] font-semibold">Edit {site.name}</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            A whole website, or one part of it such as /au/.
          </DialogDescription>
        </DialogHeader>
        <form className="flex flex-col gap-4" onSubmit={(e) => void submit(e)}>
          <Field label="Name">
            <Input required autoFocus maxLength={120} value={d.name} onChange={(e) => set('name', e.target.value)} placeholder="Example AU" className="h-9" />
          </Field>
          <Field label="Home page">
            <Input required maxLength={2000} value={d.home} onChange={(e) => set('home', e.target.value)} placeholder="https://example.com/au/" className="h-9" />
          </Field>
          <Field label="Covers" hint="One per line, such as example.com/au/. Leave empty for the home page and everything under it.">
            <textarea rows={2} className={area} value={d.covers} onChange={(e) => set('covers', e.target.value)} placeholder="example.com/au/" />
          </Field>
          <Field label="Leaves out" hint="Parts to leave out, one per line.">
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

          <Field label="Sitemaps" hint="One address per line, read by Find pages. With this and Pages both empty, it looks in robots.txt, then at /sitemap.xml.">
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
              <label className="flex items-center gap-2.5">
                <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={d.suffixFound} onChange={(e) => set('suffixFound', e.target.checked)} />
                Find the title ending from the page titles
              </label>
              <Field label="Title ending" hint="The end your page titles share, such as | Example. It's left off when a title names a page.">
                <Input value={d.titleSuffix} disabled={d.suffixFound} onChange={(e) => set('titleSuffix', e.target.value)} placeholder="| Example" className="h-9 font-mono text-[12.5px]" />
              </Field>
            </div>
          </details>

          <details className="box px-3 py-2">
            <summary className="cursor-pointer font-medium">Opportunities</summary>
            <div className="mt-3 flex flex-col gap-4 pb-1">
              {LIMITS.map(([title, about, fields]) => (
                <fieldset key={title} className="flex flex-col gap-2">
                  <legend className="mb-2 font-medium">{title}<span className="block text-[12.5px] font-normal text-muted-foreground">{about}</span></legend>
                  {fields.map(([key, label, least, step]) => (
                    <label key={key} className="flex items-center justify-between gap-3">
                      {label}
                      <Input type="number" inputMode="decimal" required min={least} step={step} value={d.limits[key]} onChange={(e) => set('limits', { ...d.limits, [key]: e.target.value })} className="h-9 w-24 flex-none" />
                    </label>
                  ))}
                </fieldset>
              ))}
            </div>
          </details>

          <label className="flex items-center gap-2.5">
            <input
              type="checkbox"
              className="size-4 flex-none accent-(--brand)"
              checked={d.isDefault}
              disabled={site.is_default}
              onChange={(e) => set('isDefault', e.target.checked)}
            />
            Default site for new briefs
          </label>

          {error && <Notice tone="over">{error}</Notice>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
            <button type="submit" className={primary} disabled={busy || d.markets.length === 0}>
              {busy ? 'Saving…' : 'Save changes'}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** History to delete once its name is typed. */
type Erase = { product: GoogleProduct; id: string }

function DeleteSite({ site, onClose, onDeleted }: { site: Site; onClose: () => void; onDeleted: (erase: Erase[]) => void }) {
  // What only this site uses. Until it is known the site can't be deleted, so nobody learns of it too late.
  const search = useLoad(() => api.get<SearchState>(`/sites/${site.id}/search-console`), [site.id])
  const left = (search.data?.properties ?? []).flatMap((p) => (p.shared === 0 && p.history ? [{ id: p.id, name: p.site_url.replace(/^sc-domain:/, ''), history: p.history }] : []))
  const counted = useLoad(() => api.get<AnalyticsState>(`/sites/${site.id}/analytics`), [site.id])
  const visits = (counted.data?.properties ?? []).flatMap((p) => (p.shared === 0 && p.history ? [{ id: p.id, number: p.number, name: p.name, history: p.history }] : []))
  const [erase, setErase] = useState(false)
  const [eraseVisits, setEraseVisits] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const remove = async () => {
    setBusy(true)
    setError('')
    try {
      await api.delete(`/sites/${site.id}`)
      onDeleted([
        ...(erase ? left.map((p): Erase => ({ product: 'search_console', id: p.id })) : []),
        ...(eraseVisits ? visits.map((p): Erase => ({ product: 'analytics', id: p.id })) : []),
      ])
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
            {' Any WordPress connected to it is disconnected.'}
          </DialogDescription>
        </DialogHeader>
        {left.length > 0 && <KeepOrDelete product="search_console" histories={left} erase={erase} onChange={setErase} disabled={busy} />}
        {visits.length > 0 && <KeepOrDelete product="analytics" histories={visits} erase={eraseVisits} onChange={setEraseVisits} disabled={busy} />}
        {error && <Notice tone="over">{error}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={danger} disabled={busy || (!search.data && !search.error) || (!counted.data && !counted.error)} onClick={() => void remove()}>
            <Trash2 className="size-3.5" /> {busy ? 'Deleting…' : 'Delete site'}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

const BUSY = new Set<Site['find_status']>(['queued', 'finding'])
const day = (iso: string) => new Date(iso).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })
const pages = (n: number) => (n === 1 ? '1 page' : `${n.toLocaleString('en-AU')} pages`)

function reading(site: Site): string {
  if (site.index_status === 'queued') return 'Waiting to read pages…'
  if (site.index_status === 'finding') {
    const done = site.index_read + site.index_failed + site.index_excluded
    return `Reading pages… ${done.toLocaleString('en-AU')} of ${site.index_total.toLocaleString('en-AU')}`
  }
  if (site.index_status !== 'done') return ''
  const parts = [`${pages(site.index_read)} read`]
  if (site.index_failed > 0) parts.push(`${site.index_failed.toLocaleString('en-AU')} couldn't be read`)
  if (site.index_excluded > 0) parts.push(`${site.index_excluded.toLocaleString('en-AU')} left out`)
  parts.push(`cost ${usd(site.index_cost)}`)
  return `${parts.join(' · ')}${site.indexed_at ? ` on ${day(site.indexed_at)}` : ''}`
}

function found(site: Site): string {
  if (BUSY.has(site.find_status)) return 'Finding pages…'
  // Pages with clicks are listed before anyone has looked for the rest.
  if (site.find_status === 'idle' && site.page_count > 0) return `${pages(site.page_count)} listed so far`
  if (site.find_status === 'idle') return 'Pages not found yet'
  return `${pages(site.page_count)} found${site.found_at ? ` on ${day(site.found_at)}` : ''}`
}

function SiteRow({ site, manage, countryName, onEdit, onDelete, onFind, onRead, onChanged, searchConsole, analytics, warnings, amiss, bing, bingWarnings }: {
  site: Site
  manage: boolean
  searchConsole: boolean
  analytics: boolean
  amiss: AnalyticsWarning[]
  bing: boolean
  bingWarnings: BingWarning[]
  warnings: SearchWarning[]
  countryName: (code: string) => string
  onEdit: () => void
  onDelete: () => void
  onFind: () => void
  onRead: () => void
  onChanged: () => void
}) {
  const busy = BUSY.has(site.find_status) || BUSY.has(site.index_status)
  const read = reading(site)
  const covers = site.scopes.filter((s) => s.kind === 'include').map(scopeText)
  const out = site.scopes.filter((s) => s.kind === 'exclude').map(scopeText)
  const markets = site.markets.map((m) => countryName(m.country) + (m.is_primary && site.markets.length > 1 ? ' (main)' : ''))
  return (
    // Wraps by the room the row has, not the window: beside the Settings list a tablet leaves too
    // little for the details and the actions on one line.
    <div className="flex flex-wrap items-start gap-3 px-4 py-3.5 max-sm:px-3.5">
      <div className="min-w-0 flex-[1_1_16rem]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 font-medium wrap-anywhere"><SiteIcon site={site.home} className="mr-2" /><span>{site.name}</span></span>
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
        {read && <p className="text-[12.5px] text-muted-foreground" aria-live="polite">{read}</p>}
        {site.index_status === 'failed' && site.index_error && (
          <p className="text-[12.5px] text-(--over-fg)">{site.index_error}</p>
        )}
        <TurnedAway site={site} />
        <SearchWarnings warnings={warnings} />
        <AnalyticsWarnings warnings={amiss} />
        <BingWarnings warnings={bingWarnings} />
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
            <dt>Title ending</dt>
            <dd className="min-w-0 break-all">
              {site.title_suffix ? <span className="font-mono">{site.title_suffix}</span> : 'None'}
              {site.title_suffix_set ? ' (set by hand)' : ' (found from the page titles)'}
            </dd>
          </dl>
        </details>
      </div>
      {manage && (
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            className="btn flex items-center gap-1.5"
            onClick={onFind}
            disabled={busy}
            aria-label={`Find pages for ${site.name}`}
          >
            <FileSearch className="size-3.5" /> Find pages
          </button>
          <button
            type="button"
            className="btn flex items-center gap-1.5"
            onClick={onRead}
            disabled={busy || site.page_count === 0}
            aria-label={`Read pages of ${site.name}`}
          >
            <BookOpen className="size-3.5" /> Read pages
          </button>
          {searchConsole && <SiteSearchConsole site={site} onChanged={onChanged} />}
          {analytics && <SiteAnalytics site={site} onChanged={onChanged} />}
          {bing && <SiteBing site={site} onChanged={onChanged} />}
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
  // Without Google keys on the install there is nothing to offer (decision 0070).
  const google = useLoad(() => api.get<GoogleStatus>('/google'), [])
  const configured = google.data?.configured ?? false
  const manage = data?.can_manage ?? false
  // Looked at again each time a Search Console window closes, and every minute while this is open.
  const trouble = useLoad(() => (manage ? api.get<SearchWarning[]>('/search-console/warnings') : Promise.resolve([])), [manage], 60_000)
  const { reload: lookAgain } = trouble
  const [erasing, setErasing] = useState<Erase[]>([])
  const [removing, setRemoving] = useState(false)
  const history = useLoad(() => (manage ? api.get<Kept[]>('/search-console/kept') : Promise.resolve([])), [manage], removing ? 3000 : null)
  const { reload: lookAtHistory } = history
  // What a site has can be read, and let go of, with this install's keys gone.
  const searched = useLoad(() => (manage ? api.get<string[]>('/search-console/sites') : Promise.resolve([])), [manage])
  const { reload: lookWhich } = searched
  const counted = useLoad(() => (manage ? api.get<string[]>('/analytics/sites') : Promise.resolve([])), [manage])
  const { reload: lookWhichCounted } = counted
  const visits = useLoad(() => (manage ? api.get<KeptAnalytics[]>('/analytics/kept') : Promise.resolve([])), [manage], removing ? 3000 : null)
  const { reload: lookAtVisits } = visits
  const amiss = useLoad(() => (manage ? api.get<AnalyticsWarning[]>('/analytics/warnings') : Promise.resolve([])), [manage], 60_000)
  const { reload: lookAtAmiss } = amiss
  const kept = history.data ?? []
  const keptVisits = visits.data ?? []
  // Bing is offered once there is a key, and stays for what a site already has.
  const bingKeys = useLoad(() => (manage ? api.get<BingKey[]>('/bing/keys') : Promise.resolve([])), [manage])
  const bingLinked = useLoad(() => (manage ? api.get<string[]>('/bing/linked') : Promise.resolve([])), [manage])
  const bingTrouble = useLoad(() => (manage ? api.get<BingWarning[]>('/bing/warnings') : Promise.resolve([])), [manage], 60_000)
  const bingKept = useLoad(() => (manage ? api.get<BingKept[]>('/bing/kept') : Promise.resolve([])), [manage])
  const { reload: lookLinked } = bingLinked
  const { reload: lookBingTrouble } = bingTrouble
  const { reload: lookBingKept } = bingKept
  // Looked at again until what is on its way out is gone.
  if ([...kept, ...keptVisits].some((k) => k.deleting) !== removing) setRemoving(!removing)
  const { meta } = useSession()
  const markets = meta?.markets ?? [{ code: 'AU', name: 'Australia' }]
  const countryName = (code: string) => markets.find((m) => m.code === code)?.name ?? code
  const [editing, setEditing] = useState<Site | 'new' | null>(null)
  const [deleting, setDeleting] = useState<Site | null>(null)
  // Create site in Integrations leads here, naming the property to start from.
  const [params, setParams] = useSearchParams()
  const adding = params.get('add')
  const closeForm = () => {
    setEditing(null)
    if (adding !== null) setParams((p) => { p.delete('add'); return p }, { replace: true })
  }
  const [findError, setFindError] = useState('')
  const sites = data?.sites ?? []
  // The menu lists them too, so one added or renamed here is there at once.
  useEffect(() => {
    if (data) holdSites(data.sites)
  }, [data])
  const working = sites.some((s) => BUSY.has(s.find_status) || BUSY.has(s.index_status))

  // Check back every few seconds while a site's pages are being found or read.
  useEffect(() => {
    if (!working) return
    const timer = window.setInterval(() => void reload(), 3000)
    return () => window.clearInterval(timer)
  }, [working, reload])

  const reloadRow = useCallback(() => { void reload(); void lookAgain(); void lookAtHistory(); void lookWhich(); void lookLinked(); void lookBingTrouble(); void lookBingKept(); void lookAtVisits(); void lookAtAmiss(); void lookWhichCounted() }, [reload, lookAgain, lookAtHistory, lookWhich, lookLinked, lookBingTrouble, lookBingKept, lookAtVisits, lookAtAmiss, lookWhichCounted])

  const findPages = async (site: Site) => {
    setFindError('')
    try {
      await api.post(`/sites/${site.id}/find-pages`, {})
    } catch (err) {
      setFindError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    }
    void reload()
  }

  const readPages = async (site: Site) => {
    setFindError('')
    try {
      await askToRead(site)
    } catch (err) {
      setFindError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    }
    void reload()
  }

  return (
    // Settings → Sites heads it, so the list starts with what it is for and how to add one.
    <section aria-label="Sites">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <p className="min-w-0 flex-1 basis-[320px] text-muted-foreground">
          The websites this workspace writes for.
        </p>
        {manage && (
          <button type="button" className={primary} onClick={() => setEditing('new')}>
            <Plus className="size-3.5" /> Add site
          </button>
        )}
      </div>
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
              <SiteRow key={site.id} site={site} manage={manage} searchConsole={configured || kept.length > 0 || (searched.data ?? []).includes(site.id)} analytics={configured || keptVisits.length > 0 || (counted.data ?? []).includes(site.id)} amiss={(amiss.data ?? []).filter((w) => w.site_id === site.id)} warnings={(trouble.data ?? []).filter((w) => w.site_id === site.id)} bing={(bingKeys.data ?? []).length > 0 || (bingLinked.data ?? []).includes(site.id) || (bingKept.data ?? []).length > 0} bingWarnings={(bingTrouble.data ?? []).filter((w) => w.site_id === site.id)} countryName={countryName} onEdit={() => setEditing(site)} onDelete={() => setDeleting(site)} onFind={() => void findPages(site)} onRead={() => void readPages(site)} onChanged={reloadRow} />
            ))}
          </div>
        )
      )}
      <KeptHistory product="search_console" rows={kept} onErase={(id) => setErasing([{ product: 'search_console', id }])} />
      <KeptHistory product="analytics" rows={keptVisits} onErase={(id) => setErasing([{ product: 'analytics', id }])} />
      <KeptBingHistory rows={bingKept.data ?? []} onChanged={reloadRow} />
      {(editing === 'new' || (adding !== null && manage)) && (
        <AddSite start={adding ?? ''} markets={markets} onClose={closeForm} onAdded={() => { closeForm(); reloadRow() }} />
      )}
      {editing && editing !== 'new' && (
        <SiteDialog
          site={editing}
          markets={markets}
          onClose={closeForm}
          onSaved={() => { closeForm(); void reload() }}
        />
      )}
      {deleting && <DeleteSite site={deleting} onClose={() => setDeleting(null)} onDeleted={(ids) => { setDeleting(null); setErasing(ids); reloadRow() }} />}
      {erasing.length > 0 && <EraseHistory key={erasing[0].id} product={erasing[0].product} id={erasing[0].id} onClose={() => { setErasing(erasing.slice(1)); void lookAtHistory(); void lookAtVisits() }} />}
    </section>
  )
}
