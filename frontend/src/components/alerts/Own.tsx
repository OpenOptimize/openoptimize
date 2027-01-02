// Alerts someone sets up for a site: a figure, some filters, and a change or a limit (decision 0213).
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { Plus, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Pick, primary } from '@/components/site/bits'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { LEVELS, loadCounts } from '@/lib/alerts'
import { api, ApiError } from '@/lib/api'
import { countryName } from '@/lib/keywords'
import { daysName, plural, type Measure } from '@/lib/sites'
import type { AlertSeverity, OwnAlert, OwnFilter, OwnIn, OwnRule, OwnTried, Performance, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Level } from './bits'
import { AlertChart } from './Chart'

const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')

export function OwnAlerts({ site }: { site: Site }) {
  const { data, error, reload } = useLoad(() => api.get<OwnAlert[]>(`/sites/${site.id}/alerts/own`), [site.id])
  const [editing, setEditing] = useState<OwnAlert | 'new' | null>(null)
  const [busy, setBusy] = useState('')
  const [problem, setProblem] = useState('')
  const turn = async ({ id, name, severity, rule, on }: OwnAlert) => {
    if (!rule) return
    setBusy(id)
    setProblem('')
    try {
      await api.put(`/sites/${site.id}/alerts/own/${id}`, { name, severity, rule, on: !on })
      void loadCounts()
      await reload()
    } catch (e) {
      setProblem(failed(e))
    }
    setBusy('')
  }
  return (
    <section id="search.own" aria-labelledby="own-alerts">
      <div className="mb-2.5 flex min-h-8 items-center justify-between gap-3">
        <h2 id="own-alerts" className="font-semibold">Your own alerts</h2>
        <button className="btn max-sm:h-10" onClick={() => setEditing('new')}><Plus aria-hidden className="size-3.5" />New alert</button>
      </div>
      {(problem || error) && <div className="mb-2.5"><Notice tone="over">{problem || error!.message}{!problem && <button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button>}</Notice></div>}
      {data?.length === 0 && <p className="text-[13px] text-muted-foreground">Choose a figure to watch, such as clicks to one part of the site.</p>}
      {!!data?.length && (
        <ul className="box divide-y">
          {data.map((own) => (
            <li key={own.id} className="flex items-start gap-4 px-4 py-3.5">
              <div className="min-w-0 flex-1">
                <h3 className="wrap-anywhere font-medium">{own.name || own.sentence}</h3>
                {own.name && <p className="mt-0.5 wrap-anywhere text-[12.5px] text-muted-foreground">{own.sentence}</p>}
                <p className="mt-1 flex flex-wrap items-center gap-x-3 text-[12.5px] text-muted-foreground">
                  <Level of={own.severity} />
                  {own.alert && <Link to={`/sites/${site.id}/alerts?open=${own.alert}`} className="underline underline-offset-2 hover:text-foreground">See its alert</Link>}
                </p>
              </div>
              <button className="btn max-sm:h-10" aria-label={`Edit ${own.name || own.sentence}`} onClick={() => setEditing(own)}>Edit</button>
              <button role="switch" aria-checked={own.on} aria-label={own.name || own.sentence} disabled={busy === own.id || !own.rule} className="toggle mt-1.5 max-sm:mt-2.5" onClick={() => void turn(own)} />
            </li>
          ))}
        </ul>
      )}
      {editing && <OwnDialog site={site} own={editing === 'new' ? null : editing} close={(changed) => { setEditing(null); if (changed) { void reload(); void loadCounts() } }} />}
    </section>
  )
}

const FIGURES: [Measure, string][] = [['clicks', 'Clicks'], ['impressions', 'Impressions'], ['ctr', 'CTR'], ['position', 'Average position']]
const TESTS: Record<'number' | 'position', [OwnRule['test'], string][]> = {
  number: [['fell', 'fell by at least'], ['rose', 'rose by at least'], ['under', 'is under'], ['over', 'is over']],
  position: [['fell', 'got worse by at least'], ['rose', 'got better by at least'], ['under', 'is better than'], ['over', 'is worse than']],
}
const DAYS: [string, string][] = [['1', '1 day'], ['7', '7 days'], ['14', '14 days'], ['28', '28 days'], ['91', '91 days']]
const FIELDS: [OwnFilter['on'], string][] = [['page', 'Page'], ['query', 'Search'], ['country', 'Country'], ['device', 'Device']]
const WORDS: [OwnFilter['operator'], string][] = [['contains', 'contains'], ['not_contains', 'doesn’t contain'], ['starts_with', 'starts with'], ['equals', 'is'], ['not_equals', 'isn’t']]
const FEW = WORDS.slice(3)
const DEVICES: [string, string][] = [['mobile', 'Mobile'], ['desktop', 'Desktop'], ['tablet', 'Tablet']]

type Form = Omit<OwnRule, 'amount' | 'least'> & { amount: string; least: string; name: string; severity: AlertSeverity }
const START: Form = { metric: 'clicks', filters: [], days: 7, test: 'fell', amount: '25', unit: 'percent', against: 'before', least: '', name: '', severity: 'look' }
const from = ({ rule, ...own }: OwnAlert): Form => ({ ...START, ...(rule && { ...rule, amount: String(rule.amount), least: rule.least ? String(rule.least) : '' }), name: own.name, severity: own.severity })
const changes = (f: Pick<Form, 'test'>) => f.test === 'fell' || f.test === 'rose'

/** Null until enough of it is filled in. */
function ruleOf(f: Form): OwnRule | null {
  const amount = Number(f.amount)
  const least = Number(f.least || 0)
  if (!f.amount.trim() || !(amount > 0) || !Number.isFinite(amount) || !Number.isInteger(least) || least < 0) return null
  if (f.test === 'fell' && f.unit === 'percent' && amount > 100) return null
  if (f.filters.some((x) => !x.value.trim())) return null
  return { metric: f.metric, filters: f.filters, days: f.days, test: f.test, amount, unit: f.unit, against: f.against, least }
}

const WAIT = 600
function useTried(site: Site, rule: OwnRule | null) {
  const key = rule ? JSON.stringify(rule) : ''
  const [said, setSaid] = useState<{ key: string; tried: OwnTried | null; rule: OwnRule | null; problem: string }>({ key: '', tried: null, rule: null, problem: '' })
  const [tries, setTries] = useState(0)
  useEffect(() => {
    if (!key) return
    let on = true
    const timer = window.setTimeout(async () => {
      try {
        const tried = await api.post<OwnTried>(`/sites/${site.id}/alerts/own/try`, JSON.parse(key))
        if (on) setSaid({ key, tried, rule: JSON.parse(key) as OwnRule, problem: '' })
      } catch (e) {
        if (on) setSaid({ key, tried: null, rule: null, problem: failed(e) })
      }
    }, WAIT)
    return () => {
      on = false
      window.clearTimeout(timer)
    }
  }, [site.id, key, tries])
  return { ...said, fresh: said.key === key, again: () => setTries((n) => n + 1) }
}

function OwnDialog({ site, own, close }: { site: Site; own: OwnAlert | null; close: (changed: boolean) => void }) {
  const [form, setForm] = useState<Form>(() => (own ? from(own) : START))
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState(false)
  const [problem, setProblem] = useState('')
  const [leveled, setLeveled] = useState(!!own)
  const put = (next: Partial<Form>) => setForm((old) => ({ ...old, ...next }))
  const place = form.metric === 'position'
  const change = changes(form)
  const rule = ruleOf(form)
  const tried = useTried(site, rule)
  /** What fits one kind of figure or change means nothing for another. */
  const kind = (metric: Measure, test: OwnRule['test']) => {
    const next: Partial<Form> = { metric, test }
    if (changes({ test }) !== change || (metric === 'position') !== place) {
      next.unit = changes({ test }) && metric !== 'position' ? 'percent' : 'number'
      next.amount = !changes({ test }) ? '' : metric === 'position' ? '3' : '25'
      if (!changes({ test })) next.against = 'before'
    } else if (metric !== form.metric && (!change || form.unit === 'number') && !(place && metric === 'position')) next.amount = ''
    if (test !== form.test && !leveled) next.severity = test === 'rose' ? 'good' : 'look'
    put(next)
  }
  const send = async (act: () => Promise<unknown>) => {
    setBusy(true)
    setProblem('')
    try {
      await act()
      close(true)
    } catch (e) {
      setProblem(failed(e))
      setBusy(false)
    }
  }
  const save = (e: FormEvent) => {
    e.preventDefault()
    if (!rule) return
    const body: OwnIn = { name: form.name.trim(), severity: form.severity, on: own?.on ?? true, rule }
    void send(() => (own ? api.put(`/sites/${site.id}/alerts/own/${own.id}`, body) : api.post(`/sites/${site.id}/alerts/own`, body)))
  }
  const span = form.days === 1 ? 'the same day a week before' : `the ${form.days} days before`
  const suffix = form.metric === 'ctr' ? (change ? 'points' : '%') : place && change ? 'places' : ''
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close(false) }}>
      <DialogContent className="gap-5 p-5 [--dialog-gap:1.25rem] text-[13.5px] sm:max-w-[600px]">
        <form onSubmit={save} className="contents">
          <DialogHeader><DialogTitle className="text-[16px] font-semibold leading-snug">{own ? 'Edit alert' : 'New alert'}</DialogTitle></DialogHeader>
          <fieldset className="flex flex-wrap items-center gap-2">
            <legend className="mb-2 font-medium">Tell me when</legend>
            <Pick label="Figure" value={form.metric} set={(m) => kind(m as Measure, form.test)} options={FIGURES} className="max-sm:w-full" />
            <Pick label="Change or limit" value={form.test} set={(t) => kind(form.metric, t as OwnRule['test'])} options={TESTS[place ? 'position' : 'number']} className="max-sm:flex-1" />
            <Input aria-label="How much" type="number" inputMode="decimal" required min={0} max={form.test === 'fell' && form.unit === 'percent' ? 100 : undefined} step="any" value={form.amount} onChange={(e) => put({ amount: e.target.value })} className="h-8 w-20 flex-none max-sm:h-10" />
            {change && !place ? <Pick label="Unit" value={form.unit} set={(u) => put({ unit: u as OwnRule['unit'] })} options={[['percent', '%'], ['number', form.metric === 'ctr' ? 'points' : form.metric]]} /> : suffix}
            <span>in</span>
            <Pick label="Period" value={String(form.days)} set={(d) => put({ days: Number(d) as OwnRule['days'] })} options={DAYS} />
            {change && <><span className="whitespace-nowrap">compared with</span><Pick label="Compared with" value={form.against} set={(a) => put({ against: a as OwnRule['against'] })} options={[['before', span], ['last_year', 'a year before']]} /></>}
          </fieldset>
          <Narrowed site={site} list={form.filters} set={(filters) => put({ filters })} />
          <Tried tried={tried} form={form} filled={!!rule} opens={!own || (own.on && !own.alert)} />
          <div className="grid gap-3 sm:grid-cols-[1fr_auto_auto]">
            <label className="space-y-1.5"><span className="block text-[12.5px] text-muted-foreground">Name (optional)</span><Input value={form.name} maxLength={120} onChange={(e) => put({ name: e.target.value })} className="max-sm:h-10" /></label>
            <label className="space-y-1.5" title="Says nothing while there are fewer impressions than this. It keeps small numbers from setting it off."><span className="block text-[12.5px] text-muted-foreground">Fewest impressions</span><Input type="number" inputMode="numeric" min={0} step={1} placeholder="0" value={form.least} onChange={(e) => put({ least: e.target.value })} className="max-sm:h-10 sm:w-32" /></label>
            <div className="space-y-1.5"><span aria-hidden className="block text-[12.5px] text-muted-foreground">Level</span><Pick label="Level" value={form.severity} set={(s) => { setLeveled(true); put({ severity: s as AlertSeverity }) }} options={Object.entries(LEVELS)} /></div>
          </div>
          {problem && <Notice tone="over">{problem}</Notice>}
          <DialogFooter>
            {own && <button type="button" className="btn justify-center max-sm:h-10 sm:mr-auto" disabled={busy} onClick={(e) => (e.detail > 1 ? undefined : sure ? void send(() => api.delete(`/sites/${site.id}/alerts/own/${own.id}`)) : setSure(true))}>{sure ? 'Yes, delete it' : 'Delete'}</button>}
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={() => close(false)}>Cancel</button>
            <button className={primary} disabled={busy || !rule}>{busy ? 'Saving…' : 'Save'}</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function Narrowed({ site, list, set }: { site: Site; list: OwnFilter[]; set: (list: OwnFilter[]) => void }) {
  const needed = list.some((f) => f.on === 'country')
  const add = useRef<HTMLButtonElement>(null)
  const { data, error, reload } = useLoad(() => (needed ? api.get<Performance>(`/sites/${site.id}/performance`) : Promise.resolve(null)), [site.id, needed])
  // Google's "unknown" has no short name, and can't be asked for.
  const countries = (data?.countries ?? []).filter(([, short]) => short).map(([code, short]): [string, string] => [code, countryName(short)])
  const put = (n: number, next: Partial<OwnFilter>) => set(list.map((f, i) => (i === n ? { ...f, ...next } : f)))
  const few = (on: OwnFilter['on']) => on === 'country' || on === 'device'
  const choices = (f: OwnFilter): [string, string][] => {
    const known = f.on === 'device' ? DEVICES : countries
    return known.some(([v]) => v === f.value) ? known : [[f.value, f.value ? f.value.toUpperCase() : 'Choose…'], ...known]
  }
  return (
    <fieldset className="space-y-2">
      <legend className="mb-2 font-medium">Only for</legend>
      {list.map((f, n) => (
        <div key={n} role="group" aria-label={`Filter ${n + 1}`} className="flex flex-wrap items-center gap-2">
          <Pick label="Filter by" value={f.on} set={(on) => put(n, { on: on as OwnFilter['on'], operator: few(on as OwnFilter['on']) ? 'equals' : 'contains', value: on === 'device' ? 'mobile' : '' })} options={FIELDS} className="max-sm:flex-1" />
          <Pick label="Condition" value={f.operator} set={(o) => put(n, { operator: o as OwnFilter['operator'] })} options={few(f.on) ? FEW : WORDS} className="max-sm:flex-1" />
          <span className="flex min-w-[180px] flex-1 items-center gap-2 max-sm:basis-full">
            {few(f.on) ? <Pick label="Value" value={f.value} set={(value) => put(n, { value })} options={choices(f)} className="flex-1" />
              : <Input aria-label="Value" autoFocus={!f.value} required maxLength={2000} placeholder={f.on === 'page' ? (f.operator === 'equals' || f.operator === 'not_equals' || f.operator === 'starts_with' ? site.home : '/guides/') : ''} value={f.value} onChange={(e) => put(n, { value: e.target.value })} className="flex-1 max-sm:h-10" />}
            <button type="button" aria-label={`Remove filter ${n + 1}`} className="tool tool-touch flex-none" onClick={() => { set(list.filter((_, i) => i !== n)); add.current?.focus() }}><X className="size-4" /></button>
          </span>
        </div>
      ))}
      {needed && error && <Notice tone="over">The countries didn’t load.<button type="button" className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
      <button ref={add} type="button" className="btn max-sm:h-10" onClick={() => set([...list, { on: 'page', operator: 'contains', value: '' }])}><Plus aria-hidden className="size-3.5" />Add filter</button>
      {list.length === 0 && <span className="ml-3 text-muted-foreground">The whole site</span>}
    </fieldset>
  )
}

/** How often it would have fired, so nobody finds out by being told too often. */
function Tried({ tried: { tried, rule, problem, fresh, again }, form, filled, opens }: { tried: ReturnType<typeof useTried>; form: Form; filled: boolean; opens: boolean }) {
  if (!filled) return <div role="status" className="rounded-[10px] bg-muted px-4 py-3 text-muted-foreground">{form.test === 'fell' && form.unit === 'percent' && Number(form.amount) > 100 ? 'Nothing can fall by more than 100%.' : 'Fill in the rest to see how often it would have told you.'}</div>
  if (fresh && problem) return <Notice tone="over">{problem}<button type="button" className="ml-2 font-semibold underline underline-offset-2" onClick={again}>Try again</button></Notice>
  if (!tried || !rule) return <div role="status" className="rounded-[10px] bg-muted px-4 py-3 text-muted-foreground">Looking at the last 90 days…</div>
  const { times, days, unknown, empty, unit, notes } = tried
  const name = `${FIGURES.find(([m]) => m === rule.metric)![1]}, ${rule.days === 1 ? 'each day' : `${rule.days} days to each day`}`
  const now = days.at(-1)?.holds
  const none = unknown === days.length
  return (
    <section aria-label="The last 90 days" aria-busy={!fresh} className={`space-y-3 rounded-[10px] border px-4 py-3 ${fresh ? '' : 'opacity-60'}`}>
      <p role="status">
        {none ? <b className="font-semibold">It can’t say yet. Some of the days it needs aren’t in.</b>
          : empty ? <b className="font-semibold">Nothing matches these filters.</b>
            : <b className="font-semibold">{times.length === 0 ? 'It wouldn’t have told you anything' : `It would have told you ${plural(times.length, 'time')}`} in the last 90 days.</b>}
        {now && opens && ' It holds now, so an alert opens once you save.'}
        {unknown > 0 && !none && ` ${plural(unknown, 'day')} can’t be judged, as figures are missing.`}
      </p>
      {!empty && !none && (
        <div>
          <p className="mb-2 text-[12.5px] text-muted-foreground">{name}</p>
          <AlertChart series={{ name, unit, points: days.map((d) => ({ day: d.day, value: d.now })) }} said={name} spans={times} line={changes(rule) ? null : rule.amount} height={100} />
        </div>
      )}
      {times.length > 0 && <p className="text-[12.5px] text-muted-foreground">{times.slice(-6).map((t) => daysName(t.first, t.last)).join('; ')}{times.length > 6 && `; and ${times.length - 6} before`}</p>}
      {notes.map((n) => <p key={n} className="text-[12.5px] text-muted-foreground">{n}</p>)}
    </section>
  )
}
