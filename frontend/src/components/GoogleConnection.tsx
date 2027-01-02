// The Google accounts an organization or one workspace reads Search Console and Google Analytics
// with (decisions 0070, 0140 and 0141). Owners and admins connect and disconnect them. The server holds the tokens and never
// sends them here: this screen knows whose they are, and whether Google still accepts them.
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { Link2, Plus, Unlink } from 'lucide-react'
import { ApisOff, CheckAgain, unlisted } from '@/components/ApisOff'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { GUIDE } from '@/components/Shell'
import { api, ApiError } from '@/lib/api'
import type { GoogleAccount, GoogleAfter, GoogleLevel, GoogleProduct, GoogleStatus, WorkspaceAnalytics, WorkspaceProperties } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-white hover:opacity-90 disabled:opacity-40'
const link = 'underline underline-offset-2'
export const GOOGLE_GUIDE = `${GUIDE}search-console/`
export const ANALYTICS_GUIDE = `${GUIDE}google-analytics/`

/** One of a product's properties, however it names them. */
type Listed = { key: string; name: string; note: string; readable: boolean; sites: { id: string; name: string }[]; create: string | null }
type Listing = { properties: Listed[]; problems: WorkspaceProperties['problems'] }

/** What is said and asked differently for each of Google's products. Each has accounts of its own. */
const PRODUCTS: Record<GoogleProduct, { title: string; short: string; what: string; reads: string; guide: string; off: string; list: () => Promise<Listing> }> = {
  search_console: {
    title: 'Google Search Console', short: 'Search Console', guide: GOOGLE_GUIDE,
    what: 'Clicks, impressions, CTR and position for your sites in Google Search.',
    reads: 'Google asks you to choose an account and let OpenOptimize read its Search Console data and see its email address. It can’t change anything.',
    off: 'The Search Console API is off for this server’s keys, so properties can’t be listed.',
    list: async () => {
      const { properties, problems } = await api.get<WorkspaceProperties>('/search-console/properties')
      return { problems, properties: properties.map((p) => ({ ...p, key: p.site_url, name: p.site_url.replace(/^sc-domain:/, ''), note: '', create: `/settings/sites?add=${encodeURIComponent(p.site_url)}` })) }
    },
  },
  analytics: {
    title: 'Google Analytics', short: 'Analytics', guide: ANALYTICS_GUIDE,
    what: 'What people do once they reach your sites: visits, engagement, key events and revenue.',
    reads: 'Google asks you to choose an account and let OpenOptimize read its Google Analytics data and see its email address. It can’t change anything.',
    off: 'Google Analytics needs two APIs turned on in this server’s Google project, and one is off. The guide says which.',
    list: async () => {
      const { properties, problems } = await api.get<WorkspaceAnalytics>('/analytics/properties')
      return { problems, properties: properties.map((p) => ({ ...p, key: p.number, note: [p.in_account, p.number].filter(Boolean).join(' · '), create: null })) }
    },
  },
}

const LEVELS: GoogleLevel[] = ['organisation', 'workspace']

const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
const day = (iso: string) => new Date(iso).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })

type Said = { tone: 'low' | 'over'; text: string; remove?: boolean }

/** What each way of coming back from Google means. The server only ever sends one of these. */
const OUTCOMES: Record<string, Said> = {
  connected: { tone: 'low', text: 'The Google account is connected.' },
  another: { tone: 'low', text: 'The account you chose is connected. The one you were reconnecting hasn’t changed, as it may be a different account.' },
  denied: { tone: 'over', text: 'Not connected: access was refused on Google’s screen.' },
  scope: { tone: 'over', text: 'Not connected: Google’s screen has a box for this data, and it was left unchecked. Try again and check it.' },
  expired: { tone: 'over', text: 'That connection attempt had expired or was already used. If the account isn’t listed below, try again.' },
  moved: { tone: 'over', text: 'Not connected: you moved to another workspace or signed out part way. Try again from here.' },
  'not-allowed': { tone: 'over', text: 'Not connected: only an owner or admin can connect Google.' },
  replaced: { tone: 'over', text: 'Not changed: someone else connected or disconnected Google while you were there. The current connections are below.' },
  busy: { tone: 'over', text: 'Not connected: another account was being disconnected. Try again in a minute.' },
  keys: { tone: 'over', text: 'Not connected: Google refused this server’s keys. Check them against the guide.' },
  failed: { tone: 'over', text: 'Not connected: Google didn’t finish the connection. Try again in a minute.' },
}

const levelName = (level: GoogleLevel, status: GoogleStatus) =>
  level === 'organisation' ? `Every workspace in ${status.organisation_name}` : 'This workspace only'

/** What to call an account: its address, unless it was connected before that was asked for. */
const accountName = (a: GoogleAccount) => a.email || 'Google account'
const listed = (names: string[]) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`)

/** Adds an account, or renews `again`. */
function ConnectDialog({ product, status, again, onClose }: { product: GoogleProduct; status: GoogleStatus; again: GoogleAccount | null; onClose: () => void }) {
  const [level, setLevel] = useState<GoogleLevel>('organisation')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const name = useId()
  // The browser's Back from Google can bring this page back just as it was left.
  useEffect(() => {
    const back = (e: PageTransitionEvent) => { if (e.persisted) setBusy(false) }
    window.addEventListener('pageshow', back)
    return () => window.removeEventListener('pageshow', back)
  }, [])
  const go = async () => {
    setBusy(true)
    setError('')
    try {
      const { url } = await api.post<{ url: string }>('/google/connect', {
        product, level: again?.level ?? level, ...(again && { account: again.id, revision: again.revision }),
      })
      window.location.assign(url)
    } catch (e) {
      setError(failed(e))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold wrap-anywhere">{again ? `Reconnect ${accountName(again)}` : `Connect ${PRODUCTS[product].title}`}</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            {again
              ? 'Choose the same account on Google’s screen.'
              : PRODUCTS[product].reads}
          </DialogDescription>
        </DialogHeader>
        {!again && (
          <fieldset>
            <legend className="mb-1.5 font-medium">Who can use it</legend>
            <div className="box divide-y">
              {LEVELS.map((l) => (
                <label key={l} className="flex items-start gap-2.5 px-3 py-2.5">
                  <input type="radio" name={name} className="mt-0.5 size-4 flex-none accent-(--brand)" checked={level === l} onChange={() => setLevel(l)} />
                  <span className="min-w-0 wrap-anywhere">{levelName(l, status)}</span>
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <p className="text-[12.5px] text-muted-foreground">
          Google may say it hasn’t verified the app. <a className={link} href={PRODUCTS[product].guide} target="_blank" rel="noreferrer">What that means</a>
        </p>
        {error && <Notice tone="over">{error}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={primary} disabled={busy} onClick={() => void go()}>{busy ? 'Opening Google…' : 'Continue to Google'}</button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** Who reads each property once the account is gone, in as few sentences as it takes. */
function afterwards(properties: GoogleAfter['properties']): string[] {
  const groups = new Map<string, { by: string | null; sure: boolean; names: string[] }>()
  for (const p of properties) {
    const key = JSON.stringify([p.taken_by, p.sure])
    const group = groups.get(key) ?? { by: p.taken_by, sure: p.sure, names: [] }
    group.names.push(p.name)
    groups.set(key, group)
  }
  return [...groups.values()].map(({ by, sure, names }) => {
    if (by === null) return `No other account can see ${listed(names)}, so new data stops. History is kept.`
    const who = by || 'Another connected account'
    return sure ? `${who} will take over ${listed(names)}.` : `${who} may take over ${listed(names)}, but Google couldn’t be asked just now. History is kept either way.`
  })
}

type Ended = GoogleStatus & { ended: 'ended' | 'shared' | 'untold' }

function DisconnectDialog({ account, status, onClose, onDone }: { account: GoogleAccount; status: GoogleStatus; onClose: () => void; onDone: (s: Ended) => void }) {
  const after = useLoad(() => api.get<GoogleAfter>(`/google/accounts/${account.id}/after`), [account.id])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const verb = account.problem === 'reconnect' ? 'Remove' : 'Disconnect'
  const go = async () => {
    setBusy(true)
    setError('')
    try {
      onDone(await api.post<Ended>('/google/disconnect', { account: account.id, revision: account.revision }))
    } catch (e) {
      setError(failed(e))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold wrap-anywhere">{verb} {accountName(account)}?</DialogTitle>
          <DialogDescription className="sr-only">What happens to the properties it reads</DialogDescription>
        </DialogHeader>
        <div className="grid gap-2 text-muted-foreground wrap-anywhere" aria-live="polite">
          {!after.data && !after.error && <p>Checking which accounts can take over…</p>}
          {after.error && <p>Couldn’t check whether another account can take over. History is kept.</p>}
          {after.data && after.data.properties.length === 0 && <p>No site in this workspace needs this account. History is kept.</p>}
          {after.data && afterwards(after.data.properties).map((text) => <p key={text}>{text}</p>)}
          {account.level === 'organisation' && <p>Other workspaces in {status.organisation_name} lose this account too.</p>}
          {after.data?.stays && <p>Something else here may use this Google account, so its access at Google stays.</p>}
        </div>
        {error && <Notice tone="over">{error}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={danger} disabled={busy} onClick={() => void go()}>
            <Unlink className="size-3.5" /> {busy ? 'One moment…' : verb}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function Row({ account, guide, label, status, covered, onReconnect, onDisconnect }: {
  account: GoogleAccount
  /** Where the guide explains this product. */
  guide: string
  /** Its name, with who can use it when that is needed to tell two apart. */
  label: string
  status: GoogleStatus
  /** Whether another account can read every property this workspace uses. */
  covered: boolean
  onReconnect: () => void
  onDisconnect: () => void
}) {
  const lost = account.problem === 'reconnect'
  return (
    <div className="flex flex-wrap items-start gap-3 px-4 py-3.5 max-sm:px-3.5">
      <div className="min-w-0 flex-[1_1_16rem]">
        <div className="font-medium wrap-anywhere">{accountName(account)}</div>
        <p className="text-[12.5px] text-muted-foreground wrap-anywhere">
          {levelName(account.level, status)} · Connected{account.connected_by ? ` by ${account.connected_by}` : ''} on {day(account.connected)}
        </p>
        {lost && (
          <p className="text-[12.5px] text-(--over-fg)">
            Google no longer accepts this account. {covered ? 'Your other accounts can read every property this workspace uses.' : 'Reconnect it to get new data.'}{' '}
            <a className={link} href={guide} target="_blank" rel="noreferrer">Why this happens</a>
          </p>
        )}
        {!lost && !account.email && status.configured && <p className="text-[12.5px] text-muted-foreground">Reconnect to show its email address.</p>}
        {account.problem === 'keys' && (
          <p className="text-[12.5px] text-(--over-fg)">
            Google refused this server’s keys. <a className={link} href={guide} target="_blank" rel="noreferrer">Check them against the guide</a>
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {(lost || !account.email) && status.configured && (
          <button type="button" className={lost ? primary : 'btn flex items-center gap-1.5'} onClick={onReconnect} aria-label={`Reconnect ${label}`}>
            <Link2 className="size-3.5" /> Reconnect
          </button>
        )}
        <button type="button" className="btn flex items-center gap-1.5" onClick={onDisconnect} aria-label={`${lost ? 'Remove' : 'Disconnect'} ${label}`}>
          <Unlink className="size-3.5" /> {lost ? 'Remove' : 'Disconnect'}
        </button>
      </div>
    </div>
  )
}

const PROBLEMS: Record<string, string> = {
  keys: 'Google refused this server’s keys, so properties can’t be listed.',
  unreachable: 'Google didn’t answer, so some properties can’t be listed just now.',
}

/** Each property the connected accounts can read, and the sites that take their figures from it. */
function Properties({ product, accounts, data, error, loading, reload }: { product: GoogleProduct; accounts: GoogleAccount[] } & Pick<ReturnType<typeof useLoad<Listing | null>>, 'data' | 'error' | 'loading' | 'reload'>) {
  const home = useRef<HTMLDivElement>(null)
  // Never a list from before the accounts changed.
  if (!data) {
    if (loading) return <p className="mt-4 text-muted-foreground">Asking Google for its properties…</p>
    return error && <div className="mt-4"><Notice tone="over">{error.message}</Notice></div>
  }
  // What an account's own row already says isn't said again.
  const problems = [...new Set(data.problems.map((p) => p.problem))].filter((p) => p !== 'reconnect' && !accounts.some((a) => a.problem === p))
  const creates = data.properties.some((p) => p.create)
  return (
    <div ref={home} tabIndex={-1} className="mt-4 grid gap-3 outline-none">
      {error && <Notice tone="over">{error.message}</Notice>}
      {problems.map((p) => (
        <Notice key={p} tone="over">
          {p === 'api-off' ? <ApisOff apis={data.problems.find((one) => one.apis?.length)?.apis} fallback={PRODUCTS[product].off} again={reload} home={home} /> : PROBLEMS[p] ?? PROBLEMS.unreachable}
          {p === 'unreachable' && <> <CheckAgain label="Try again" again={reload} home={home} /></>}
        </Notice>
      ))}
      {data.properties.length === 0 && unlisted(data.problems).length === 0 && (
        <div className="box px-4 py-5 text-muted-foreground max-sm:px-3.5">{accounts.length > 1 ? 'The connected accounts have' : 'The connected account has'} no {PRODUCTS[product].short} properties.</div>
      )}
      {data.properties.length > 0 && (
        <table className="box block text-left sm:table sm:w-full sm:table-fixed">
          <thead className="text-[12.5px] text-muted-foreground max-sm:sr-only">
            <tr className="border-b">
              <th scope="col" className="px-4 py-2 font-medium">Property</th>
              <th scope="col" className="w-[34%] px-2 py-2 font-medium">Site</th>
              {creates && <th scope="col" className="w-[132px]"><span className="sr-only">Create a site</span></th>}
            </tr>
          </thead>
          <tbody className="divide-y max-sm:block">
            {data.properties.map((p) => {
              const { name } = p
              return (
                <tr key={p.key} className="max-sm:flex max-sm:flex-wrap max-sm:items-center max-sm:gap-x-3 max-sm:px-3.5 max-sm:py-2.5">
                  <th scope="row" className="px-4 py-2.5 font-medium wrap-anywhere max-sm:w-full max-sm:p-0">
                    {name}
                    {p.note && <span className="block text-[12.5px] font-normal text-muted-foreground">{p.note}</span>}
                    {/* Unless it only couldn't be asked just now. */}
                    {!p.readable && p.sites.length > 0 && unlisted(data.problems).every((x) => x.problem === 'reconnect') && <span className="block text-[12.5px] font-normal text-(--over-fg)">Not updating</span>}
                  </th>
                  <td className="px-2 py-2.5 wrap-anywhere max-sm:min-w-0 max-sm:flex-1 max-sm:p-0">
                    {p.sites.length > 0 ? p.sites.map((s) => s.name).join(', ') : <span className="text-muted-foreground">No site</span>}
                  </td>
                  {creates && <td className="py-1.5 pr-3 max-sm:p-0">
                    {p.create && p.sites.length === 0 && (
                      <Link to={p.create} className="btn ml-auto w-max" aria-label={`Create site from ${name}`}><Plus className="size-3.5" />Create site</Link>
                    )}
                  </td>}
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </div>
  )
}

/** Every Google product's accounts. Google is asked about them all together. */
export function GoogleConnection() {
  const { data, error, loading, set } = useLoad(() => api.get<GoogleStatus>('/google'), [])
  const [params, setParams] = useSearchParams()
  const [said, setSaid] = useState<Said | null>(null)
  const [about, setAbout] = useState<GoogleProduct>('search_console')
  // Counts disconnects: an answer to a check sent before one says what is no longer so.
  const disconnects = useRef(0)

  // How the trip to Google went, said once: a reload or a shared address doesn't say it again.
  const outcome = params.get('google')
  const product = params.get('product')
  useEffect(() => {
    if (outcome === null) return
    setSaid(OUTCOMES[outcome] ?? null)
    setAbout(product === 'analytics' ? 'analytics' : 'search_console')
    setParams((p) => { p.delete('google'); p.delete('product'); return p }, { replace: true })
  }, [outcome, product, setParams])

  // Ask Google whether each account still works, once it is known there is one to ask about.
  const check = useCallback(async () => {
    const before = disconnects.current
    try {
      const now = await api.post<GoogleStatus>('/google/check', {})
      if (disconnects.current === before) set(now)
    } catch {
      // What was last known stays on the screen.
    }
  }, [set])
  const connected = Boolean(data?.configured && data.accounts.length > 0)
  useEffect(() => {
    if (connected) void check()
  }, [connected, check])

  return (Object.keys(PRODUCTS) as GoogleProduct[]).map((one) => (
    <Product
      key={one}
      product={one}
      data={data}
      error={error}
      loading={loading}
      said={about === one ? said : null}
      onEnded={(now, words) => {
        disconnects.current += 1
        set(now)
        setAbout(one)
        setSaid(words)
      }}
    />
  ))
}

function Product({ product, data, error, loading, said, onEnded }: {
  product: GoogleProduct
  said: Said | null
  onEnded: (now: GoogleStatus, said: Said) => void
} & Pick<ReturnType<typeof useLoad<GoogleStatus>>, 'data' | 'error' | 'loading'>) {
  const { title, short, what, guide, list } = PRODUCTS[product]
  const [connecting, setConnecting] = useState<{ again: GoogleAccount | null } | null>(null)
  const [disconnecting, setDisconnecting] = useState<GoogleAccount | null>(null)
  const heading = useId()
  const accounts = (data?.accounts ?? []).filter((a) => a.product === product)
  const connected = Boolean(data?.configured && accounts.length > 0)

  // Asked again when what is connected changes.
  const which = connected ? accounts.map((a) => a.revision).join() : ''
  const properties = useLoad(() => (which ? list() : Promise.resolve(null)), [which])
  const listing = { ...properties, data: properties.fresh ? properties.data : null }
  const used = listing.data?.properties.filter((p) => p.sites.length > 0) ?? []
  const covered = accounts.some((a) => a.problem !== 'reconnect') && used.length > 0 && used.every((p) => p.readable)
  const twice = (a: GoogleAccount) => accounts.filter((b) => accountName(b) === accountName(a)).length > 1

  return (
    <section aria-labelledby={heading} className={product === 'search_console' ? undefined : 'mt-9'}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-[320px]">
          <h2 id={heading} className="text-[15px] font-semibold">{title}</h2>
          <p className="mt-1 text-muted-foreground">
            {what}
          </p>
        </div>
        {data?.configured && (
          <button type="button" className={accounts.length > 0 ? 'btn flex items-center gap-1.5' : primary} onClick={() => setConnecting({ again: null })}>
            {accounts.length > 0 ? <><Plus className="size-3.5" /> Add account</> : <><Link2 className="size-3.5" /> Connect {short}</>}
          </button>
        )}
      </div>
      {error && !data && <div className="mt-3"><Notice tone="over">{error.message}</Notice></div>}
      {said && (
        <div className="mt-3">
          <Notice tone={said.tone}>
            {said.text}
            {said.remove && <> <a className={link} href="https://myaccount.google.com/connections" target="_blank" rel="noreferrer">Open your Google account</a></>}
          </Notice>
        </div>
      )}
      {!data && loading && <p className="py-6 text-muted-foreground">Loading…</p>}
      {data && !data.configured && (
        <div className="box mt-4 px-4 py-4 text-muted-foreground max-sm:px-3.5">
          <p>
            This server has no Google credentials yet. Add them to connect an account.{' '}
            <a className={link} href={guide} target="_blank" rel="noreferrer">How to add them</a>
          </p>
          <p className="mt-2">
            The redirect URL to give Google: <code className="font-mono text-[12.5px] text-foreground wrap-anywhere">{`${window.location.origin}/api/google/callback`}</code>
          </p>
        </div>
      )}
      {data?.configured && accounts.length === 0 && (
        <div className="box mt-4 px-4 py-5 text-muted-foreground max-sm:px-3.5">No Google account is connected yet.</div>
      )}
      {data && accounts.length > 0 && (
        <div className="box mt-4 divide-y">
          {accounts.map((a) => (
            <Row key={a.id} account={a} guide={guide} label={twice(a) && data ? `${accountName(a)}, ${levelName(a.level, data)}, connected ${day(a.connected)}` : accountName(a)} status={data} covered={covered} onReconnect={() => setConnecting({ again: a })} onDisconnect={() => setDisconnecting(a)} />
          ))}
        </div>
      )}
      {connected && <Properties product={product} accounts={accounts} {...listing} />}
      {data && connecting && <ConnectDialog product={product} status={data} again={connecting.again} onClose={() => setConnecting(null)} />}
      {data && disconnecting && (
        <DisconnectDialog
          account={disconnecting}
          status={data}
          onClose={() => setDisconnecting(null)}
          onDone={({ ended, ...now }) => {
            const gone = `${accountName(disconnecting)} is ${disconnecting.problem === 'reconnect' ? 'removed' : 'disconnected'}`
            setDisconnecting(null)
            onEnded(now, ended === 'untold'
              ? { tone: 'over', text: `${gone} here, but Google couldn’t be told. Remove OpenOptimize there too.`, remove: true }
              : ended === 'shared'
                ? { tone: 'low', text: `${gone}. OpenOptimize may still have access at Google, because another connection here may use this account. To remove access fully, remove it in your Google account.`, remove: true }
                : { tone: 'low', text: `${gone}.` })
          }}
        />
      )}
    </section>
  )
}
