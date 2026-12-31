// Adding a site (decision 0096): from a Search Console property, or by typing any address. The
// rest of what a site can be told keeps its defaults, and is changed under Edit.
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { AddSeveral } from '@/components/AddSeveral'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import type { AboutProperty, GoogleStatus, Market, Site, WorkspaceProperties } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

type Property = WorkspaceProperties['properties'][number]
const primary = 'flex h-8 flex-none items-center justify-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const select = 'h-9 w-full rounded-lg border border-input bg-transparent px-2 text-[13.5px] outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50'
const said = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
const named = (siteUrl: string) => siteUrl.replace(/^sc-domain:/, '')

/** The address someone is typing, once it is one. */
export function typedAddress(text: string): URL | null {
  const bare = text.trim()
  if (!bare || /\s/.test(bare)) return null
  try {
    const url = new URL(/^https?:\/\//i.test(bare) ? bare : `https://${bare}`)
    return /^[^.]+(\.[^.]+)+$/.test(url.hostname) ? url : null
  } catch {
    return null
  }
}

/** The narrowest property that holds an address: a folder's before its website's, a website's before its domain's. */
export function propertyFor(url: URL, properties: Property[]): Property | null {
  const host = url.hostname.replace(/^www\./, '')
  const holds = (p: Property) => {
    if (!p.readable) return false
    if (p.site_url.startsWith('sc-domain:')) return host === named(p.site_url) || host.endsWith(`.${named(p.site_url)}`)
    const at = new URL(p.site_url)
    return at.hostname.replace(/^www\./, '') === host && url.pathname.startsWith(at.pathname)
  }
  const width = (p: Property) => (p.site_url.startsWith('sc-domain:') ? 0 : p.site_url.length)
  return properties.filter(holds).sort((a, b) => width(b) - width(a))[0] ?? null
}

/** What to call a website typed by hand: the first word of its address. */
const nameFor = (url: URL) => {
  const word = url.hostname.replace(/^www\./, '').split('.')[0]
  return word[0].toUpperCase() + word.slice(1)
}

export function AddSite({ start, markets, onClose, onAdded }: {
  /** The property to start from, or empty. */
  start: string
  markets: Market[]
  onClose: () => void
  onAdded: (sites: Site[]) => void
}) {
  const google = useLoad(() => api.get<GoogleStatus>('/google'), [])
  const connected = Boolean(google.data?.configured && (google.data.organisation || google.data.workspace))
  const listed = useLoad(() => (connected ? api.get<WorkspaceProperties>('/search-console/properties') : Promise.resolve(null)), [connected])
  const properties = (listed.data?.properties ?? []).filter((p) => p.readable)
  const looking = (google.loading && !google.data) || (connected && listed.loading && !listed.data)

  const [picked, setPicked] = useState('')
  const [about, setAbout] = useState<AboutProperty | null>(null)
  const [asking, setAsking] = useState(false)
  const [address, setAddress] = useState('')
  // Null until someone types one, so a better guess can still take its place.
  const [name, setName] = useState<string | null>(null)
  const [country, setCountry] = useState('')
  const [folders, setFolders] = useState<string[]>([])
  const [link, setLink] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [many, setMany] = useState(false)

  // The property asked about last: an answer about one since left is dropped.
  const latest = useRef('')
  const pick = useCallback(async (p: Property) => {
    latest.current = p.site_url
    setPicked(p.site_url)
    setAbout(null)
    setAddress('')
    setName(null)
    setCountry('')
    setFolders([])
    setError('')
    setAsking(true)
    try {
      const got = await api.post<AboutProperty>('/search-console/about', { level: p.level, site_url: p.site_url })
      if (latest.current !== p.site_url) return
      setAbout(got)
      setAddress(got.home)
      setCountry(got.country ?? '')
      setFolders(got.folders.map((f) => f.home))
    } catch (e) {
      if (latest.current !== p.site_url) return
      setError(said(e))
    }
    setAsking(false)
  }, [])

  // Opened by Create site beside a property: chosen as soon as it is on the list.
  const first = useRef(start)
  useEffect(() => {
    const p = properties.find((x) => x.site_url === first.current)
    if (!p) return
    first.current = ''
    void pick(p)
  }, [properties, pick])

  const type = (text: string) => {
    if (picked && !about) {
      latest.current = ''
      setAsking(false)
    }
    setPicked('')
    setAbout(null)
    setFolders([])
    setAddress(text)
  }

  const url = typedAddress(address)
  const source = properties.find((p) => p.site_url === picked) ?? null
  const match = !source && url ? propertyFor(url, properties) : null
  const several = folders.length > 0
  const title = name ?? about?.name ?? (url ? nameFor(url) : '')
  const ready = !busy && !asking && (several || Boolean(url && title.trim() && country))

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!ready) return
    setBusy(true)
    setError('')
    const from = source ?? (link ? match : null)
    try {
      onAdded(await api.post<Site[]>('/new-sites', {
        sites: several ? (about?.folders ?? []).filter((f) => folders.includes(f.home)) : [{ name: title, home: address, country }],
        property: from && { level: from.level, site_url: from.site_url },
      }))
    } catch (err) {
      setError(said(err))
      setBusy(false)
    }
  }

  const countryName = (code: string) => markets.find((m) => m.code === code)?.name ?? code
  const problem = listed.error?.message ?? (Object.keys(listed.data?.problems ?? {}).length > 0 ? 'Some Search Console properties can’t be listed just now.' : '')

  const unused = properties.filter((p) => p.sites.length === 0)
  if (many) return <AddSeveral properties={unused} markets={markets} onClose={onClose} onAdded={onAdded} />
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Add a site</DialogTitle>
          <DialogDescription className="text-[13.5px]">Its pages and figures come in by themselves, at no cost.</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={(e) => void submit(e)}>
          {looking && <p className="text-muted-foreground">Asking Google for its properties…</p>}
          {problem && <Notice tone="over">{problem}</Notice>}
          {properties.length > 0 && (
            <fieldset>
              <legend className="mb-1.5 font-medium">From Search Console</legend>
              <div className="box max-h-[212px] divide-y overflow-y-auto">
                {properties.map((p) => (
                  <label key={p.site_url} className="flex cursor-pointer items-center gap-2.5 px-3 py-2.5 hover:bg-muted">
                    <input type="radio" name="property" className="size-4 flex-none accent-(--brand)" checked={picked === p.site_url} disabled={busy} onChange={() => void pick(p)} />
                    <span className="min-w-0 flex-1 wrap-anywhere">{named(p.site_url)}</span>
                    {p.sites.length > 0 && <span className="flex-none text-[12.5px] text-muted-foreground">Already a site</span>}
                  </label>
                ))}
              </div>
              {unused.length > 1 && <button type="button" className="mt-2 font-medium underline underline-offset-2 max-sm:min-h-10" disabled={busy} onClick={() => setMany(true)}>Add several at once</button>}
            </fieldset>
          )}
          {asking && <p className="text-muted-foreground" aria-live="polite">Reading what Google knows about it…</p>}
          {!asking && !several && (
            <label className="grid gap-1.5">
              <span className="font-medium">{source ? 'Address' : properties.length > 0 ? 'Or any website' : 'Website'}</span>
              <Input inputMode="url" autoCapitalize="none" spellCheck={false} maxLength={2000} placeholder="example.com" className="h-9" value={address} disabled={busy} onChange={(e) => (source && about ? setAddress(e.target.value) : type(e.target.value))} />
            </label>
          )}
          {match && (
            <label className="flex items-start gap-2.5">
              <input type="checkbox" className="mt-0.5 size-4 flex-none accent-(--brand)" checked={link} disabled={busy} onChange={(e) => setLink(e.target.checked)} />
              <span className="min-w-0 wrap-anywhere">Use its Search Console figures, from {named(match.site_url)}</span>
            </label>
          )}
          {about && about.folders.length > 0 && (
            <fieldset>
              <legend className="mb-1.5 font-medium">Make a site for each country</legend>
              <div className="box divide-y">
                {about.folders.map((f) => (
                  <label key={f.home} className="flex cursor-pointer items-center gap-2.5 px-3 py-2.5">
                    <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={folders.includes(f.home)} disabled={busy} onChange={(e) => setFolders(e.target.checked ? [...folders, f.home] : folders.filter((x) => x !== f.home))} />
                    <span className="min-w-0 flex-1 wrap-anywhere">{f.name} <span className="text-muted-foreground">{new URL(f.home).pathname}</span></span>
                    <span className="flex-none text-muted-foreground">{countryName(f.country)}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          {url && !asking && !several && (
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="grid content-start gap-1.5">
                <span className="font-medium">Name</span>
                <Input required maxLength={120} className="h-9" value={title} disabled={busy} onChange={(e) => setName(e.target.value)} />
              </label>
              <label className="grid content-start gap-1.5">
                <span className="font-medium">Main country</span>
                <select required className={select} value={country} disabled={busy} onChange={(e) => setCountry(e.target.value)}>
                  <option value="" disabled>Choose</option>
                  {markets.map((m) => <option key={m.code} value={m.code}>{m.name}</option>)}
                </select>
              </label>
            </div>
          )}
          {google.data?.configured && !connected && (
            <p className="text-muted-foreground">
              Have it in Search Console? <Link to="/settings/integrations" className="font-medium text-foreground underline underline-offset-2">Connect Google</Link>
            </p>
          )}
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            <button type="button" className="btn justify-center" disabled={busy} onClick={onClose}>Cancel</button>
            <button type="submit" className={primary} disabled={!ready}>{busy ? 'Adding…' : folders.length > 1 ? `Add ${folders.length} sites` : 'Add site'}</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
