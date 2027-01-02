// The next step for a page: go on with the brief it has, or make one.
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Notice } from '@/components/Head'
import { api, ApiError } from '@/lib/api'
import { usd } from '@/lib/format'
import { useCan } from '@/lib/session'
import type { BriefFull, Site, SitePageRow } from '@/lib/types'
import { primary } from './bits'

export const titleOf = (row: SitePageRow, address: string) => row.title || address

export function NextStep({ row, title, onOptimize, wide = false }: { row: SitePageRow; title: string; onOptimize: () => void; wide?: boolean }) {
  const can = useCan()
  const look = wide ? primary : 'btn max-sm:h-10'
  if (row.brief) return <Link to={`/briefs/${row.brief}`} className={look} aria-label={`Continue ${title}`}>Continue</Link>
  if (!can('change')) return null
  return <button type="button" className={look} aria-label={`Optimize ${title}`} onClick={onOptimize}>Optimize</button>
}

export function OptimizeDialog({ site, row, title, cost, paid, close }: { site: Site; row: SitePageRow; title: string; cost: number; paid: number; close: () => void }) {
  const navigate = useNavigate()
  const [keyword, setKeyword] = useState(row.keyword)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const most = row.paid && keyword.trim().toLowerCase() === row.keyword.toLowerCase() ? paid : cost
  const market = site.markets.find((m) => m.is_primary) ?? site.markets[0]

  const build = async (e: FormEvent) => {
    e.preventDefault()
    if (!keyword.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const brief = await api.post<BriefFull>('/briefs', { keyword: keyword.trim(), ...(market && { country: market.country, language: market.language }), site: site.id, page: row.id })
      // A brief's keyword is its page's, unless a person chose another: this is the newer choice.
      if (row.keyword_source === 'chosen' && keyword.trim() !== row.keyword) {
        await api.put(`/sites/${site.id}/pages/${row.id}/keyword`, { keyword: keyword.trim() }).catch(() => undefined)
      }
      navigate(`/briefs/${brief.id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Couldn’t start the brief. Try again.')
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[460px]">
        <form onSubmit={(e) => void build(e)} className="contents">
          <DialogHeader>
            <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">Optimize this page</DialogTitle>
            <DialogDescription className="wrap-anywhere">{title}</DialogDescription>
          </DialogHeader>
          <label className="grid gap-1.5">
            <span className="font-medium">Target keyword</span>
            <input value={keyword} onChange={(e) => setKeyword(e.target.value)} autoFocus maxLength={120} disabled={busy} className="h-9 w-full rounded-lg border bg-background px-3 outline-none focus:ring-2 focus:ring-ring max-sm:h-10" />
          </label>
          <p className="text-muted-foreground">Up to {usd(most)}. Your live page won’t change.</p>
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
