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

/** How reading or finding a site's pages is going, watched until it is done, and a way to start reading. */
export function useReading(site: Site | undefined, changed: () => void) {
  // Kept with the site each is about, as another can be shown before an answer comes.
  const [busy, setBusy] = useState<string | null>(null)
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null)
  const reading = site?.index_status === 'queued' || site?.index_status === 'finding'
  const finding = site?.find_status === 'queued' || site?.find_status === 'finding'
  const latest = useRef(changed)
  latest.current = changed
  const working = reading || finding
  const id = site?.id
  const was = useRef({ id, working })
  useEffect(() => {
    if (was.current.working && !working && was.current.id === id) latest.current()
    was.current = { id, working }
    if (!working) return
    const timer = window.setInterval(() => void loadSites(), 3000)
    return () => window.clearInterval(timer)
  }, [working, id])
  useEffect(() => setProblem(null), [id])
  const start = async () => {
    if (!site) return
    setBusy(site.id)
    setProblem(null)
    try {
      await readPages(site)
    } catch (e) {
      setProblem({ id: site.id, text: e instanceof ApiError ? e.message : 'Something went wrong. Try again.' })
    }
    await loadSites()
    setBusy((now) => (now === site.id ? null : now))
  }
  const done = site ? site.index_read + site.index_failed + site.index_excluded : 0
  const progress = finding ? 'Finding pages…' : reading ? `Reading pages…${site!.index_total > 0 ? ` ${count(done)} of ${count(site!.index_total)}` : ''}` : ''
  return { progress, busy: busy !== null && busy === id, failed: (problem?.id === id && problem?.text) || (site?.index_status === 'failed' ? site.index_error : ''), start }
}

/** While no page has a title: why, and a way to bring them in. And how reading or finding pages is going. */
export function ReadTitles({ site, none, changed }: { site: Site; none: boolean; changed: () => void }) {
  const can = useCan()
  const { progress, busy, failed, start } = useReading(site, changed)
  if (progress) return <Notice>{progress}</Notice>
  const away = can('manage') && <TurnedAway site={site} />
  if (!none) return away || null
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
