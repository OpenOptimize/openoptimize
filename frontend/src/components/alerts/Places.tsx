// Where a site's alerts go: email, Slack and webhooks, right away, daily or weekly (decision 0214).
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Pick, primary } from '@/components/site/bits'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { LEVELS } from '@/lib/alerts'
import { api, ApiError } from '@/lib/api'
import { useSites } from '@/lib/sites'
import type { AlertPlace, AlertPlaces, AlertSeverity, PlaceIn, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const TEST_TIMEOUT_MS = 20_000

const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')

const KINDS: [PlaceIn['kind'], string][] = [['email', 'Email'], ['slack', 'Slack'], ['webhook', 'Webhook']]
const WHEN: [PlaceIn['when'], string][] = [['now', 'Right away'], ['daily', 'Daily'], ['weekly', 'Weekly']]
const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const LEVEL = Object.entries(LEVELS) as [AlertSeverity, string][]
const hourName = (hour: number) => `${hour % 12 || 12}:00 ${hour < 12 ? 'am' : 'pm'}`
const zoneName = (zone: string) => zone.split('/').at(-1)!.replaceAll('_', ' ')

/** What is sent, and when. */
function sends(p: PlaceIn): string[] {
  if (!p.levels.length) return [`Weekly summary every ${DAYS[p.weekday]} at ${hourName(p.hour)}, ${zoneName(p.zone)} time`]
  const which = p.levels.length < LEVEL.length && LEVEL.filter(([l]) => p.levels.includes(l)).map(([, name]) => name).join(', ')
  return [often(p), which, p.digest && `Weekly summary on ${DAYS[p.weekday]}s`].filter((said) => said !== false)
}
const often = (p: PlaceIn) => (p.when === 'now' ? 'Right away' : `${p.when === 'daily' ? 'Daily' : `Every ${DAYS[p.weekday]}`} at ${hourName(p.hour)}, ${zoneName(p.zone)} time`)

export function Places({ site }: { site: Site }) {
  const { data, error, reload } = useLoad(() => api.get<AlertPlaces>(`/sites/${site.id}/alerts/places`), [site.id])
  const { sites } = useSites()
  const many = (sites?.length ?? 0) > 1
  const [editing, setEditing] = useState<AlertPlace | 'new' | null>(null)
  const [busy, setBusy] = useState('')
  // What happened to one of them, said beside it.
  const [said, setSaid] = useState<{ id: string; text: string; bad: boolean } | null>(null)
  const act = async (id: string, work: () => Promise<string>) => {
    setBusy(id)
    setSaid(null)
    try {
      const text = await work()
      if (text) setSaid({ id, text, bad: false })
    } catch (e) {
      setSaid({ id, text: failed(e), bad: true })
    }
    setBusy('')
  }
  const test = (p: AlertPlace) => act(p.id, async () => {
    const stop = new AbortController()
    const timer = window.setTimeout(() => stop.abort(), TEST_TIMEOUT_MS)
    try {
      const { problem } = await api.postUnasked<{ problem: string }>(
        `/sites/${site.id}/alerts/places/${p.id}/test`, undefined, { redirect: 'manual', signal: stop.signal },
      )
      if (problem) throw new ApiError(400, problem)
      return p.kind === 'webhook' ? 'Test on its way. See the result in Settings → API and webhooks.' : 'Test sent.'
    } catch (e) {
      if (stop.signal.aborted) throw new ApiError(0, 'The test took too long. Check the destination before trying again.')
      if (e instanceof ApiError && e.status === 401) throw new ApiError(401, 'Reload and sign in again to send a test.')
      throw e
    } finally {
      window.clearTimeout(timer)
    }
  })
  const turn = (p: AlertPlace) => act(p.id, async () => {
    await api.put(`/sites/${site.id}/alerts/places/${p.id}`, { ...sendable(p), on: !p.on })
    await reload()
    return ''
  })
  return (
    <section id="where" aria-labelledby="where-title">
      <div className="mb-2.5 flex min-h-8 items-center justify-between gap-3">
        <h2 id="where-title" className="font-semibold">Send alerts to</h2>
        <button className="btn max-sm:h-10" disabled={!data} onClick={() => setEditing('new')}><Plus aria-hidden className="size-3.5" />Add</button>
      </div>
      {error && !data && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
      {data?.places.length === 0 && <p className="text-[13px] text-muted-foreground">Alerts only show in OpenOptimize. Add an email, Slack channel or webhook to have them sent.</p>}
      {!!data?.places.length && (
        <ul className="box divide-y">
          {data.places.map((p) => (
            <li key={p.id} className="px-4 py-3.5">
              <div className="flex items-start gap-3 max-sm:flex-wrap">
                <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-50px)]">
                  <h3 className="wrap-anywhere font-medium">{p.title}</h3>
                  <p className="mt-0.5 text-[12.5px] text-muted-foreground">
                    {[p.kind === 'slack' && p.title !== 'Slack' && 'Slack', p.kind === 'webhook' && 'Webhook', ...sends(p), many && p.all_sites && 'All sites'].filter(Boolean).join(' · ')}
                  </p>
                </div>
                <button role="switch" aria-checked={p.on} aria-label={`Send alerts to ${p.title}`} disabled={busy === p.id} className="toggle mt-1.5 sm:order-last" onClick={() => void turn(p)} />
                <div className="flex gap-2">
                  <button className="btn max-sm:h-10" aria-label={`Send a test to ${p.title}`} disabled={busy === p.id} onClick={() => void test(p)}>{busy === p.id ? 'Wait…' : 'Test'}</button>
                  <button className="btn max-sm:h-10" aria-label={`Edit ${p.title}`} disabled={busy === p.id} onClick={() => setEditing(p)}>Edit</button>
                </div>
              </div>
              <div role="status">
                {said?.id === p.id ? (said.bad ? <div className="mt-2.5"><Notice tone="over">{said.text}</Notice></div> : <p className="mt-1.5 text-[12.5px]">{said.text}</p>)
                  : p.on && p.problem ? <div className="mt-2.5"><Notice tone="over">{p.problem}</Notice></div> : null}
              </div>
            </li>
          ))}
        </ul>
      )}
      {editing && data && <PlaceDialog site={site} many={many} known={data} place={editing === 'new' ? null : editing} close={(changed) => { setEditing(null); if (changed) { setSaid(null); void reload() } }} />}
    </section>
  )
}

const sendable = ({ all_sites, kind, person, webhook, name, levels, on, when, hour, weekday, zone, digest }: PlaceIn): PlaceIn => ({ all_sites, kind, person, webhook, name, levels, on, when, hour, weekday, zone, digest })

function PlaceDialog({ site, many, known, place, close }: { site: Site; many: boolean; known: AlertPlaces; place: AlertPlace | null; close: (changed: boolean) => void }) {
  const [form, setForm] = useState<PlaceIn>(() => (place ? sendable(place) : {
    all_sites: false, kind: known.mail ? 'email' : 'slack', person: known.people[0]?.id ?? null, webhook: known.webhooks[0]?.id ?? null, name: '', levels: LEVEL.map(([l]) => l), on: true,
    when: 'daily', hour: 8, weekday: 0, zone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', digest: false,
  }))
  const [address, setAddress] = useState('')
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState(false)
  const [problem, setProblem] = useState('')
  const put = (next: Partial<PlaceIn>) => setForm((old) => ({ ...old, ...next }))
  const at = `/sites/${site.id}/alerts/places`
  const send = async (work: () => Promise<unknown>) => {
    setBusy(true)
    setProblem('')
    try {
      await work()
      close(true)
    } catch (e) {
      setProblem(failed(e))
      setBusy(false)
    }
  }
  const save = (e: FormEvent) => {
    e.preventDefault()
    const body = { ...form, address: form.kind === 'slack' ? address : '' }
    void send(() => (place ? api.put(`${at}/${place.id}`, body) : api.post(at, body)))
  }
  const kept = place?.kind === 'slack'
  const person = form.person ?? known.people[0]?.id ?? ''
  const hook = form.webhook ?? known.webhooks[0]?.id ?? ''
  // Someone who can no longer see alerts, or a webhook turned off, still shows as what is chosen.
  const people = known.people.some((p) => p.id === person) ? known.people : [{ id: person, email: place?.title ?? '' }, ...known.people]
  const hooks = !hook || known.webhooks.some((w) => w.id === hook) ? known.webhooks : [{ id: hook, url: place?.title ?? '' }, ...known.webhooks]
  const alerts = form.levels.length > 0
  const can = (alerts || form.digest) && (form.kind !== 'webhook' || !!hook) && (form.kind !== 'email' || known.mail)
  const day = <Pick label="Day" value={String(form.weekday)} set={(d) => put({ weekday: Number(d) })} options={DAYS.map((d, n) => [String(n), d])} />
  const hour = <><Pick label="Hour" value={String(form.hour)} set={(h) => put({ hour: Number(h) })} options={Array.from({ length: 24 }, (_, h) => [String(h), hourName(h)])} /><span className="text-[12.5px] text-muted-foreground">{zoneName(form.zone)} time</span></>
  const choose = (kind: PlaceIn['kind']) => put({ kind, person: kind === 'email' ? person : null, webhook: kind === 'webhook' ? hook || null : null })
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close(false) }}>
      <DialogContent className="p-5 text-[13.5px] sm:max-w-[480px]">
        <form onSubmit={save} className="min-w-0 space-y-5">
          <DialogHeader><DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">{place ? 'Edit where alerts go' : 'Send alerts to'}</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <span className="seg" role="group" aria-label="Send by">
              {KINDS.map(([k, label]) => <button key={k} type="button" aria-pressed={form.kind === k} className="max-sm:h-9!" onClick={() => choose(k)}>{label}</button>)}
            </span>
            {form.kind === 'email' && (known.mail
              ? <Pick label="Person" value={person} set={(id) => put({ person: id })} options={people.map((p) => [p.id, p.email])} className="w-full" />
              : <Notice>Email isn’t set up on this server. The setup guide says how.</Notice>)}
            {form.kind === 'slack' && (
              <>
                <label className="block space-y-1.5">
                  <span className="block font-medium">Incoming webhook URL</span>
                  <Input type="password" autoComplete="off" required={!kept} value={address} maxLength={600} onChange={(e) => setAddress(e.target.value)} placeholder={kept ? 'Saved. Paste another to change it.' : 'https://hooks.slack.com/services/…'} className="max-sm:h-10" />
                  <span className="block text-[12.5px] text-muted-foreground"><a href="https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/" target="_blank" rel="noreferrer" className="underline underline-offset-2 hover:text-foreground">Make one in Slack</a> for the channel you want. It’s kept encrypted, and never shown again.</span>
                </label>
                <label className="block space-y-1.5"><span className="block font-medium">Channel name</span><Input required value={form.name} maxLength={120} placeholder="#seo" onChange={(e) => put({ name: e.target.value })} className="max-sm:h-10" /></label>
              </>
            )}
            {form.kind === 'webhook' && (hooks.length
              ? <Pick label="Webhook" value={hook} set={(id) => put({ webhook: id })} options={hooks.map((w) => [w.id, w.url])} className="w-full" />
              : <Notice>There are no webhooks yet. Add one in <Link to="/settings/api" className="underline underline-offset-2">API and webhooks</Link>.</Notice>)}
          </div>
          <fieldset className="flex flex-wrap gap-x-5 gap-y-2">
            <legend className="mb-2 font-medium">Alerts</legend>
            {LEVEL.map(([level, name]) => (
              <label key={level} className="flex min-h-6 items-center gap-2 max-sm:min-h-10">
                <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={form.levels.includes(level)} onChange={() => put({ levels: LEVEL.map(([l]) => l).filter((l) => (l === level ? !form.levels.includes(l) : form.levels.includes(l))) })} />
                {name}
              </label>
            ))}
          </fieldset>
          {alerts && (
            <fieldset className="space-y-2">
              <legend className="mb-2 font-medium">When</legend>
              <div className="flex flex-wrap items-center gap-2">
                <Pick label="How often" value={form.when} set={(w) => put({ when: w as PlaceIn['when'] })} options={WHEN} />
                {form.when === 'weekly' && day}
                {form.when !== 'now' && hour}
              </div>
              <p className="text-[12.5px] text-muted-foreground">{form.when === 'now' ? 'Alerts found at the same time are sent in one message.' : 'One message with all new alerts. Nothing is sent if there are none.'}</p>
            </fieldset>
          )}
          <fieldset className="space-y-2">
            <legend className="sr-only">Weekly summary</legend>
            <label className="flex min-h-6 items-center gap-2 font-medium max-sm:min-h-10">
              <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={form.digest} onChange={() => put({ digest: !form.digest })} />
              Weekly summary
            </label>
            <p className="text-[12.5px] text-muted-foreground">Clicks compared to last week, biggest gains and losses, open alerts and published pages.{form.digest && alerts && form.when === 'weekly' && ' It comes at the same time.'}</p>
            {form.digest && !(alerts && form.when === 'weekly') && (
              <div className="flex flex-wrap items-center gap-2">
                {day}
                {alerts && form.when === 'daily' ? <span className="text-[12.5px] text-muted-foreground">at {hourName(form.hour)}, {zoneName(form.zone)} time</span> : hour}
              </div>
            )}
          </fieldset>
          {!alerts && !form.digest && <p className="text-[12.5px] text-muted-foreground">Choose which alerts to send, or a weekly summary.</p>}
          {many && (
            <Pick label="Sites" value={form.all_sites ? 'all' : 'one'} set={(v) => put({ all_sites: v === 'all' })} options={[['one', `Only ${site.name}`], ['all', 'All sites, and those added later']]} className="w-full" />
          )}
          {problem && <Notice tone="over">{problem}</Notice>}
          <DialogFooter>
            {place && <button type="button" className="btn justify-center max-sm:h-10 sm:mr-auto" disabled={busy} onClick={(e) => (e.detail > 1 ? undefined : sure ? void send(() => api.delete(`${at}/${place.id}`)) : setSure(true))}>{sure ? 'Yes, delete it' : 'Delete'}</button>}
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={() => close(false)}>Cancel</button>
            <button className={primary} disabled={busy || !can}>{busy ? 'Saving…' : 'Save'}</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
