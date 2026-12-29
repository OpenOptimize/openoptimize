// The WordPress sites drafts can be sent to (issue #262, decision 0068). Owners and admins only.
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { ExternalLink, Pencil, Plug, RefreshCw, Trash2 } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { SiteIcon, SiteIcons } from '@/components/SiteIcon'
import { api, ApiError } from '@/lib/api'
import { shortDate } from '@/lib/format'
import type { FoundWordPress, PublishConnection, PublishConnections, SeoPlugin, Site, Sites } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-white hover:opacity-90 disabled:opacity-40'
const select = 'h-9 w-full rounded-lg border bg-transparent px-2'
const hint = 'text-[12.5px] text-muted-foreground'

const problemOf = (err: unknown) => (err instanceof ApiError ? err.message : 'Something went wrong. Try again.')

const SEO_PLUGINS: Record<SeoPlugin, string> = {
  none: 'None',
  yoast: 'Yoast SEO',
  rank_math: 'Rank Math',
  aioseo: 'All in One SEO',
  seopress: 'SEOPress',
  seo_framework: 'The SEO Framework',
}

const STOPPED = {
  access: 'Nothing can be sent here until an owner or admin reconnects it: the person who connected it no longer has access to this workspace. Revoke the old password in WordPress as well.',
  refused: 'WordPress stopped accepting its password, so nothing can be sent here until it is reconnected. The password may have been revoked, or the user removed.',
  unreadable: "Nothing can be sent here until it is reconnected: this install can't read the saved password. Its link key has changed since the site was connected.",
}

const bare = (address: string) => address.replace(/^https?:\/\//, '').replace(/\/$/, '')
/** WordPress's own names are lower case, and a site can make up more of them. */
const roleName = (role: string) => (role ? role[0].toUpperCase() + role.slice(1).replace(/[_-]/g, ' ') : 'No role')

function PasswordForm({ found, busy, onSubmit }: { found: FoundWordPress; busy: boolean; onSubmit: (login: string, password: string) => void }) {
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  return (
    <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); onSubmit(login, password) }}>
      <ol className="ml-4 list-decimal space-y-1 text-muted-foreground">
        <li>
          Open <a href={found.profile_url} target="_blank" rel="noreferrer" className="text-foreground underline underline-offset-2">your WordPress profile</a> and find Application Passwords.
        </li>
        <li>Name it OpenOptimize, add it, and copy the password it shows.</li>
        <li>Paste it here. It isn't the password you log in with.</li>
      </ol>
      <label className="grid gap-1.5">
        <span className="font-medium">WordPress user name</span>
        <Input required maxLength={200} autoComplete="off" autoCapitalize="none" spellCheck={false} value={login} onChange={(e) => setLogin(e.target.value)} className="h-9" />
      </label>
      <label className="grid gap-1.5">
        <span className="font-medium">Application password</span>
        <Input required type="password" maxLength={200} autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} className="h-9" />
      </label>
      <button disabled={busy} className={`ml-auto ${primary}`}>{busy ? 'Checking…' : 'Connect'}</button>
    </form>
  )
}

/** Why there is no Approve in WordPress button, and how to get one. */
function NoApproval() {
  const { protocol, hostname, port } = window.location
  if (protocol === 'https:') {
    // Already https, so the server has another address for this install.
    return <p className="text-muted-foreground">Approve in WordPress can't be used with the way this install's address is set up, so paste a password here.</p>
  }
  return (
    <p className="text-muted-foreground">
      {hostname === 'localhost'
        ? <>To approve it in WordPress instead, open OpenOptimize at <span className="wrap-anywhere text-foreground">http://127.0.0.1{port && `:${port}`}</span> and sign in to OpenOptimize there. WordPress won't send a password to <span className="wrap-anywhere">localhost</span> over http.</>
        : 'Approve in WordPress needs OpenOptimize to be open over https or at 127.0.0.1, so paste a password here.'}
    </p>
  )
}

/** A list the browser draws can hold no pictures, so this one is ours: each site with its icon. */
function SitePicker({ sites, value, onChange }: { sites: Site[]; value: string; onChange: (id: string) => void }) {
  const id = useId()
  const row = (s: Site | undefined) => s && <span className="flex min-w-0 items-center gap-2"><SiteIcon site={s.home} /><span className="truncate">{s.name}</span></span>
  return (
    <div className="grid gap-1.5">
      <span id={id} className="font-medium">Site</span>
      <SiteIcons from="/site-icons">
        <Select value={value} onValueChange={(v) => v && onChange(v)} items={sites.map((s) => ({ value: s.id, label: s.name }))}>
          <SelectTrigger aria-labelledby={id} className="h-9! w-full min-w-0 text-[13.5px]"><SelectValue className="min-w-0">{(v: string) => row(sites.find((s) => s.id === v))}</SelectValue></SelectTrigger>
          <SelectContent>{sites.map((s) => <SelectItem key={s.id} value={s.id} className="*:first:min-w-0 *:first:shrink">{row(s)}</SelectItem>)}</SelectContent>
        </Select>
      </SiteIcons>
    </div>
  )
}

/** Connect a site, or sign in again to one that is connected. */
function ConnectDialog({ sites, again, onClose, onDone }: { sites: Site[]; again: PublishConnection | null; onClose: () => void; onDone: () => void }) {
  const [address, setAddress] = useState(again?.address ?? '')
  const [site, setSite] = useState((sites.find((s) => s.is_default) ?? sites[0])?.id ?? '')
  const [name, setName] = useState('')
  const [found, setFound] = useState<FoundWordPress | null>(null)
  const [pasting, setPasting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const run = async (work: () => Promise<void>) => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await work()
    } catch (err) {
      setError(problemOf(err))
    }
    setBusy(false)
  }
  const find = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      const got = await api.post<FoundWordPress>('/publishing/start', again ? { address, connection: again.id } : { address, site, name })
      setFound(got)
      setPasting(!got.authorise_url)
    })
  }
  const finish = (login: string, password: string) => run(async () => {
    await api.post('/publishing/finish', { state: found?.state, login, password })
    onDone()
  })

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">{again ? `Reconnect ${again.name}` : 'Connect a WordPress site'}</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            {found
              ? <>Found <span className="font-medium text-foreground wrap-anywhere">{found.site_title || bare(found.address)}</span> at <span className="wrap-anywhere">{bare(found.address)}</span>.</>
              : 'It needs no plugin. Connect as a WordPress Editor: an Administrator can do far more than publishing needs.'}
          </DialogDescription>
        </DialogHeader>
        {error && <Notice tone="over">{error}</Notice>}
        {!found ? (
          <form onSubmit={find} className="grid gap-3">
            <label className="grid gap-1.5">
              <span className="font-medium">WordPress address</span>
              <Input required autoFocus maxLength={1000} inputMode="url" autoCapitalize="none" spellCheck={false} value={address} onChange={(e) => setAddress(e.target.value)} placeholder="example.com" className="h-9" />
            </label>
            {!again && (
              <>
                <SitePicker sites={sites} value={site} onChange={setSite} />
                <label className="grid gap-1.5">
                  <span className="font-medium">Name <span className="font-normal text-muted-foreground">(optional)</span></span>
                  <Input maxLength={120} value={name} onChange={(e) => setName(e.target.value)} placeholder="Live site" className="h-9" />
                </label>
              </>
            )}
            <button disabled={busy} className={`ml-auto ${primary}`}>{busy ? 'Looking for WordPress…' : 'Continue'}</button>
          </form>
        ) : (
          <>
            {again && (
              <p className="text-muted-foreground">
                When you're done, revoke the old OpenOptimize password in <a href={found.profile_url} target="_blank" rel="noreferrer" className="text-foreground underline underline-offset-2">the WordPress profile</a> it was made in. Reconnecting doesn't do that.
              </p>
            )}
            {found.authorise_url && !pasting ? (
              <div className="grid gap-3">
                <p>WordPress will ask you to log in and approve OpenOptimize, then bring you back here.</p>
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <button type="button" className="btn" onClick={() => setPasting(true)}>Paste a password instead</button>
                  <a href={found.authorise_url} className={primary}>Approve in WordPress<ExternalLink className="size-3.5" /></a>
                </div>
              </div>
            ) : (
              <>
                {found.approval_needs_https && <NoApproval />}
                <PasswordForm found={found} busy={busy} onSubmit={(l, p) => void finish(l, p)} />
              </>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

const WHO = { members: 'Owners, admins and members', admins: 'Owners and admins only' }

function Tick({ on, onChange, label, about }: { on: boolean; onChange: (on: boolean) => void; label: string; about?: string }) {
  return (
    <label className="flex items-start gap-2.5">
      <input type="checkbox" className="mt-0.5 size-4 flex-none accent-(--brand)" checked={on} onChange={(e) => onChange(e.target.checked)} />
      <span className="grid gap-0.5"><span className="font-medium">{label}</span>{about && <span className={hint}>{about}</span>}</span>
    </label>
  )
}

function EditDialog({ row, onClose, onDone }: { row: PublishConnection; onClose: () => void; onDone: () => void }) {
  const ids = useId()
  const [name, setName] = useState(row.name)
  const [plugin, setPlugin] = useState(row.seo_plugin_override)
  const [who, setWho] = useState(row.who_publishes_live)
  const [tokens, setTokens] = useState(row.tokens_publish_live)
  const [excerpt, setExcerpt] = useState(row.description_as_excerpt)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const save = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.patch(`/publishing/connections/${row.id}`, { name, seo_plugin_override: plugin, who_publishes_live: who, tokens_publish_live: tokens, description_as_excerpt: excerpt })
      onDone()
    } catch (err) {
      setError(problemOf(err))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Edit {row.name}</DialogTitle>
          <DialogDescription className="text-[13.5px]">The SEO plugin is where the SEO title and meta description go.</DialogDescription>
        </DialogHeader>
        {error && <Notice tone="over">{error}</Notice>}
        <form onSubmit={(e) => void save(e)} className="grid gap-3">
          <label className="grid gap-1.5">
            <span className="font-medium">Name</span>
            <Input required autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} className="h-9" />
          </label>
          <label className="grid gap-1.5">
            <span className="font-medium">SEO plugin</span>
            <select value={plugin} onChange={(e) => setPlugin(e.target.value as SeoPlugin | '')} className={select}>
              <option value="">Found: {SEO_PLUGINS[row.seo_plugin_found]}</option>
              {(Object.keys(SEO_PLUGINS) as SeoPlugin[]).map((p) => <option key={p} value={p}>{SEO_PLUGINS[p]}</option>)}
            </select>
          </label>
          <label className="grid gap-1.5">
            <span className="font-medium">Who can publish live</span>
            <select value={who} onChange={(e) => setWho(e.target.value as PublishConnection['who_publishes_live'])} aria-describedby={`${ids}-who`} className={select}>
              {(Object.keys(WHO) as (keyof typeof WHO)[]).map((w) => <option key={w} value={w}>{WHO[w]}</option>)}
            </select>
            <span id={`${ids}-who`} className={hint}>Live means published, scheduled or private, and changing a post that is. Everyone else who writes can still send drafts.</span>
          </label>
          <Tick on={tokens} onChange={setTokens} label="API tokens can publish live" about="When off, a token can only send drafts and posts for review." />
          <Tick on={excerpt} onChange={setExcerpt} label="Copy the meta description into an empty excerpt" />
          <button disabled={busy} className={`ml-auto ${primary}`}>{busy ? 'Saving…' : 'Save'}</button>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function DisconnectDialog({ row, onClose, onDone }: { row: PublishConnection; onClose: () => void; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const remove = async () => {
    setBusy(true)
    setError('')
    try {
      await api.delete(`/publishing/connections/${row.id}`)
      onDone()
    } catch (err) {
      setError(problemOf(err))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Disconnect {row.name}?</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            OpenOptimize deletes its copy of the password. Nothing changes in WordPress, so revoke the password there too, under Application Passwords in {row.login}'s profile.
          </DialogDescription>
        </DialogHeader>
        {error && <Notice tone="over">{error}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={danger} disabled={busy} onClick={() => void remove()}>
            <Trash2 className="size-3.5" />{busy ? 'Disconnecting…' : 'Disconnect'}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <><dt className="text-muted-foreground">{label}</dt><dd className="min-w-0 wrap-anywhere">{children}</dd></>
}

function Connection({ row, onReconnect, onEdit, onRemove }: { row: PublishConnection; onReconnect: () => void; onEdit: () => void; onRemove: () => void }) {
  return (
    <li className="grid gap-3 px-4 py-4 max-sm:px-3.5">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <div className="min-w-0 flex-[1_1_14rem]">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 className="min-w-0 font-medium wrap-anywhere">{row.name}</h3>
            <span className="tag h-[20px]! px-2! text-[11px]!" data-status={row.stopped ? 'over' : 'ok'}>{row.stopped ? 'Needs reconnecting' : 'Connected'}</span>
          </div>
          <a href={row.address} target="_blank" rel="noreferrer" className={`${hint} wrap-anywhere hover:text-foreground`}>{bare(row.address)}</a>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <button type="button" className="btn flex items-center gap-1.5" onClick={onReconnect} aria-label={`Reconnect ${row.name}`}><RefreshCw className="size-3.5" />Reconnect</button>
          <button type="button" className="btn flex items-center gap-1.5" onClick={onEdit} aria-label={`Edit ${row.name}`}><Pencil className="size-3.5" />Edit</button>
          <button type="button" className="btn grid place-items-center" onClick={onRemove} aria-label={`Disconnect ${row.name}`}><Trash2 className="size-3.5" /></button>
        </div>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <Fact label="Site">{row.site?.name ?? 'None'}</Fact>
        <Fact label="WordPress user">{row.login} ({roleName(row.role)})</Fact>
        <Fact label="SEO plugin">{SEO_PLUGINS[row.seo_plugin_override || row.seo_plugin_found]}{row.seo_plugin_override && ' (set by hand)'}</Fact>
        <Fact label="Can publish live">{WHO[row.who_publishes_live]}{row.tokens_publish_live && ', and API tokens'}</Fact>
        <Fact label="Connected">{shortDate(row.connected_at)}{row.connected_by && ` by ${row.connected_by}`}</Fact>
      </dl>
      {row.stopped && <Notice tone="over">{STOPPED[row.stopped]}</Notice>}
      {row.is_admin && (
        <Notice>{row.login} is a WordPress Administrator, which can do far more than publishing needs. Reconnect as an Editor to be safer.</Notice>
      )}
    </li>
  )
}

export function WordPressConnections() {
  const heading = useId()
  const [query, setQuery] = useSearchParams()
  // How coming back from WordPress went, kept while the address is cleaned up.
  const back = useRef({ problem: query.get('problem') ?? '', connected: query.has('connected') })
  const [said, setSaid] = useState(back.current.connected ? 'Connected.' : '')
  const [problem, setProblem] = useState('')
  const { data, error, loading, reload } = useLoad(async () => {
    const asked = back.current.problem
    const got = await api.get<PublishConnections>(`/publishing${asked ? `?problem=${encodeURIComponent(asked)}` : ''}`)
    if (asked && got.problem) setProblem(got.problem)
    back.current.problem = ''
    return got
  }, [])
  const sites = useLoad(() => api.get<Sites>('/sites'), [])
  const [open, setOpen] = useState<{ what: 'connect' | 'edit' | 'remove'; row: PublishConnection | null } | null>(null)

  // So a reload or a copied address doesn't say it again.
  useEffect(() => {
    if (query.has('problem') || query.has('connected')) setQuery((q) => { q.delete('problem'); q.delete('connected'); return q }, { replace: true })
  }, [query, setQuery])

  const show = (what: 'connect' | 'edit' | 'remove', row: PublishConnection | null = null) => {
    setSaid('')
    setProblem('')
    setOpen({ what, row })
  }
  const close = () => setOpen(null)
  const done = (text: string) => () => {
    close()
    setSaid(text)
    void reload()
  }

  const list = sites.data?.sites ?? []
  const failed = problem || error?.message || sites.error?.message
  return (
    <section aria-labelledby={heading} className="mt-9">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-[320px]">
          <h2 id={heading} className="text-[15px] font-semibold">WordPress</h2>
          <p className="mt-1 text-muted-foreground">Connect the WordPress sites this workspace publishes to.</p>
        </div>
        {list.length > 0 && <button type="button" className={primary} onClick={() => show('connect')}><Plug className="size-4" />Connect a site</button>}
      </div>
      <div className="mt-4 grid gap-4">
        {failed && <Notice tone="over">{failed}</Notice>}
        {said && <Notice>{said}</Notice>}
        {!data && loading && <p className="py-10 text-muted-foreground">Loading…</p>}
        {data && data.connections.length > 0 && (
          <ul className="box divide-y" aria-label="Connections">
            {data.connections.map((row) => (
              <Connection key={row.id} row={row} onReconnect={() => show('connect', row)} onEdit={() => show('edit', row)} onRemove={() => show('remove', row)} />
            ))}
          </ul>
        )}
        {data && data.connections.length === 0 && sites.data && (
          <div className="box px-4 py-5 text-muted-foreground">
            {list.length > 0
              ? 'No WordPress site is connected yet.'
              : <>Add the website under <Link to="/settings/sites" className="text-foreground underline underline-offset-2">Sites</Link> first, then connect its WordPress here.</>}
          </div>
        )}
      </div>
      {open?.what === 'connect' && <ConnectDialog sites={list} again={open.row} onClose={close} onDone={done(open.row ? 'Reconnected. Revoke the old password in WordPress if you haven\'t yet.' : 'Connected.')} />}
      {open?.what === 'edit' && open.row && <EditDialog row={open.row} onClose={close} onDone={done('Saved.')} />}
      {open?.what === 'remove' && open.row && <DisconnectDialog row={open.row} onClose={close} onDone={done('Disconnected. Revoke its password in WordPress as well.')} />}
    </section>
  )
}
