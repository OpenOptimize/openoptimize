// Search Console and Google Analytics history that no site uses any more: keeping it, finding it
// again and deleting it on purpose (decisions 0086 and 0142). What is deleted here can be gone from
// everywhere: Google keeps 16 months of Search Console, and Analytics until its property is deleted.
import { useState } from 'react'
import { Trash2 } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import type { GoogleProduct, SearchHistory } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

type Kept = SearchHistory & { id: string; name: string; deleting: boolean; number?: string }

/** Two Analytics properties can have one name, so each says its number. A Search Console property's name is its address. */
const numbered = (h: { number?: string }) => (h.number ? `Property ${h.number} · ` : '')

const PRODUCTS: Record<GoogleProduct, { name: string; path: string; opens: string; lost: string }> = {
  search_console: {
    name: 'Search Console', path: '/search-console/kept', opens: 'Search Console',
    lost: 'Google only keeps the last 16 months, so days older than that can never be recovered, from Google or from us.',
  },
  analytics: {
    name: 'Google Analytics', path: '/analytics/kept', opens: 'Analytics',
    lost: 'Importing it again can take days, and works only while the property still exists at Google and an account here can read it.',
  },
}

const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
/** `480 days, from 23 Aug 2025 to 20 Dec 2026`. */
export const span = (h: SearchHistory) => (h.days === 1 ? `1 day, ${day(h.first)}` : `${h.days.toLocaleString('en-AU')} days, from ${day(h.first)} to ${day(h.last)}`)

/** Whether to keep what was imported, asked before a property or its last site goes. Keeping it is what happens unless someone says otherwise. */
export function KeepOrDelete({ product, histories, erase, onChange, disabled }: {
  product: GoogleProduct
  histories: { id: string; name: string; number?: string; history: SearchHistory }[]
  erase: boolean
  onChange: (erase: boolean) => void
  disabled: boolean
}) {
  return (
    <fieldset className="box px-3 py-2.5" disabled={disabled}>
      <legend className="sr-only">{PRODUCTS[product].name} history</legend>
      <p>No other site uses {histories.map((h) => h.name).join(' or ')}. What should happen to what was imported?</p>
      <ul className="mt-1 text-[12.5px] text-muted-foreground">
        {histories.map((h) => <li key={h.id} className="wrap-anywhere">{h.name}: {numbered(h)}{span(h.history)}</li>)}
      </ul>
      <label className="mt-2 flex items-start gap-2.5">
        <input type="radio" name={`${product}-history`} className="mt-0.5 size-4 flex-none accent-(--brand)" checked={!erase} onChange={() => onChange(false)} />
        <span>Stop importing, keep the history<span className="block text-[12.5px] text-muted-foreground">It stays under Kept {PRODUCTS[product].name} history, and any site can use it again.</span></span>
      </label>
      <label className="mt-2 flex items-start gap-2.5">
        <input type="radio" name={`${product}-history`} className="mt-0.5 size-4 flex-none accent-(--brand)" checked={erase} onChange={() => onChange(true)} />
        <span>Delete the history<span className="block text-[12.5px] text-muted-foreground">You are asked to confirm next.</span></span>
      </label>
    </fieldset>
  )
}

/** The last step before a property's history is deleted for good. Everything it names comes from the server, which refuses if any of it has changed. */
export function EraseHistory({ product, id, onClose }: { product: GoogleProduct; id: string; onClose: () => void }) {
  const { data, error } = useLoad(() => api.get<Kept[]>(PRODUCTS[product].path), [id])
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  // What the person is shown stays as it was, so what they confirm is what they read.
  const [shown, setShown] = useState<Kept | null>(null)
  const found = data?.find((k) => k.id === id)
  if (found && !shown) setShown(found)
  const erase = async () => {
    if (!shown) return
    setBusy(true)
    setProblem('')
    try {
      await api.post(`${PRODUCTS[product].path}/${id}/delete`, { name: typed, days: shown.days, first: shown.first, last: shown.last, parts: shown.parts })
      onClose()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Delete this history for good?</DialogTitle>
          <DialogDescription className="text-[13.5px] wrap-anywhere">
            {shown ? `Everything imported from ${PRODUCTS[product].name} for ${shown.name}.` : `Everything imported from ${PRODUCTS[product].name} for this property.`}
          </DialogDescription>
        </DialogHeader>
        {error && <Notice tone="over">{error.message}</Notice>}
        {data && !shown && <p className="text-muted-foreground">There is nothing left to delete, or a site uses it again.</p>}
        {shown && (
          <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void erase() }}>
            <Notice tone="over">
              <p className="wrap-anywhere"><strong className="font-semibold">{shown.name}</strong>: {numbered(shown)}{span(shown)}.</p>
              <p className="mt-1.5"><strong className="font-semibold">This can’t be undone.</strong> {PRODUCTS[product].lost} It is deleted as soon as you confirm.</p>
            </Notice>
            <label className="flex flex-col gap-1.5">
              <span className="wrap-anywhere">Type <strong className="font-semibold">{shown.name}</strong> to confirm</span>
              <Input value={typed} onChange={(e) => setTyped(e.target.value)} disabled={busy} autoComplete="off" autoCapitalize="none" spellCheck={false} className="h-9 font-mono text-[12.5px]" />
            </label>
            {problem && <Notice tone="over">{problem}</Notice>}
            <div className="flex flex-wrap justify-end gap-2">
              <button type="button" className="btn" disabled={busy} onClick={onClose}>Keep it</button>
              <button type="submit" className={danger} disabled={busy || typed.trim() !== shown.name}>
                <Trash2 className="size-3.5" /> {busy ? 'Deleting…' : 'Delete for good'}
              </button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** Below the list of sites, while there is any. */
export function KeptHistory({ product, rows, onErase }: { product: GoogleProduct; rows: Kept[]; onErase: (id: string) => void }) {
  if (rows.length === 0) return null
  return (
    <section aria-label={`Kept ${PRODUCTS[product].name} history`} className="mt-6">
      <h2 className="text-[15px] font-semibold">Kept {PRODUCTS[product].name} history</h2>
      <p className="mt-0.5 text-muted-foreground">
        No site uses these properties, so nothing new is imported. To use one again, open {PRODUCTS[product].opens} on a site and choose it.
      </p>
      <div className="box mt-3 divide-y">
        {rows.map((k) => (
          <div key={k.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
            <div className="min-w-0">
              <div className="font-medium wrap-anywhere">{k.name}</div>
              <p className="text-[12.5px] text-muted-foreground">{numbered(k)}{k.deleting ? 'Being deleted…' : span(k)}</p>
            </div>
            {!k.deleting && (
              <button type="button" className="btn flex items-center gap-1.5" onClick={() => onErase(k.id)} aria-label={`Delete the history of ${k.name}${k.number ? `, property ${k.number}` : ''}`}>
                <Trash2 className="size-3.5" /> Delete
              </button>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}
