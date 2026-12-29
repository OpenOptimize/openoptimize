// The next step for a page: go on with the brief it has, or make one.
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Notice } from '@/components/Head'
import { api, ApiError } from '@/lib/api'
import { useCan } from '@/lib/session'
import type { BriefFull, Site, SitePageDetail, SitePageRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'

export const titleOf = (row: SitePageRow, address: string) => row.title || address

export function NextStep({ row, title, onOptimise, wide = false }: { row: SitePageRow; title: string; onOptimise: () => void; wide?: boolean }) {
  const can = useCan()
  const look = wide ? primary : 'btn max-sm:h-10'
  if (row.brief) return <Link to={`/briefs/${row.brief}`} className={look} aria-label={`Continue ${title}`}>Continue</Link>
  if (!can('change')) return null
  return <button type="button" className={look} aria-label={`Optimise ${title}`} onClick={onOptimise}>Optimise</button>
}

export function OptimiseDialog({ site, row, title, cost, close }: { site: Site; row: SitePageRow; title: string; cost: number; close: () => void }) {
  const navigate = useNavigate()
  // The query it gets the most clicks from is a start, and theirs to change.
  const { data, loading } = useLoad(() => (row.now?.impressions ? api.get<SitePageDetail>(`/sites/${site.id}/pages/${row.id}`) : Promise.resolve(null)), [site.id, row.id])
  const [typed, setTyped] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const keyword = typed ?? data?.searches[0]?.query ?? ''
  const market = site.markets.find((m) => m.is_primary) ?? site.markets[0]

  const build = async (e: FormEvent) => {
    e.preventDefault()
    if (!keyword.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const brief = await api.post<BriefFull>('/briefs', { keyword: keyword.trim(), ...(market && { country: market.country, language: market.language }), site: site.id, page: row.id })
      navigate(`/briefs/${brief.id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[460px]">
        <form onSubmit={(e) => void build(e)} className="contents">
          <DialogHeader>
            <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">Optimise this page</DialogTitle>
            <DialogDescription className="wrap-anywhere">{title}</DialogDescription>
          </DialogHeader>
          <label className="grid gap-1.5">
            <span className="font-medium">Keyword to rank for</span>
            <input value={keyword} onChange={(e) => setTyped(e.target.value)} autoFocus maxLength={120} disabled={busy} placeholder={loading ? 'Loading…' : undefined} className="h-9 w-full rounded-lg border bg-background px-3 outline-none placeholder:text-muted-foreground focus:ring-2 focus:ring-ring max-sm:h-10" />
          </label>
          <p className="text-muted-foreground">Up to US${cost.toFixed(2)}. Your live page won’t change.</p>
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={!keyword.trim() || busy}>{busy ? 'Building…' : 'Build brief'}</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
