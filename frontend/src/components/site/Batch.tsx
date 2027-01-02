// Starting on several pages at once: a brief for each, and someone to write them.
import { useState } from 'react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { usd } from '@/lib/format'
import { plural } from '@/lib/sites'
import type { OptimizeCost, Person } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Pick, primary } from './bits'

/**
 * `body` says which, `cost` and `start` are where to ask. `page` is false for ideas, which have none
 * yet. With `writers`, the briefs are given to one of them, those the pages have already included.
 */
export function BatchDialog({ body, cost, start: to, page = true, writers, close, started }: { body: object; cost: string; start: string; page?: boolean; writers?: Person[]; close: () => void; started: () => void }) {
  const { data, error, reload } = useLoad(() => api.post<OptimizeCost>(cost, body), [cost])
  const thing = page ? 'page' : 'idea'
  const [writer, setWriter] = useState(writers?.[0]?.id ?? '')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const start = async () => {
    if (!data || busy) return
    setBusy(true)
    setProblem('')
    try {
      await api.post(to, { ...body, agreed: data.cost, ...(writers && { writer }) })
      started()
      close()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Couldn’t start those briefs. Try again.')
      setBusy(false)
      void reload()
    }
  }
  const given = data ? data.to_build + (writers ? data.have_brief : 0) : 0
  const title = !data ? (writers ? 'Assign pages' : 'Build briefs')
    : !given ? (data.without_keyword ? 'Add a target keyword first' : `These ${thing}s have briefs already`)
      : writers ? `Assign ${plural(given, 'page')}?` : `Build ${plural(given, 'brief')}?`
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[400px]">
        <DialogHeader>
          <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">{title}</DialogTitle>
          <DialogDescription render={<div />} className="space-y-1 text-[13.5px]">
            {!data && !error && <p>Calculating the cost…</p>}
            {data && data.to_build > 0 && <p>{writers && `Builds ${plural(data.to_build, 'brief')}. `}Up to {usd(data.cost)}.{page && ' Your live pages won’t change.'}</p>}
            {data && given > 0 && !!data.without_keyword && <p>{plural(data.without_keyword, 'page')} without a target keyword will be skipped.</p>}
            {data && given > 0 && !writers && data.have_brief > 0 && <p>{plural(data.have_brief, thing)} with a brief already will be skipped.</p>}
          </DialogDescription>
        </DialogHeader>
        {writers && given > 0 && <Pick label="Writer" value={writer} set={setWriter} options={writers.map((w) => [w.id, w.name || w.email])} />}
        {(problem || error) && <Notice tone="over">{problem || error!.message}</Notice>}
        <DialogFooter>
          {data && !given ? <button className={primary} onClick={close}>OK</button> : (
            <>
              <button className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
              <button className={primary} disabled={!data || busy} onClick={() => void start()}>{busy ? 'Starting…' : writers ? 'Assign' : 'Build briefs'}</button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
