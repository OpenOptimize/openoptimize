// Content scores of the live pages: how one looks, asking for them, and how a run is going.
import { useState } from 'react'
import { Gauge } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { usd } from '@/lib/format'
import { useCan } from '@/lib/session'
import { count, plural } from '@/lib/sites'
import type { ScoringCost, ScoringRun, Site, SitePageRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'

const GOOD = 80
const said = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')

/** `ask` scores this page alone. It's offered where there's no score, or one that no longer counts. */
export function Score({ row, title = '', dated = false, ask, busy = false }: { row: SitePageRow; title?: string; dated?: boolean; ask?: () => void; busy?: boolean }) {
  const say = row.score === null && !row.score_error ? 'Score page' : 'Score again'
  const button = ask && (row.score === null || row.score_old) && (
    <button type="button" className="tool tool-touch -my-1 flex-none" title={say} aria-label={`${say}: ${title}`} disabled={busy} onClick={ask}><Gauge aria-hidden className="size-4" /></button>
  )
  if (row.score === null) return (
    <span className="flex items-center gap-1.5">
      {row.score_error ? <span className="text-over" title={row.score_error}>Couldn’t score</span>
        : ask ? <span className="w-6 text-muted-foreground"><span aria-hidden>–</span><span className="sr-only">Not scored</span></span>
          : <span className="text-muted-foreground">Not scored</span>}
      {button}
    </span>
  )
  const on = row.score_at && new Date(row.score_at).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })
  return (
    <span className="block whitespace-nowrap" title={on ? `Scored ${on}` : undefined}>
      <span className={`flex items-center gap-3 ${row.score_old ? 'opacity-55' : ''}`}>
        <span className="w-6 font-semibold tabular-nums">{row.score}</span>
        <span aria-hidden className="relative h-1.5 w-16 flex-none rounded-full bg-track">
          <span className={`absolute inset-y-0 left-0 rounded-full ${row.score >= GOOD ? 'bg-good' : 'bg-foreground'}`} style={{ width: `${row.score}%` }} />
          <span className="absolute -top-1 h-3.5 w-0.5 rounded-full bg-muted-foreground" style={{ left: `${GOOD}%` }} />
        </span>
      </span>
      {row.score_old && <span className="flex items-center gap-1.5 text-[12px] text-over">Keyword changed{button}</span>}
      {dated && on && <span className="block text-[12.5px] text-muted-foreground">Scored {on}</span>}
    </span>
  )
}

/** Says the cost, and spends nothing until it is agreed to. `pages` is null for every one not scored yet. */
export function ScoreDialog({ site, pages, pick, close, started }: { site: Site; pages: string[] | null; /** Opens the one page's keyword, for a page that needs it first. */ pick?: () => void; close: () => void; started: () => void }) {
  const body = pages ? { pages } : {}
  const { data, error, reload } = useLoad(() => api.post<ScoringCost>(`/sites/${site.id}/scores/cost`, body), [site.id])
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const start = async () => {
    if (!data || busy) return
    setBusy(true)
    setProblem('')
    try {
      await api.post<ScoringRun>(`/sites/${site.id}/scores`, { ...body, agreed: data.cost })
      started()
      close()
    } catch (e) {
      setProblem(said(e))
      setBusy(false)
      void reload()
    }
  }
  const title = !data ? 'Score pages' : data.pages ? `Score ${plural(data.pages, 'page')}?` : data.without_keyword ? 'Add a target keyword first' : 'Every page is scored'
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[400px]">
        <DialogHeader>
          <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">{title}</DialogTitle>
          <DialogDescription render={<div />} className="space-y-1 text-[13.5px]">
            {!data && !error && <p>Calculating the cost…</p>}
            {data && data.pages > 0 && <p>Up to {usd(data.cost)}.</p>}
            {data && data.pages > 0 && data.without_keyword > 0 && <p>{plural(data.without_keyword, 'page')} without a target keyword will be skipped.</p>}
            {data && !data.pages && data.without_keyword > 0 && <p>Scores need a target keyword. Add one first.</p>}
          </DialogDescription>
        </DialogHeader>
        {(problem || error) && <Notice tone="over">{problem || error!.message}</Notice>}
        <DialogFooter>
          {data && !data.pages && data.without_keyword > 0 && pick ? (
            <>
              <button className="btn justify-center max-sm:h-10" onClick={close}>Cancel</button>
              <button className={primary} onClick={() => { close(); pick() }}>Add keyword</button>
            </>
          ) : data && !data.pages ? <button className={primary} onClick={close}>Done</button> : (
            <>
              <button className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
              <button className={primary} disabled={!data || busy} onClick={() => void start()}>Score</button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** How the run is going. Once it has ended well the scores say so themselves. */
export function ScoreStatus({ site, run, changed }: { site: Site; run: ScoringRun; changed: () => void }) {
  const can = useCan()
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const stop = async () => {
    setBusy(true)
    setProblem('')
    try {
      await api.post(`/sites/${site.id}/scores/stop`, {})
      changed()
    } catch (e) {
      setProblem(said(e))
    }
    setBusy(false)
  }
  if (run.state === 'failed') return <Notice tone="over">Scoring stopped at {count(run.done)} of {plural(run.total, 'page')}. {run.error}</Notice>
  if (run.state !== 'queued' && run.state !== 'running') return null
  return (
    <div className="flex items-center gap-4">
      <div role="status" className="min-w-0 flex-1">
        <div className="flex justify-between gap-2">
          <span className="font-medium">Scoring pages</span>
          <span className="tabular-nums text-muted-foreground">{count(run.done)} of {count(run.total)}</span>
        </div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-track" role="progressbar" aria-label="Scoring" aria-valuemin={0} aria-valuemax={run.total || 1} aria-valuenow={run.done}>
          <div className="h-full rounded-full bg-foreground" style={{ width: `${(100 * run.done) / (run.total || 1)}%` }} />
        </div>
        {problem && <p className="mt-1 text-over">{problem}</p>}
      </div>
      {can('change') && <button className="btn flex-none max-sm:h-10" disabled={busy} onClick={() => void stop()}>Stop</button>}
    </div>
  )
}
