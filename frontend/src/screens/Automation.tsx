import { useState, type FormEvent } from 'react'
import { Check, ChevronDown, ChevronRight, Copy, KeyRound, Plus } from 'lucide-react'
import { Head, Notice } from '@/components/Head'
import { GUIDE } from '@/components/Shell'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { ago } from '@/lib/format'
import type { Automation as AutomationData, Delivery, MadeToken, MadeWebhook, Webhook, WebhookEvent } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 items-center gap-2 rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const columns = 'flex h-9 items-center gap-4 px-3 text-[12.5px] text-muted-foreground'

const events: { value: WebhookEvent; label: string }[] = [
  { value: 'brief.ready', label: 'A brief is ready' },
  { value: 'brief.failed', label: 'A brief failed' },
  { value: 'brief.choosing', label: 'A brief is waiting for pages to be chosen' },
  { value: 'draft.done', label: 'A draft is marked done' },
  { value: 'publication.sent', label: 'A draft is sent to WordPress' },
  { value: 'publication.failed', label: 'A send to WordPress stops or fails' },
]

const deliveryTone = { delivered: 'ok', failed: 'over', pending: 'low' } as const
const deliveryLabel = { delivered: 'Delivered', failed: 'Failed', pending: 'Pending' } as const

const problemOf = (err: unknown) => (err instanceof ApiError ? err.message : 'Something went wrong. Try again.')

/** A secret shown once. The server keeps only a hash or a sealed copy, so there is no second look. */
function OneTimeSecret({ secret, what }: { secret: string; what: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    await navigator.clipboard.writeText(secret)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }
  return (
    <div className="grid gap-2">
      <div className="flex items-center gap-2">
        <Input readOnly value={secret} aria-label={what} onFocus={(e) => e.currentTarget.select()} className="h-9 font-mono text-[12.5px]" />
        <button type="button" className="btn" onClick={() => void copy()}>{copied ? <><Check className="size-4 text-good" />Copied</> : <><Copy className="size-4" />Copy</>}</button>
      </div>
      <p className="text-[12.5px] text-muted-foreground">Copy it now and keep it somewhere safe. It is shown only this once.</p>
    </div>
  )
}

function TokenDialog({ open, onOpenChange, onMade }: { open: boolean; onOpenChange: (o: boolean) => void; onMade: () => void }) {
  const [name, setName] = useState('')
  const [made, setMade] = useState<MadeToken | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const reset = (o: boolean) => {
    if (!o) { setName(''); setMade(null); setError('') }
    onOpenChange(o)
  }
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      setMade(await api.post<MadeToken>('/automation/tokens', { name }))
      onMade()
    } catch (err) {
      setError(problemOf(err))
    }
    setBusy(false)
  }

  return (
    <Dialog open={open} onOpenChange={reset}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">New token</DialogTitle>
          <DialogDescription className="text-[13.5px]">Lets a script or another tool use this workspace. Name it after what will use it.</DialogDescription>
        </DialogHeader>
        {made ? (
          <>
            <OneTimeSecret secret={made.secret} what="Access token" />
            <button type="button" className="btn ml-auto" onClick={() => reset(false)}>Done</button>
          </>
        ) : (
          <form onSubmit={(e) => void submit(e)} className="grid gap-3">
            <label className="grid gap-1.5">
              <span className="font-medium">Name</span>
              <Input required autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder="Publishing script" className="h-9" />
            </label>
            <button disabled={busy} className={`ml-auto ${primary}`}>Create token</button>
            {error && <Notice tone="over">{error}</Notice>}
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

function WebhookDialog({ open, onOpenChange, onMade }: { open: boolean; onOpenChange: (o: boolean) => void; onMade: () => void }) {
  const [url, setUrl] = useState('')
  const [picked, setPicked] = useState<Set<WebhookEvent>>(() => new Set(['brief.ready', 'brief.failed']))
  const [made, setMade] = useState<MadeWebhook | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const reset = (o: boolean) => {
    if (!o) { setUrl(''); setPicked(new Set(['brief.ready', 'brief.failed'])); setMade(null); setError('') }
    onOpenChange(o)
  }
  const flip = (e: WebhookEvent) => setPicked((s) => {
    const next = new Set(s)
    if (next.has(e)) next.delete(e)
    else next.add(e)
    return next
  })
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      // Keep the order fixed so the list reads the same everywhere.
      const chosen = events.map((x) => x.value).filter((v) => picked.has(v))
      setMade(await api.post<MadeWebhook>('/automation/webhooks', { url, events: chosen }))
      onMade()
    } catch (err) {
      setError(problemOf(err))
    }
    setBusy(false)
  }

  return (
    <Dialog open={open} onOpenChange={reset}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[520px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Add webhook</DialogTitle>
          <DialogDescription className="text-[13.5px]">Sends a signed POST to this URL for the events you select. Failed sends are retried for about a day.</DialogDescription>
        </DialogHeader>
        {made ? (
          <>
            <p>Use this to check that a request came from OpenOptimize.</p>
            <OneTimeSecret secret={made.secret} what="Signing secret" />
            <button type="button" className="btn ml-auto" onClick={() => reset(false)}>Done</button>
          </>
        ) : (
          <form onSubmit={(e) => void submit(e)} className="grid gap-3">
            <label className="grid gap-1.5">
              <span className="font-medium">URL</span>
              <Input type="url" required autoFocus value={url} onChange={(e) => setUrl(e.target.value)} maxLength={2000} placeholder="https://example.com/hooks/openoptimize" className="h-9" />
            </label>
            <fieldset className="grid gap-2">
              <legend className="mb-1.5 font-medium">Events</legend>
              {events.map((ev) => (
                <label key={ev.value} className="flex items-center gap-2">
                  <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={picked.has(ev.value)} onChange={() => flip(ev.value)} />
                  {ev.label} <span className="font-mono text-[12px] text-muted-foreground">{ev.value}</span>
                </label>
              ))}
              <p className="text-[12.5px] text-muted-foreground">To use this only for alerts, select none, then add it in the site’s Alerts settings.</p>
            </fieldset>
            <button disabled={busy} className={`ml-auto ${primary}`}>Add webhook</button>
            {error && <Notice tone="over">{error}</Notice>}
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

function DeliveryTag({ d }: { d: Delivery }) {
  return <span className="tag" data-status={deliveryTone[d.status]}>{deliveryLabel[d.status]}</span>
}

function Deliveries({ hookId }: { hookId: string }) {
  const { data, error, loading } = useLoad(() => api.get<Delivery[]>(`/automation/webhooks/${hookId}/deliveries`), [hookId])
  if (error) return <div className="mx-3 mb-2"><Notice tone="over">{error.message}</Notice></div>
  if (loading && !data) return <p className="px-3 py-3 text-muted-foreground">Loading…</p>
  if (!data || data.length === 0) return <p className="px-3 py-3 text-muted-foreground">Nothing sent yet.</p>
  return (
    <div className="box mx-3 mb-2 px-1 py-1">
      <div className="flex h-8 items-center gap-4 px-3 text-[12px] text-muted-foreground">
        <span className="flex-1">Event</span><span className="w-[100px]">Status</span><span className="w-[80px]">Response</span><span className="w-[70px]">Attempts</span><span className="w-[120px]">When</span><span className="w-[120px]">Next try</span>
      </div>
      {data.map((d) => (
        <div key={d.id} className="rounded-[8px] px-3 py-1 hover:bg-muted">
          <div className="flex min-h-8 items-center gap-4">
            <span className="min-w-0 flex-1">
              <span className="block truncate font-mono text-[12.5px]">{d.event}</span>
              {d.error && <span className="block truncate text-[12px] text-muted-foreground" title={d.error}>{d.error}</span>}
            </span>
            <span className="w-[100px]"><DeliveryTag d={d} /></span>
            <span className="w-[80px] tabular-nums text-muted-foreground">{d.response_code ?? '—'}</span>
            <span className="w-[70px] tabular-nums text-muted-foreground">{d.attempts}</span>
            <span className="w-[120px] text-muted-foreground">{ago(d.last_attempt ?? d.created)}</span>
            <span className="w-[120px] text-muted-foreground">{d.status === 'pending' && d.next_attempt ? ago(d.next_attempt) : '—'}</span>
          </div>
          {d.history.length > 0 && (
            <details className="py-1 text-[12px] text-muted-foreground">
              <summary className="cursor-pointer">Attempt history</summary>
              <ul className="mt-1 space-y-1 pl-4">
                {d.history.map((attempt) => (
                  <li key={attempt.number}>
                    Attempt {attempt.number} · <time dateTime={attempt.at} title={new Date(attempt.at).toLocaleString()}>{ago(attempt.at)}</time>
                    {attempt.response_code !== null && <> · HTTP {attempt.response_code}</>}
                    {attempt.error && <> · {attempt.error}</>}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      ))}
    </div>
  )
}

function WebhookRow({ hook, act }: { hook: Webhook; act: (work: () => Promise<unknown>) => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [ending, setEnding] = useState(false)
  // Bumped after a test, so the open list loads again and shows the ping.
  const [round, setRound] = useState(0)
  const off = Boolean(hook.revoked)
  const Chevron = open ? ChevronDown : ChevronRight
  const test = async () => {
    await act(() => api.post<Delivery>(`/automation/webhooks/${hook.id}/test`))
    setOpen(true)
    setRound((r) => r + 1)
  }
  return (
    <>
      <div className="flex min-h-12 items-center gap-4 rounded-[10px] px-3 py-1.5 hover:bg-muted">
        <button type="button" aria-expanded={open} aria-label={`Recent deliveries for ${hook.url}`} onClick={() => setOpen((o) => !o)} className="grid size-6 flex-none place-items-center rounded-md text-muted-foreground hover:text-foreground">
          <Chevron className="size-4" />
        </button>
        <span className={`min-w-0 flex-1 wrap-anywhere font-medium ${off ? 'text-muted-foreground' : ''}`}>{hook.url}</span>
        <span className="w-[200px] truncate font-mono text-[12px] text-muted-foreground" title={hook.events.join(', ')}>{hook.events.join(', ') || 'Alerts only'}</span>
        <span className="w-[150px]">
          {off ? <span className="tag" data-status="missing">Off</span>
            : hook.last_delivery ? <span className="flex items-center gap-2"><DeliveryTag d={hook.last_delivery} /><span className="text-[12.5px] text-muted-foreground">{ago(hook.last_delivery.created)}</span></span>
              : <span className="text-muted-foreground">Nothing sent yet</span>}
        </span>
        <span className="flex w-[210px] items-center justify-end gap-1.5">
          {!off && (ending ? (
            <>
              <button className="btn" onClick={() => setEnding(false)}>Keep</button>
              <button className="btn text-(--over-fg)" onClick={() => { setEnding(false); void act(() => api.delete(`/automation/webhooks/${hook.id}`)) }}>Turn it off</button>
            </>
          ) : (
            <>
              <button className="btn" onClick={() => void test()}>Send test</button>
              <button className="btn" onClick={() => setEnding(true)}>Turn off</button>
            </>
          ))}
        </span>
      </div>
      {open && <Deliveries key={round} hookId={hook.id} />}
    </>
  )
}

export function Automation() {
  const { data, error, loading, reload } = useLoad(() => api.get<AutomationData>('/automation/'), [])
  const [making, setMaking] = useState(false)
  const [adding, setAdding] = useState(false)
  const [revoking, setRevoking] = useState<string | null>(null)
  const [problem, setProblem] = useState('')
  const manage = data?.can_manage ?? false

  const act = async (work: () => Promise<unknown>) => {
    setProblem('')
    try {
      await work()
    } catch (err) {
      setProblem(problemOf(err))
    }
    await reload()
  }

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="API and webhooks" sub="Let scripts and other tools build briefs and score drafts, and send webhooks when one changes." />
      {(error || problem) && <div className="mx-6 mb-3"><Notice tone="over">{problem || error?.message}</Notice></div>}
      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-4">
        {data && (
          <p className="px-3 pb-4 text-muted-foreground">
            API URL <code className="font-mono text-[12.5px] wrap-anywhere text-foreground">{data.base_url}/api/v1</code>. See <a href={`${GUIDE}api`} target="_blank" rel="noreferrer" className="text-foreground underline">the API guide</a>.
          </p>
        )}
        {data && !manage && <div className="mx-3"><Notice>Only an owner or admin can make tokens and webhooks. Ask one of them if you need one.</Notice></div>}

        {manage && data && (
          <>
            <section aria-labelledby="tokens-title">
              <div className="flex items-center gap-3 px-3 pb-1">
                <h2 id="tokens-title" className="text-[15px] font-semibold">Access tokens</h2>
                <button className={`ml-auto ${primary}`} onClick={() => setMaking(true)}><KeyRound className="size-4" />New token</button>
              </div>
              {/* Columns keep readable widths and scroll sideways in a narrow window, as People does. */}
              <div tabIndex={0} role="region" aria-label="Access tokens list" className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
                <div className="min-w-[900px]">
                  <div className={columns}>
                    <span className="flex-1">Name</span><span className="w-[110px]">Token</span><span className="w-[150px]">Made by</span><span className="w-[120px]">Last used</span><span className="w-[90px]">State</span><span className="w-[200px]" />
                  </div>
                  {data.tokens.map((t) => {
                    const revoked = Boolean(t.revoked)
                    return (
                      <div key={t.id} className="flex min-h-12 items-center gap-4 rounded-[10px] px-3 py-1.5 hover:bg-muted">
                        {/* Whole, never cut short: two tokens can differ only at the end of their names. */}
                        <span className={`min-w-0 flex-1 wrap-anywhere font-medium ${revoked ? 'text-muted-foreground' : ''}`}>{t.name}</span>
                        <span className="w-[110px] font-mono text-[12.5px] text-muted-foreground">{t.prefix}…</span>
                        <span className="w-[150px] truncate text-muted-foreground">{t.created_by}</span>
                        <span className="w-[120px] text-muted-foreground">{t.last_used ? ago(t.last_used) : 'Not yet'}</span>
                        <span className="w-[90px]"><span className="tag" data-status={revoked ? 'missing' : 'ok'}>{revoked ? 'Revoked' : 'Active'}</span></span>
                        <span className="flex w-[200px] items-center justify-end gap-1.5">
                          {!revoked && (revoking === t.id ? (
                            <>
                              <button className="btn" onClick={() => setRevoking(null)}>Keep</button>
                              <button className="btn text-(--over-fg)" onClick={() => { setRevoking(null); void act(() => api.delete(`/automation/tokens/${t.id}`)) }}>Revoke it</button>
                            </>
                          ) : <button className="btn" onClick={() => setRevoking(t.id)}>Revoke</button>)}
                        </span>
                      </div>
                    )
                  })}
                </div>
              </div>
              {data.tokens.length === 0 && <p className="px-3 py-4 text-muted-foreground">No tokens yet.</p>}
            </section>

            <section aria-labelledby="webhooks-title" className="mt-8">
              <div className="flex items-center gap-3 px-3 pb-1">
                <h2 id="webhooks-title" className="text-[15px] font-semibold">Webhooks</h2>
                <button className={`ml-auto ${primary}`} onClick={() => setAdding(true)}><Plus className="size-4" />Add webhook</button>
              </div>
              <div tabIndex={0} role="region" aria-label="Webhooks list" className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
                <div className="min-w-[880px]">
                  <div className={columns}>
                    <span className="w-6" /><span className="flex-1">URL</span><span className="w-[200px]">Events</span><span className="w-[150px]">Last delivery</span><span className="w-[210px]" />
                  </div>
                  {data.webhooks.map((h) => <WebhookRow key={h.id} hook={h} act={act} />)}
                </div>
              </div>
              {data.webhooks.length === 0 && <p className="px-3 py-4 text-muted-foreground">No webhooks yet.</p>}
            </section>
          </>
        )}
        {loading && !data && !error && <p className="px-6 py-16 text-center text-muted-foreground">Loading…</p>}
      </div>
      {manage && <TokenDialog open={making} onOpenChange={setMaking} onMade={() => void reload()} />}
      {manage && <WebhookDialog open={adding} onOpenChange={setAdding} onMade={() => void reload()} />}
    </div>
  )
}
