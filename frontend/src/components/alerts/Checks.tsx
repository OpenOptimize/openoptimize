// Which checks are on for a site, and their limits.
import { useEffect, useState, type FormEvent } from 'react'
import { useLocation } from 'react-router'
import { Notice } from '@/components/Head'
import { Blank, primary } from '@/components/site/bits'
import { Input } from '@/components/ui/input'
import { loadCounts } from '@/lib/alerts'
import { api, ApiError } from '@/lib/api'
import type { AlertCheck, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { OwnAlerts } from './Own'
import { Places } from './Places'

export function Checks({ site }: { site: Site }) {
  const { data, error, reload, change } = useLoad(() => api.get<AlertCheck[]>(`/sites/${site.id}/alerts/checks`), [site.id])
  const { hash } = useLocation()
  const ready = !!data
  // From an alert, straight to the check that found it.
  useEffect(() => {
    if (ready && hash) document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'center' })
  }, [ready, hash])
  if (!data) return error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank> : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
  const sources = [...new Set(data.map((c) => c.source))]
  return (
    <div className="min-h-0 flex-1 overflow-auto px-6 pb-8 max-sm:px-4">
      <div className="max-w-[760px] space-y-7">
        <Places site={site} />
        <OwnAlerts site={site} />
        {sources.map((source) => (
          <section key={source}>
            <h2 className="mb-2.5 font-semibold">{source}</h2>
            <div className="box divide-y">
              {data.filter((c) => c.source === source).map((c) => <CheckRow key={c.name} site={site} check={c} marked={hash === `#${c.name}`} saved={(next) => change((list) => list.map((old) => (old.name === next.name ? next : old)))} />)}
            </div>
          </section>
        ))}
      </div>
    </div>
  )
}

const typed = (check: AlertCheck) => Object.fromEntries(check.limits.map((l) => [l.name, String(l.value)]))

function CheckRow({ site, check, marked, saved }: { site: Site; check: AlertCheck; marked: boolean; saved: (next: AlertCheck) => void }) {
  const [limits, setLimits] = useState(() => typed(check))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const send = async (on: boolean, next: Record<string, string>, keep = false) => {
    setBusy(true)
    setProblem('')
    try {
      const said = await api.put<AlertCheck>(`/sites/${site.id}/alerts/checks/${check.name}`, { on, limits: Object.fromEntries(Object.entries(next).map(([k, v]) => [k, Number(v)])) })
      saved(said)
      if (!keep) setLimits(typed(said))
      void loadCounts()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  const changed = check.limits.some((l) => limits[l.name] !== String(l.value))
  const unusual = check.limits.some((l) => l.value !== l.usual)
  const title = `check-${check.name}`
  return (
    <form id={check.name} onSubmit={(e: FormEvent) => { e.preventDefault(); void send(check.on, limits) }} className={`space-y-3 px-4 py-3.5 ${marked ? 'bg-muted' : ''}`}>
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <h3 id={title} className="font-medium">{check.title}</h3>
          <p className="mt-0.5 text-[12.5px] text-muted-foreground">{check.about}</p>
          {check.unsure && <p className="mt-1 text-[12.5px]"><span className="font-medium">Waiting.</span> {check.unsure}</p>}
        </div>
        {/* What was typed but not saved stays typed: the switch sends only what is stored. */}
        <button type="button" role="switch" aria-checked={check.on} aria-labelledby={title} disabled={busy} className="toggle mt-0.5" onClick={() => void send(!check.on, typed(check), true)} />
      </div>
      {check.on && check.limits.length > 0 && (
        <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
          {check.limits.map((l) => (
            <label key={l.name} className="flex items-center gap-2.5 text-[12.5px] max-sm:w-full max-sm:justify-between">
              {l.title}
              <Input type="number" inputMode="decimal" required min={l.least ?? undefined} max={l.most ?? undefined} step={l.whole ? 1 : 'any'} value={limits[l.name]} disabled={busy} onChange={(e) => setLimits({ ...limits, [l.name]: e.target.value })} className="h-8 w-20 flex-none max-sm:h-10 max-sm:w-24" />
            </label>
          ))}
          {changed && <button className={primary} disabled={busy}>Save</button>}
          {!changed && unusual && <button type="button" className="btn max-sm:h-10" disabled={busy} onClick={() => void send(check.on, Object.fromEntries(check.limits.map((l) => [l.name, String(l.usual)])))}>Use the usual limits</button>}
        </div>
      )}
      {problem && <Notice tone="over">{problem}</Notice>}
    </form>
  )
}
