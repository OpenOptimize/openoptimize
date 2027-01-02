// Puts our Worker on the site in the person's own Cloudflare, with a token used once (decision 0240).
import { useId, useState, type FormEvent, type ReactNode } from 'react'
import { ExternalLink } from 'lucide-react'
import { Notice } from '@/components/Head'
import { GUIDE } from '@/components/Shell'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { momentName } from '@/lib/crawlers'
import type { CrawlerLog, CrawlersConnected, Site } from '@/lib/types'
import { primary } from './bits'

// Cloudflare fills in its own form from these. Its docs call it an API token template URL.
const PERMISSIONS = [
  { key: 'workers_scripts', type: 'edit', name: 'Workers Scripts: Edit', why: 'adds the Worker' },
  { key: 'workers_routes', type: 'edit', name: 'Workers Routes: Edit', why: 'has it run for this site, and sees if another one does' },
  { key: 'zone', type: 'read', name: 'Zone: Read', why: 'finds your domain' },
  { key: 'dns', type: 'read', name: 'DNS: Read', why: 'checks the site goes through Cloudflare, and that Pages doesn’t serve it. You can leave this one out' },
] as const
const TOKEN_PAGE = `https://dash.cloudflare.com/profile/api-tokens?${new URLSearchParams({
  permissionGroupKeys: JSON.stringify(PERMISSIONS.map(({ key, type }) => ({ key, type }))), accountId: '*', zoneId: 'all', name: 'OpenOptimize crawlers',
}).toString().replaceAll('+', '%20')}`

const link = 'font-medium text-foreground underline underline-offset-2'

/** A field for a token and what to do with it. The token is gone from here as soon as it is sent. */
function TokenForm({ label, working, send, focus, children }: { label: string; focus: boolean; working: string; send: (token: string) => Promise<void>; children?: ReactNode }) {
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const hint = useId()
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setToken('')
    await send(token)
    setBusy(false)
  }
  return (
    <form onSubmit={(e) => void submit(e)} className="grid gap-2">
      <label className="grid gap-1.5">
        <span className="font-medium">Cloudflare API token</span>
        <Input required autoFocus={focus} type="password" autoComplete="off" spellCheck={false} maxLength={500} disabled={busy} value={token} onChange={(e) => setToken(e.target.value)} aria-describedby={hint} className="h-9 font-mono text-[12.5px] max-sm:h-10" />
      </label>
      <p id={hint} className="text-[12.5px] text-muted-foreground">Used once and never stored. Delete it in Cloudflare afterwards.</p>
      <div className="flex flex-wrap justify-end gap-2">{children}<button disabled={busy} className={primary}>{busy ? working : label}</button></div>
      {busy && <p role="status" className="sr-only">{working}</p>}
    </form>
  )
}

export function ConnectCloudflare({ site, log, done, focus = false }: { site: Site; log: CrawlerLog; done: (said: CrawlersConnected) => void; focus?: boolean }) {
  const [asking, setAsking] = useState<'again' | 'remove' | 'forget' | ''>('')
  const [error, setError] = useState('')
  const [forgetting, setForgetting] = useState(false)
  const at = log.cloudflare
  const send = (tail: string) => async (token: string) => {
    setError('')
    try {
      done(await api.post<CrawlersConnected>(`/sites/${site.id}/crawler-log/cloudflare${tail}`, { token }))
      setAsking('')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Couldn’t connect Cloudflare. Try again.')
    }
  }
  const forget = async () => {
    setError('')
    setForgetting(true)
    try {
      done(await api.delete<CrawlersConnected>(`/sites/${site.id}/crawler-log/cloudflare`))
      setAsking('')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Couldn’t forget the connection. Try again.')
    }
    setForgetting(false)
  }
  const makeToken = (
    <>
      <p><a className={`inline-flex items-center gap-1 ${link}`} href={TOKEN_PAGE} target="_blank" rel="noreferrer">Make a token in Cloudflare<ExternalLink aria-hidden className="size-3.5" /></a>, with these permissions filled in. Under Zone Resources, choose only this site’s domain.</p>
      <ul aria-label="Permissions" className="list-disc space-y-0.5 pl-5 text-muted-foreground marker:text-muted-foreground">
        {PERMISSIONS.map((p) => <li key={p.key}><span className="font-medium text-foreground">{p.name}</span>: {p.why}</li>)}
      </ul>
    </>
  )
  return (
    <section aria-label="Connect Cloudflare" className="space-y-3 rounded-[10px] border p-3.5">
      {error && <Notice tone="over">{error}</Notice>}
      {at && (
        <>
          <p><span className="font-medium">Connected to Cloudflare</span> <span className="text-muted-foreground">on {momentName(at.connected_at)} UTC</span></p>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-[12.5px]">
            <dt className="text-muted-foreground">Domain</dt><dd className="wrap-anywhere">{at.zone}</dd>
            <dt className="text-muted-foreground">Worker</dt><dd className="wrap-anywhere">{at.worker}</dd>
            <dt className="text-muted-foreground">Runs on</dt><dd className="wrap-anywhere">{at.routes.join(', ')}</dd>
          </dl>
          {!at.fail_open && <Notice><strong className="font-semibold">Do this in Cloudflare, if you haven’t:</strong> set the Worker’s route to “Fail open”. OpenOptimize couldn’t do it. Without it, visitors see an error page if you go over Cloudflare’s free daily limit. <a className="font-medium underline underline-offset-2" href={`${GUIDE}crawlers/#set-the-route-to-fail-open`} target="_blank" rel="noreferrer">How to</a></Notice>}
        </>
      )}
      {!log.install_public && (!at || asking === 'again') ? (
        <Notice>OpenOptimize is at {log.install}, and Cloudflare can only send to a public https URL. Open it at one to connect.</Notice>
      ) : at && !asking ? (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn max-sm:h-10" onClick={() => setAsking('again')}>Connect again</button>
          <button type="button" className="btn max-sm:h-10" onClick={() => setAsking('remove')}>Remove from Cloudflare</button>
        </div>
      ) : asking === 'forget' ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="mr-auto">OpenOptimize forgets the Worker and changes nothing in Cloudflare. If it is still there, it goes on running, and you have to delete it there yourself.</span>
          <button type="button" className="btn max-sm:h-10" disabled={forgetting} onClick={() => { setAsking('remove'); setError('') }}>Cancel</button>
          <button type="button" className={primary} disabled={forgetting} onClick={() => void forget()}>Forget connection</button>
        </div>
      ) : (
        <>
          {asking === 'again' && <p>This brings the same Worker up to date, such as after you make a new secret or change the paths the site covers.</p>}
          {asking === 'remove' && <p>This takes the Worker and its route out of Cloudflare. Your site carries on without it, and data already received stays.</p>}
          {!at && <p className="text-muted-foreground">OpenOptimize adds the Worker and its route for you. It changes nothing else, and stops if another Worker is there.</p>}
          {makeToken}
          {asking === 'remove'
            ? <TokenForm key="remove" focus label="Remove" working="Removing…" send={send('/remove')}><button type="button" className="btn max-sm:h-10" onClick={() => { setAsking('forget'); setError('') }}>Forget without removing</button><button type="button" className="btn max-sm:h-10" onClick={() => { setAsking(''); setError('') }}>Cancel</button></TokenForm>
            : <TokenForm key="connect" focus={focus || !!asking} label="Connect" working="Connecting…" send={send('')}>{at && <button type="button" className="btn max-sm:h-10" onClick={() => { setAsking(''); setError('') }}>Cancel</button>}</TokenForm>}
        </>
      )}
      {at && !log.install_public && asking === 'again' && <button type="button" className="btn max-sm:h-10" onClick={() => setAsking('')}>Cancel</button>}
    </section>
  )
}
