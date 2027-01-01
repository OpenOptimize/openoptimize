// Saying that a site moved: which site took over, and when (docs/decisions/0224).
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import type { Site, SiteMove } from '@/lib/types'
import { Pick, primary } from './bits'

/** Today by this person's own clock. */
const today = () => {
  const now = new Date()
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
}

export function MoveSite({ site, sites, onClose }: { site: Site; sites: Site[]; onClose: () => void }) {
  const go = useNavigate()
  const [to, setTo] = useState('')
  const [day, setDay] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    setError('')
    try {
      const { id } = await api.post<SiteMove>('/site-moves', { old: site.id, new: to, moved_on: day })
      void go(`/moves/${id}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That didn’t save')
      setBusy(false)
    }
  }
  const others = sites.filter((s) => s.id !== site.id).sort((a, b) => a.name.localeCompare(b.name))
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">{site.name} moved</DialogTitle>
          <DialogDescription className="text-[13.5px]">See both sites on one chart, and which pages haven’t come across.</DialogDescription>
        </DialogHeader>
        <form className="grid min-w-0 gap-4" onSubmit={(e) => { e.preventDefault(); void save() }}>
          <div className="grid gap-1.5"><span className="font-medium" aria-hidden>New site</span><Pick label="New site" value={to} set={setTo} options={[['', 'Choose a site'], ...others.map((s): [string, string] => [s.id, s.name])]} /></div>
          <label className="grid gap-1.5"><span className="font-medium">Day it moved</span><Input type="date" required max={today()} value={day} onChange={(e) => setDay(e.target.value)} className="h-9" /></label>
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            <button type="button" className="btn justify-center max-sm:h-10!" disabled={busy} onClick={onClose}>Cancel</button>
            <button className={primary} disabled={busy || !to || !day}>Save</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
