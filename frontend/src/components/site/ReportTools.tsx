// What stands above a report: its settings, how it was worked out, and keeping it under a name.
import { useState, type FormEvent, type ReactNode } from 'react'
import { Bookmark, ChevronDown, CircleQuestionMark, SlidersHorizontal } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api, ApiError } from '@/lib/api'
import type { ReportAnswer, ReportSetting, SavedReport, SettingValue } from '@/lib/types'
import { Pick, primary } from './bits'

export const field = 'h-8 w-full rounded-lg border bg-background px-2.5 tabular-nums outline-none focus:ring-2 focus:ring-ring max-sm:h-10'

export function Opens({ label, icon, note, children }: { label: string; icon: ReactNode; note?: string; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button type="button" className="btn max-sm:h-10!" />}>
        {icon}{label}{note && <span className="font-normal text-muted-foreground">{note}</span>}<ChevronDown aria-hidden className="size-3.5 text-muted-foreground" />
      </PopoverTrigger>
      <PopoverContent align="start" aria-label={label} className="w-[min(320px,calc(100vw-32px))] gap-3 p-4 text-[13.5px]">{children(() => setOpen(false))}</PopoverContent>
    </Popover>
  )
}

export function ReportSettings({ offered, settings, set }: { offered: ReportSetting[]; settings: Record<string, SettingValue>; set: (next: Record<string, SettingValue>) => void }) {
  if (offered.length === 0) return null
  const own = offered.filter((s) => settings[s.name] !== s.default).length
  return (
    <Opens label="Settings" icon={<SlidersHorizontal aria-hidden className="size-3.5" />} note={own ? `${own} changed` : undefined}>
      {(close) => <Form offered={offered} settings={settings} set={(next) => { set(next); close() }} />}
    </Opens>
  )
}

function Form({ offered, settings, set }: { offered: ReportSetting[]; settings: Record<string, SettingValue>; set: (next: Record<string, SettingValue>) => void }) {
  // As typed, as half a number isn't one yet.
  const [typed, setTyped] = useState<Record<string, string>>(() => Object.fromEntries(offered.map((s) => [s.name, String(settings[s.name] ?? s.default)])))
  const put = (name: string, value: string) => setTyped((old) => ({ ...old, [name]: value }))
  const save = (e: FormEvent) => {
    e.preventDefault()
    set(Object.fromEntries(offered.map((s) => [s.name, s.kind === 'number' ? Number(typed[s.name]) : typed[s.name]!])))
  }
  return (
    <form onSubmit={save} className="space-y-3">
      {offered.map((s) => (
        <div key={s.name}>
          <label className="grid grid-cols-[1fr_112px] items-center gap-3">
            <span>{s.label}</span>
            {s.kind === 'choice' ? <Pick label={s.label} value={typed[s.name]!} set={(v) => put(s.name, v)} options={s.options} />
              : <input type="number" required value={typed[s.name]} min={s.least ?? undefined} max={s.most ?? undefined} step={s.whole ? 1 : 'any'} onChange={(e) => put(s.name, e.target.value)} className={field} aria-describedby={s.help ? `help-${s.name}` : undefined} />}
          </label>
          {s.help && <p id={`help-${s.name}`} className="mt-1 text-[12.5px] text-muted-foreground">{s.help}</p>}
        </div>
      ))}
      <div className="flex justify-end gap-2 pt-1">
        <button type="button" className="btn max-sm:h-10!" onClick={() => set(Object.fromEntries(offered.map((s) => [s.name, s.default])))}>Reset</button>
        <button className={primary}>Apply</button>
      </div>
    </form>
  )
}

export function HowWorked({ how, leftOut }: { how: string[]; leftOut: string[] }) {
  return (
    <Opens label="How it’s calculated" icon={<CircleQuestionMark aria-hidden className="size-3.5" />}>
      {() => (
        <>
          <ul className="space-y-2">{how.map((line) => <li key={line}>{line}</li>)}</ul>
          {leftOut.length > 0 && <div><h3 className="mb-1 font-medium">What it leaves out</h3><ul className="space-y-2 text-muted-foreground">{leftOut.map((line) => <li key={line}>{line}</li>)}</ul></div>}
        </>
      )}
    </Opens>
  )
}

type Saving = { site: string; answer: ReportAnswer; /** False while the answer is for something else than what is asked now. */ fresh: boolean; saved: SavedReport | null; done: (saved: SavedReport) => void; gone: () => void }

/** `saved` is the one that is open, if it is one. */
export function SaveReport({ site, answer, fresh, saved, done, gone }: Saving) {
  const same = !!saved && saved.range === (answer.search?.range || '28') && answer.report.settings.every((s) => saved.settings[s.name] === answer.settings[s.name])
  return (
    <Opens label={saved ? 'Saved' : 'Save'} note={saved && fresh && !same ? 'changed since' : undefined} icon={<Bookmark aria-hidden className={`size-3.5 ${saved ? 'fill-current' : ''}`} />}>
      {(close) => <SaveForm key={saved?.id} site={site} answer={answer} fresh={fresh} saved={saved} done={(s) => { close(); done(s) }} gone={() => { close(); gone() }} />}
    </Opens>
  )
}

function SaveForm({ site, answer, fresh, saved, done, gone }: Saving) {
  const [name, setName] = useState(saved?.name ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await work()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  const body = { name: name.trim(), settings: answer.settings, range: answer.search?.range || '28' }
  const add = () => run(async () => done(await api.post<SavedReport>(`/sites/${site}/saved-reports`, { ...body, report: answer.report.key })))
  const change = () => run(async () => done(await api.put<SavedReport>(`/sites/${site}/saved-reports/${saved!.id}`, body)))
  const remove = () => run(async () => { await api.delete(`/sites/${site}/saved-reports/${saved!.id}`); gone() })
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (body.name && !busy && fresh) void (saved ? change() : add()) }}>
      <label className="grid gap-1.5"><span className="font-medium">Name</span><input value={name} onChange={(e) => setName(e.target.value)} autoFocus maxLength={80} disabled={busy} className={field} /></label>
      <p className="text-[12.5px] text-muted-foreground">Saves these settings and dates for everyone in the workspace who can see reports.</p>
      {error && <Notice tone="over">{error}</Notice>}
      <div className="flex flex-wrap justify-end gap-2">
        {saved && <button type="button" className="btn mr-auto max-sm:h-10!" disabled={busy} onClick={() => void remove()}>Delete</button>}
        {saved && <button type="button" className="btn max-sm:h-10!" disabled={busy || !fresh || !body.name || body.name === saved.name} onClick={() => void add()}>Save as new</button>}
        <button className={primary} disabled={busy || !fresh || !body.name}>Save</button>
      </div>
    </form>
  )
}
