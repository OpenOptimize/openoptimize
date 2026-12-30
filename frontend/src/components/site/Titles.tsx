// The titles of a site's pages: bringing them in, and whether the lists show them.
import { useEffect, useRef, useState } from 'react'
import { Notice } from '@/components/Head'
import { api, ApiError, askOverBudget, OverBudget, overBudget } from '@/lib/api'
import { usd } from '@/lib/format'
import { useCan } from '@/lib/session'
import { count, loadSites } from '@/lib/sites'
import type { Site } from '@/lib/types'
import { TurnedAway } from './TurnedAway'

const KEPT = 'openoptimize.page-titles'

/** Whether the lists show titles or only addresses. This browser remembers. */
export function useTitles(): [boolean, () => void] {
  const [on, setOn] = useState(() => {
    try {
      return localStorage.getItem(KEPT) !== 'off'
    } catch {
      return true
    }
  })
  return [on, () => {
    setOn(!on)
    try {
      localStorage.setItem(KEPT, on ? 'off' : 'on')
    } catch {
      // Not kept for next time. It still holds until the page is left.
    }
  }]
}

export const TitlesToggle = ({ on, flip }: { on: boolean; flip: () => void }) => (
  <button type="button" aria-pressed={on} className={`btn ${on ? 'bg-accent!' : ''}`} onClick={flip}>Titles</button>
)

/** Paid reads may follow, so this asks first when they could go over the monthly budget. */
export function readPages(site: Site): Promise<unknown> {
  const path = `/sites/${site.id}/read-pages`
  // The go-ahead is for the most it showed: a site grown since is asked about again.
  const send = (to: string): Promise<unknown> => api.postUnasked(to, {}).catch((e: unknown) => {
    if (!(e instanceof OverBudget)) throw e
    return askOverBudget(e, () => send(`${overBudget(path)}&agreed=${e.standing.estimate}`))
  })
  return send(path)
}

/** While no page has a title: why, and a way to bring them in. And how reading or finding pages is going. */
export function ReadTitles({ site, none, changed }: { site: Site; none: boolean; changed: () => void }) {
  const can = useCan()
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const reading = site.index_status === 'queued' || site.index_status === 'finding'
  const finding = site.find_status === 'queued' || site.find_status === 'finding'
  const latest = useRef(changed)
  latest.current = changed
  const working = reading || finding
  const was = useRef(working)
  useEffect(() => {
    if (was.current && !working) latest.current()
    was.current = working
    if (!working) return
    const timer = window.setInterval(() => void loadSites(), 3000)
    return () => window.clearInterval(timer)
  }, [working])
  const start = async () => {
    setBusy(true)
    setProblem('')
    try {
      await readPages(site)
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    await loadSites()
    setBusy(false)
  }
  if (finding) return <Notice>Finding pages…</Notice>
  if (reading) {
    const done = site.index_read + site.index_failed + site.index_excluded
    return <Notice>Reading pages…{site.index_total > 0 && ` ${count(done)} of ${count(site.index_total)}`}</Notice>
  }
  const away = can('manage') && <TurnedAway site={site} />
  if (!none) return away || null
  const failed = problem || (site.index_status === 'failed' && site.index_error)
  return (
    <>
      {failed && <Notice tone="over">{failed}</Notice>}
      {away}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-muted-foreground">
        <span>Page titles aren’t loaded yet.{can('manage') && ` Reading the pages is usually free${site.read_cost_max > 0 ? `, and ${usd(site.read_cost_max)} at most` : ''}.`}</span>
        {can('manage') && <button type="button" className="btn max-sm:h-10" disabled={busy} onClick={() => void start()}>Read pages</button>}
      </div>
    </>
  )
}
