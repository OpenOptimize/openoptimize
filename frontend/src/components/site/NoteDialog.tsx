// A note on what changed: some days, and the whole site or some of its pages (decision 0170).
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Search, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { shortAddress } from '@/lib/sites'
import type { DayRange, Mark, NamedPage, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'

export const field = 'h-9 w-full min-w-0 rounded-lg border bg-background px-3 outline-none placeholder:text-muted-foreground focus:ring-2 focus:ring-ring max-sm:h-10'
/** The most the server gives at once. */
const NAMES_SHOWN = 20
export type Known = NamedPage & { id: string }
const known = (pages: NamedPage[]) => pages.filter((p): p is Known => p.id !== null)

type Props = { site: Site; note?: Mark; days: DayRange; pages?: Known[]; saved: () => void; close: () => void }

export function NoteDialog({ site, note, days, pages, saved, close }: Props) {
  const [text, setText] = useState(note?.title ?? '')
  const [start, setStart] = useState(days.start)
  const [end, setEnd] = useState(days.end)
  const [chosen, setChosen] = useState<Known[]>(pages ?? known(note?.pages ?? []))
  const [whole, setWhole] = useState(note ? note.whole_site : !pages)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [sure, setSure] = useState(false)
  const box = useRef<HTMLTextAreaElement>(null)
  // Where the person was, a chart included, to go back to.
  const [from] = useState(() => document.activeElement)
  const back = () => {
    if (from instanceof HTMLElement && from.isConnected) return from
    if (!(from instanceof SVGElement) || !from.isConnected) return true
    // The dialog can't go back to a chart by itself.
    requestAnimationFrame(() => from.focus())
    return false
  }
  const right = text.trim() !== '' && start !== '' && end !== '' && end >= start && (whole || chosen.length > 0)

  const send = async (work: () => Promise<unknown>) => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await work()
      saved()
      close()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!right) return
    const body = { text: text.trim(), start, end, pages: whole ? null : chosen.map((p) => p.id) }
    void send(() => (note ? api.put(`/sites/${site.id}/notes/${note.id}`, body) : api.post(`/sites/${site.id}/notes`, body)))
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent initialFocus={box} finalFocus={back} className="max-h-[calc(100dvh-2rem)] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[480px]">
        <form onSubmit={submit} className="contents">
          <DialogHeader>
            <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">{note ? 'Edit note' : 'Add note'}</DialogTitle>
            <DialogDescription className="sr-only">What changed, when, and on which pages</DialogDescription>
          </DialogHeader>
          <textarea aria-label="What changed" placeholder="What changed?" value={text} maxLength={500} rows={3} ref={box} disabled={busy} onChange={(e) => setText(e.target.value)} className={`${field} h-auto! resize-y py-2`} />
          <div className="grid grid-cols-2 gap-3">
            <label className="min-w-0 space-y-1"><span className="block text-[12.5px] text-muted-foreground">First day</span>
              <input type="date" required value={start} disabled={busy} className={field} onChange={(e) => {
                // One day stays one day when it moves.
                if (end === start || end < e.target.value) setEnd(e.target.value)
                setStart(e.target.value)
              }} /></label>
            <label className="min-w-0 space-y-1"><span className="block text-[12.5px] text-muted-foreground">Last day</span>
              <input type="date" required value={end} min={start} disabled={busy} className={field} onChange={(e) => setEnd(e.target.value)} /></label>
          </div>
          <div className="space-y-3">
            <span role="group" aria-label="About" className="seg">
              <button type="button" aria-pressed={whole} className="max-sm:h-9!" onClick={() => setWhole(true)}>Whole site</button>
              <button type="button" aria-pressed={!whole} className="max-sm:h-9!" onClick={() => setWhole(false)}>Some pages</button>
            </span>
            {!whole && <PagePicker site={site} chosen={chosen} set={setChosen} />}
          </div>
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            {note && <button type="button" className="btn justify-center max-sm:h-10 sm:mr-auto" disabled={busy} onClick={() => (sure ? void send(() => api.delete(`/sites/${site.id}/notes/${note.id}`)) : setSure(true))}>{sure ? 'Delete for good' : 'Delete'}</button>}
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={!right || busy}>Save</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Finds pages by title or address, and holds the ones chosen. */
export function PagePicker({ site, chosen, set }: { site: Site; chosen: Known[]; set: (pages: Known[]) => void }) {
  const [text, setText] = useState('')
  const [asked, setAsked] = useState('')
  const box = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const timer = window.setTimeout(() => setAsked(text.trim()), 200)
    return () => window.clearTimeout(timer)
  }, [text])
  const { data, error } = useLoad(() => api.get<Known[]>(`/sites/${site.id}/page-names?${new URLSearchParams({ q: asked })}`), [site.id, asked])
  const ids = new Set(chosen.map((p) => p.id))
  const offered = (data ?? []).filter((p) => !ids.has(p.id))
  const name = (p: Known) => p.title || shortAddress(p.address, site.home)
  return (
    <div className="space-y-2">
      {chosen.length > 0 && (
        <ul aria-label="Chosen pages" className="flex max-h-32 flex-wrap gap-1.5 overflow-y-auto">
          {chosen.map((p) => (
            <li key={p.id} title={p.address} className="flex h-7 max-w-full items-center gap-1 rounded-lg bg-muted pl-2.5 pr-1 max-sm:h-9">
              <span className="truncate">{name(p)}</span>
              <button type="button" aria-label={`Remove ${name(p)}`} className="grid size-5 flex-none place-items-center rounded-md text-muted-foreground hover:text-foreground max-sm:size-8" onClick={() => { set(chosen.filter((c) => c.id !== p.id)); box.current?.focus() }}><X aria-hidden className="size-3.5" /></button>
            </li>
          ))}
        </ul>
      )}
      <div className="overflow-hidden rounded-lg border">
        <label className="search flex h-9 items-center gap-2 px-3 text-muted-foreground max-sm:h-10">
          <Search aria-hidden className="size-3.5 flex-none" />
          <input ref={box} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') e.preventDefault() }} placeholder="Find pages by title or URL" aria-label="Find pages" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
        </label>
        <ul aria-label="Pages found" className="h-44 overflow-y-auto border-t p-1">
          {offered.map((p) => (
            <li key={p.id}><button type="button" className="block w-full rounded-md px-2 py-1.5 text-left hover:bg-accent" onClick={() => set([...chosen, p])}>
              <span className="block truncate">{name(p)}</span>
              {p.title && <span className="block truncate text-[12.5px] text-muted-foreground">{shortAddress(p.address, site.home)}</span>}
            </button></li>
          ))}
          {offered.length === 0 && <li className="px-2 py-1.5 text-muted-foreground">{error ? error.message : !data ? 'Loading…' : data.length >= NAMES_SHOWN ? 'Type more to find others' : 'No other pages match'}</li>}
        </ul>
      </div>
    </div>
  )
}
