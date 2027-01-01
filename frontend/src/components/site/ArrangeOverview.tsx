// Choose which boxes a site's Overview shows, and their order. One person's own, for every site.
import { useState } from 'react'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { BOXES, moveBox, same, USUAL, type Arranged } from '@/lib/overview-boxes'
import type { OverviewLayout } from '@/lib/types'
import { primary } from './bits'

export function ArrangeOverview({ boxes, onClose, onSaved }: { boxes: Arranged[]; onClose: () => void; onSaved: (layout: OverviewLayout) => void }) {
  const [now, setNow] = useState(boxes)
  const [said, setSaid] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const title = (box: Arranged) => BOXES.find((b) => b.name === box.name)!
  const move = (n: number, by: -1 | 1) => {
    if (n + by < 0 || n + by >= now.length) return
    setNow(moveBox(now, n, by))
    setSaid(`${title(now[n]!).title} is now ${n + by + 1} of ${now.length}`)
  }
  const save = async () => {
    setBusy(true)
    setError('')
    try {
      // As it usually is, nothing is kept, so a better usual one reaches this person too.
      onSaved(await api.put<OverviewLayout>('/overview-layout', { boxes: same(now, USUAL) ? [] : now }))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That didn’t save')
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] *:min-w-0 sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Customize Overview</DialogTitle>
          <DialogDescription className="text-[13.5px]">For you only, on every site.</DialogDescription>
        </DialogHeader>
        {/* Never `disabled`: a box moved to the end would drop the keyboard's place. */}
        <ul className="divide-y rounded-lg border">
          {now.map((box, n) => {
            const { title: name, about } = title(box)
            return (
              <li key={box.name} className="flex items-center gap-1 py-1 pl-3 pr-1">
                <label className="flex min-h-9 min-w-0 flex-1 items-center gap-2.5 max-sm:min-h-10">
                  <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={box.shown} onChange={() => setNow(now.map((b) => (b === box ? { ...b, shown: !b.shown } : b)))} />
                  <span className="min-w-0"><span className="block truncate font-medium">{name}</span>{about && <span className="block truncate text-[12.5px] text-muted-foreground">{about}</span>}</span>
                </label>
                <button type="button" className="tool tool-touch flex-none aria-disabled:opacity-30" aria-label={`Move ${name} up`} title="Move up" aria-disabled={n === 0} onClick={() => move(n, -1)}><ArrowUp aria-hidden className="size-4" /></button>
                <button type="button" className="tool tool-touch flex-none aria-disabled:opacity-30" aria-label={`Move ${name} down`} title="Move down" aria-disabled={n === now.length - 1} onClick={() => move(n, 1)}><ArrowDown aria-hidden className="size-4" /></button>
              </li>
            )
          })}
        </ul>
        <span className="sr-only" aria-live="polite">{said}</span>
        {error && <Notice tone="over">{error}</Notice>}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <button type="button" className="btn mr-auto" disabled={busy || same(now, USUAL)} onClick={() => setNow(USUAL)}>Reset</button>
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={primary} disabled={busy} onClick={() => void save()}>Save</button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
