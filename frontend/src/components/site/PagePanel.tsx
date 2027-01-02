// One page beside the list: its figures over time and the queries it is found for.
import { useEffect, useRef, type ReactNode } from 'react'
import { ExternalLink, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { count, MEASURES, shortAddress, shown, TYPES, valueOf, type Measure } from '@/lib/sites'
import type { CrawlerHistory, DayRange, Linkers as PageLinkers, SearchType, Site, SitePageDetail, SitePageRow, SiteSearch } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { BingOnPage } from './BingOnPage'
import { Change } from './bits'
import { SearchPicture } from './ChartPicture'
import { ExportMenu } from './ExportMenu'
import { History, PageCrawlers } from './CrawlerHistory'
import { Keyword } from './Keyword'
import { Legend, LineChart } from './LineChart'
import { Linkers } from './Linkers'
import { PageLinks } from './PageLinks'
import { Marked, MarksBar } from './Marks'
import { OldAddresses } from './MovedPages'
import { OwnChanges } from './PageChanges'
import { NextStep, titleOf } from './Optimize'
import { Score } from './Scoring'
import { AllowGuide } from './TurnedAway'
import { PageBeside } from './Visits'

/** The very dates on the screen: a range by its name can start on another day for another kind of search. */
const between = ({ start, end }: DayRange) => `${start}_${end}`

export function PagePanel({ site, row, search, over, onOptimize, onKeyword, onScore, type = 'web', named = true, why, crawled, close }: { crawled?: CrawlerHistory | null; site: Site; row: SitePageRow; search: SiteSearch | null; over: boolean; onOptimize: () => void; onKeyword: () => void; onScore?: () => void; type?: SearchType; named?: boolean; why?: ReactNode; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => closer.current?.focus({ preventScroll: true }), [row.id])
  const has = !!search?.period && !!row.now && row.now.impressions + (row.before?.impressions ?? 0) > 0
  const { data, error, fresh, reload } = useLoad(
    () => (has ? api.get<SitePageDetail>(`/sites/${site.id}/pages/${row.id}?${new URLSearchParams({ range: between(search!.period!), compare: search!.before ? between(search!.before) : 'none', ...(type !== 'web' && { type }) })}`) : Promise.resolve(null)),
    [row.id, has, search?.period && between(search.period), search?.before && between(search.before), type],
  )
  const address = shortAddress(row.address, site.home)
  const title = titleOf(row, address)
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={`Details for ${title}`}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[400px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <div className="min-w-0 flex-1">
            <h2 className="wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{title}</h2>
            <a href={row.address} target="_blank" rel="noreferrer" className="mt-0.5 inline-flex max-w-full items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground"><span className="wrap-anywhere">{address}</span><ExternalLink aria-hidden className="size-3 flex-none" /></a>
          </div>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-6 px-5 pb-6">
          <div className="flex items-end gap-4">
            <div className="min-w-0 flex-1"><h3 className="text-[12.5px] text-muted-foreground">Target keyword</h3><Keyword row={row} title={title} pick={onKeyword} /></div>
            <NextStep row={row} title={title} onOptimize={onOptimize} wide />
          </div>
          <div className="flex items-end gap-4">
            <div className="min-w-0 flex-1"><h3 className="mb-1 text-[12.5px] text-muted-foreground">Content score</h3><Score row={row} dated /></div>
            {onScore && <button type="button" className="btn max-sm:h-10" onClick={onScore}>{row.score === null ? 'Score' : 'Score again'}</button>}
          </div>
          {why}
          {row.score_error && <Notice tone="over">{row.score_error}{row.score_refused && <> <AllowGuide /></>}</Notice>}
          {error && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
          {has && !error && (!data || !fresh) && <p className="text-muted-foreground">Loading…</p>}
          {search && !has && search.period && <p className="text-muted-foreground">{row.now ? 'Google hasn’t shown this page on these dates.' : 'The data for these dates hasn’t been imported yet.'}</p>}
          {has && data && fresh && (
            <>
              <Marked site={site} days={search!.period} page={row}><div className="space-y-4">
                <div className="flex flex-wrap items-center gap-x-5 gap-y-1"><Legend period={search!.period!} before={search!.before} /><MarksBar className="-mx-2" /></div>
                {(['clicks', 'impressions'] as Measure[]).map((m) => (
                  <section key={m} aria-label={MEASURES[m]}>
                    <div className="mb-1 flex items-center gap-2">
                      <div className="flex flex-1 items-baseline gap-2">
                        <h3 className="text-[12.5px] text-muted-foreground">{MEASURES[m]}</h3>
                        <b className="text-[17px] font-semibold tabular-nums">{shown(valueOf(row.now!, m), m)}</b>
                        {row.before && <Change now={row.now!} before={row.before} of={m} />}
                      </div>
                      <SearchPicture
                        subject={{ title: `${MEASURES[m]}: ${title}`, hidden: `${MEASURES[m]}: one page`, site, missing: search!.missing, about: type === 'web' ? [] : [TYPES[type].name] }}
                        measures={[m]} now={row.now!} before={row.before} points={data.points} period={search!.period!} compared={search!.before}
                      />
                    </div>
                    <LineChart points={data.points} of={m} height={84} />
                  </section>
                ))}
              </div></Marked>
              {named && <section>
                <div className="mb-1 flex items-center gap-2">
                  <h3 className="flex-1 font-medium">Queries</h3>
                  {data.searches.length > 0 && <ExportMenu path={`/sites/${site.id}/pages/${row.id}/searches`} asked={new URLSearchParams({ range: search!.range, ...(type !== 'web' && { type }) })} />}
                </div>
                {data.searches.length > 0 ? (
                  <table className="ev-table mt-0!">
                    <thead><tr><th scope="col">Query</th><th scope="col" className="n">Clicks</th><th scope="col" className="n">Impressions</th><th scope="col" className="n">Position</th></tr></thead>
                    <tbody>{data.searches.map((s) => <tr key={s.query}><td className="wrap-anywhere">{s.query}</td><td className="n">{count(s.clicks)}</td><td className="n">{count(s.impressions)}</td><td className="n">{shown(s.position, 'position')}</td></tr>)}</tbody>
                  </table>
                ) : <p className="text-muted-foreground">Google anonymizes the queries for this page.</p>}
              </section>}
            </>
          )}
          <OwnChanges site={site} pageId={row.id} />
          <OldAddresses site={site} page={row} />
          {search?.period && <PageBeside site={site} page={row.id} period={search.period} before={search.before} />}
          {crawled === undefined ? <PageCrawlers site={site} page={row.id} search={search} /> : crawled && <History history={crawled} />}
          <PageLinks site={site} page={row.id} />
          <Linkers key={row.id} load={() => api.get<PageLinkers>(`/sites/${site.id}/pages/${row.id}/linkers`)} home={site.home} />
          {search && <BingOnPage site={site.id} page={row.id} period={search.period} />}
        </div>
      </aside>
    </>
  )
}
