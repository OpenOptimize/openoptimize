// The Google account an organisation or one workspace reads Search Console with (decision
// 0070). Owners and admins connect and disconnect it. The server holds the token and never
// sends it here: this screen knows who connected, when, and whether Google still accepts it.
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { Link2, Plus, Unlink } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { GUIDE } from '@/components/Shell'
import { api, ApiError } from '@/lib/api'
import type { GoogleConnection as Connection, GoogleLevel, GoogleStatus, WorkspaceProperties } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-white hover:opacity-90 disabled:opacity-40'
const link = 'underline underline-offset-2'
export const GOOGLE_GUIDE = `${GUIDE}search-console/`
const LEVELS: GoogleLevel[] = ['organisation', 'workspace']

const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
const day = (iso: string) => new Date(iso).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })

type Said = { tone: 'low' | 'over'; text: string; remove?: boolean }

/** What each way of coming back from Google means. The server only ever sends one of these. */
const OUTCOMES: Record<string, Said> = {
  connected: { tone: 'low', text: 'Google is connected.' },
  denied: { tone: 'over', text: 'Not connected: access was refused on Google’s screen.' },
  scope: { tone: 'over', text: 'Not connected: Google’s screen has a box for Search Console, and it was left unticked. Try again and tick it.' },
  expired: { tone: 'over', text: 'That connection attempt had expired or was already used. If Google isn’t shown as connected below, try again.' },
  moved: { tone: 'over', text: 'Not connected: you moved to another workspace or signed out part way. Try again from here.' },
  'not-allowed': { tone: 'over', text: 'Not connected: only an owner or admin can connect Google.' },
  replaced: { tone: 'over', text: 'Not changed: someone else connected or disconnected Google while you were there. What stands now is below.' },
  busy: { tone: 'over', text: 'Not connected: another connection was just being ended at Google. Try again in a minute.' },
  keys: { tone: 'over', text: 'Not connected: Google refused this install’s keys. Check them against the guide.' },
  failed: { tone: 'over', text: 'Not connected: Google didn’t finish the connection. Try again in a minute.' },
}

const levelName = (level: GoogleLevel, status: GoogleStatus) =>
  level === 'organisation' ? `Every workspace in ${status.organisation_name}` : 'This workspace only'

function ConnectDialog({ status, free, onClose }: { status: GoogleStatus; free: GoogleLevel[]; onClose: () => void }) {
  const [level, setLevel] = useState<GoogleLevel>(free[0])
  // As it stood when this opened: a check that ends meanwhile may bring in someone else’s connection.
  const [seen] = useState(status)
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
      const { url } = await api.post<{ url: string }>('/google/connect', { level, revision: seen[level]?.revision ?? '' })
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
          <DialogTitle className="text-[16px] font-semibold">Connect Google</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            Google asks you to choose an account and let OpenOptimize see your Search Console data. Pick an account that can already see your sites there. OpenOptimize can read it and can’t change anything.
          </DialogDescription>
        </DialogHeader>
        <fieldset>
          <legend className="mb-1.5 font-medium">Who can use it</legend>
          <div className="box divide-y">
            {free.map((l) => (
              <label key={l} className="flex items-start gap-2.5 px-3 py-2.5">
                <input type="radio" name={name} className="mt-0.5 size-4 flex-none accent-(--brand)" checked={level === l} onChange={() => setLevel(l)} />
                <span className="min-w-0 wrap-anywhere">{levelName(l, status)}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <p className="text-[12.5px] text-muted-foreground">
          Google may say it hasn’t verified the app. <a className={link} href={GOOGLE_GUIDE} target="_blank" rel="noreferrer">What that means</a>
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

function DisconnectDialog({ level, revision, status, onClose, onDone }: { level: GoogleLevel; revision: string; status: GoogleStatus; onClose: () => void; onDone: (s: GoogleStatus & { revoked: boolean }) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const go = async () => {
    setBusy(true)
    setError('')
    try {
      onDone(await api.post<GoogleStatus & { revoked: boolean }>('/google/disconnect', { level, revision }))
    } catch (e) {
      setError(failed(e))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Disconnect Google?</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            {level === 'organisation' ? `Workspaces in ${status.organisation_name} stop` : 'This workspace stops'} getting new Search Console figures through it. Figures already imported are kept. The access is given back to Google and deleted here.
          </DialogDescription>
        </DialogHeader>
        <p className="text-muted-foreground">
          Google ends access for the whole account at once. If the same Google account is connected anywhere else on this install, that connection stops too and has to be reconnected.
        </p>
        {error && <Notice tone="over">{error}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={danger} disabled={busy} onClick={() => void go()}>
            <Unlink className="size-3.5" /> {busy ? 'Disconnecting…' : 'Disconnect'}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function Row({ level, status, connection, onReconnect, onDisconnect }: {
  level: GoogleLevel
  status: GoogleStatus
  connection: Connection
  onReconnect: () => void
  onDisconnect: () => void
}) {
  const label = levelName(level, status)
  return (
    <div className="flex flex-wrap items-start gap-3 px-4 py-3.5 max-sm:px-3.5">
      <div className="min-w-0 flex-[1_1_16rem]">
        <div className="font-medium wrap-anywhere">{label}</div>
        <p className="text-[12.5px] text-muted-foreground wrap-anywhere">
          Connected{connection.connected_by ? ` by ${connection.connected_by}` : ''} on {day(connection.connected)}
        </p>
        {connection.problem === 'reconnect' && (
          <p className="text-[12.5px] text-(--over-fg)">
            Google no longer accepts this connection. Reconnect it to get new figures.{' '}
            <a className={link} href={GOOGLE_GUIDE} target="_blank" rel="noreferrer">Why this happens</a>
          </p>
        )}
        {connection.problem === 'keys' && (
          <p className="text-[12.5px] text-(--over-fg)">
            Google refused this install’s keys. <a className={link} href={GOOGLE_GUIDE} target="_blank" rel="noreferrer">Check them against the guide</a>
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {connection.problem === 'reconnect' && status.configured && (
          <button type="button" className={primary} onClick={onReconnect} aria-label={`Reconnect: ${label}`}>
            <Link2 className="size-3.5" /> Reconnect
          </button>
        )}
        <button type="button" className="btn flex items-center gap-1.5" onClick={onDisconnect} aria-label={`Disconnect: ${label}`}>
          <Unlink className="size-3.5" /> Disconnect
        </button>
      </div>
    </div>
  )
}

const PROBLEMS: Record<string, string> = {
  reconnect: 'Google no longer accepts the connection, so its properties can’t be listed. Reconnect it above.',
  keys: 'Google refused this install’s keys, so its properties can’t be listed.',
  'api-off': 'The Search Console API is off for this install’s keys, so its properties can’t be listed.',
  unreachable: 'Google didn’t answer, so its properties can’t be listed just now.',
}

/** Each property the connected accounts can read, and the sites that take their figures from it. */
function Properties() {
  const { data, error, loading, reload } = useLoad(() => api.get<WorkspaceProperties>('/search-console/properties'), [])
  if (!data) {
    if (loading) return <p className="mt-4 text-muted-foreground">Asking Google for its properties…</p>
    return error && <div className="mt-4"><Notice tone="over">{error.message}</Notice></div>
  }
  const problems = [...new Set(Object.values(data.problems))]
  return (
    <div className="mt-4 grid gap-3">
      {problems.map((p) => (
        <Notice key={p} tone="over">
          {PROBLEMS[p] ?? PROBLEMS.unreachable}
          {p === 'unreachable' && <> <button type="button" className={link} disabled={loading} onClick={() => void reload()}>Try again</button></>}
        </Notice>
      ))}
      {data.properties.length === 0 && problems.length === 0 && (
        <div className="box px-4 py-5 text-muted-foreground max-sm:px-3.5">The connected account has no Search Console properties.</div>
      )}
      {data.properties.length > 0 && (
        <table className="box block text-left sm:table sm:w-full sm:table-fixed">
          <thead className="text-[12.5px] text-muted-foreground max-sm:sr-only">
            <tr className="border-b">
              <th scope="col" className="px-4 py-2 font-medium">Property</th>
              <th scope="col" className="w-[34%] px-2 py-2 font-medium">Site</th>
              <th scope="col" className="w-[132px]"><span className="sr-only">Create a site</span></th>
            </tr>
          </thead>
          <tbody className="divide-y max-sm:block">
            {data.properties.map((p) => {
              const name = p.site_url.replace(/^sc-domain:/, '')
              return (
                <tr key={p.site_url} className="max-sm:flex max-sm:flex-wrap max-sm:items-center max-sm:gap-x-3 max-sm:px-3.5 max-sm:py-2.5">
                  <th scope="row" className="px-4 py-2.5 font-medium wrap-anywhere max-sm:w-full max-sm:p-0">{name}</th>
                  <td className="px-2 py-2.5 wrap-anywhere max-sm:min-w-0 max-sm:flex-1 max-sm:p-0">
                    {p.sites.length > 0 ? p.sites.map((s) => s.name).join(', ') : <span className="text-muted-foreground">No site</span>}
                  </td>
                  <td className="py-1.5 pr-3 max-sm:p-0">
                    {p.sites.length === 0 && (
                      <Link to={`/settings/sites?add=${encodeURIComponent(p.site_url)}`} className="btn ml-auto w-max" aria-label={`Create site from ${name}`}><Plus className="size-3.5" />Create site</Link>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </div>
  )
}

export function GoogleConnection() {
  const { data, error, loading, set } = useLoad(() => api.get<GoogleStatus>('/google'), [])
  const [params, setParams] = useSearchParams()
  const [said, setSaid] = useState<Said | null>(null)
  const [connecting, setConnecting] = useState<GoogleLevel[] | null>(null)
  const [disconnecting, setDisconnecting] = useState<{ level: GoogleLevel; revision: string } | null>(null)
  // Counts disconnects: an answer to a check sent before one says what is no longer so.
  const disconnects = useRef(0)
  const heading = useId()

  // How the trip to Google went, said once: a reload or a shared address doesn't say it again.
  const outcome = params.get('google')
  useEffect(() => {
    if (outcome === null) return
    setSaid(OUTCOMES[outcome] ?? null)
    setParams((p) => { p.delete('google'); return p }, { replace: true })
  }, [outcome, setParams])

  // Ask Google whether each connection still works, once it is known there is one to ask about.
  const check = useCallback(async () => {
    const before = disconnects.current
    try {
      const now = await api.post<GoogleStatus>('/google/check', {})
      if (disconnects.current === before) set(now)
    } catch {
      // What was last known stays on the screen.
    }
  }, [set])
  const connected = Boolean(data?.configured && (data.organisation || data.workspace))
  useEffect(() => {
    if (connected) void check()
  }, [connected, check])

  const free = data ? LEVELS.filter((l) => !data[l]) : []
  const held = data ? LEVELS.filter((l) => data[l]) : []

  return (
    <section aria-labelledby={heading} >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-[320px]">
          <h2 id={heading} className="text-[15px] font-semibold">Google Search Console</h2>
          <p className="mt-1 text-muted-foreground">
            Connect a Google account that can see your sites in Search Console. OpenOptimize reads their figures and nothing else.
          </p>
        </div>
        {data?.configured && free.length > 0 && (
          <button type="button" className={primary} onClick={() => setConnecting(free)}>
            <Link2 className="size-3.5" /> Connect Google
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
            This install has no Google keys yet, so there is nothing to connect.{' '}
            <a className={link} href={GOOGLE_GUIDE} target="_blank" rel="noreferrer">How to add them</a>
          </p>
          <p className="mt-2">
            The redirect address to give Google: <code className="font-mono text-[12.5px] text-foreground wrap-anywhere">{`${window.location.origin}/api/google/callback`}</code>
          </p>
        </div>
      )}
      {data?.configured && held.length === 0 && (
        <div className="box mt-4 px-4 py-5 text-muted-foreground max-sm:px-3.5">No Google account is connected yet.</div>
      )}
      {data && held.length > 0 && (
        <div className="box mt-4 divide-y">
          {held.map((level) => {
            const connection = data[level]
            return connection && (
              <Row key={level} level={level} status={data} connection={connection} onReconnect={() => setConnecting([level])} onDisconnect={() => setDisconnecting({ level, revision: connection.revision })} />
            )
          })}
        </div>
      )}
      {/* Asked again when what is connected changes. */}
      {data?.configured && held.length > 0 && <Properties key={held.map((l) => data[l]?.revision).join()} />}
      {data && connecting && <ConnectDialog status={data} free={connecting} onClose={() => setConnecting(null)} />}
      {data && disconnecting && (
        <DisconnectDialog
          level={disconnecting.level}
          revision={disconnecting.revision}
          status={data}
          onClose={() => setDisconnecting(null)}
          onDone={({ revoked, ...now }) => {
            disconnects.current += 1
            setDisconnecting(null)
            set(now)
            setSaid(revoked
              ? { tone: 'low', text: 'Google is disconnected.' }
              : { tone: 'over', text: 'Disconnected here, but Google couldn’t be told. Remove OpenOptimize there too.', remove: true })
            // The same Google account may have been connected at the other level, and that ended too.
            if (now.configured && (now.organisation || now.workspace)) void check()
          }}
        />
      )}
    </section>
  )
}
