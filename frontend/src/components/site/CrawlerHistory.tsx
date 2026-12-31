// Which crawlers asked for one page, for its panel on any screen.
import { useState } from 'react'
import { api } from '@/lib/api'
import { answerName, KINDS, momentName, sumOf } from '@/lib/crawlers'
import { useCan } from '@/lib/session'
import { count, daysName } from '@/lib/sites'
import type { CrawlerHistory, OneCrawled, SiteSearch, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { CrawlerPlot } from './CrawlerChart'

const FIRST = 5
export const Answer = ({ status }: { status: number }) => <span title={answerName(status)} className={status >= 400 ? 'text-over' : undefined}>{status}</span>

/** Nothing at all for a site no crawler's visits come in for, so the panel stays as it was. */
export function PageCrawlers({ site, page, search }: { site: Site; page: string; search: SiteSearch | null }) {
  const can = useCan()
  const asked = new URLSearchParams({ page, only_history: 'true', compare: 'none', ...(search?.period && { range: search.range }) }).toString()
  const { data, fresh } = useLoad(() => (can('manage') ? api.get<OneCrawled>(`/sites/${site.id}/crawlers/address?${asked}`) : Promise.resolve(null)), [asked])
  return fresh && data?.history ? <History history={data.history} /> : null
}

export function History({ history }: { history: CrawlerHistory }) {
  const [all, setAll] = useState(false)
  const latest = all ? history.latest : history.latest.slice(0, FIRST)
  return (
    <section aria-label="Crawlers">
      <div className="mb-2 flex items-baseline gap-2">
        <h3 className="font-medium">Crawlers</h3>
        <span className="text-[12.5px] tabular-nums text-muted-foreground">{count(history.requests)} {history.requests === 1 ? 'request' : 'requests'}, {daysName(history.dates.period.start, history.dates.period.end)}</span>
      </div>
      {history.requests > 0 ? (
        <>
          <CrawlerPlot points={history.points} height={72} lines={[{ id: 'all', label: 'Requests', color: KINDS[0]!.color, values: history.points.map((p) => p.now && sumOf(p.now)) }]} />
          <table className="ev-table">
            <thead><tr><th scope="col">Crawler</th><th scope="col" className="n">Requests</th><th scope="col" className="n">Last, in UTC</th><th scope="col" className="n">Answer</th></tr></thead>
            <tbody>{history.crawlers.map((c) => <tr key={c.id}><td className="wrap-anywhere">{c.name}</td><td className="n">{count(c.requests)}</td><td className="n">{momentName(c.last)}</td><td className="n"><Answer status={c.status} /></td></tr>)}</tbody>
          </table>
        </>
      ) : history.points.every((p) => !p.now) ? <p className="text-muted-foreground">Nothing from any crawler came in on these dates.</p>
        : <p className="text-muted-foreground">No crawler asked for this page on these dates{history.last ? `. The last did on ${momentName(history.last)} UTC` : ', or before them'}.</p>}
      {history.failed > 0 && <p className="mt-2 text-[12.5px] text-muted-foreground">Left out: {count(history.failed)} {history.failed === 1 ? 'request' : 'requests'} that failed the check on who sent {history.failed === 1 ? 'it' : 'them'}.</p>}
      {latest.length > 0 && (
        <>
          <h4 className="mb-1 mt-4 text-[12.5px] text-muted-foreground">Latest requests, in UTC</h4>
          <ul className="divide-y text-[12.5px] tabular-nums">
            {latest.map((r, n) => (
              <li key={n} className="flex items-baseline gap-3 py-1.5">
                <span className="flex-none text-muted-foreground">{momentName(r.at)}</span>
                <span className="min-w-0 flex-1 wrap-anywhere">{r.crawler}{r.check === 'failed' && <span className="text-over"> Not from it</span>}</span>
                <Answer status={r.status} />
              </li>
            ))}
          </ul>
          {history.latest.length > FIRST && <button aria-expanded={all} className="mt-1 text-[12.5px] font-medium underline underline-offset-2" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show ${history.latest.length - FIRST} more`}</button>}
        </>
      )}
    </section>
  )
}
