// A site's Bing figures: a chart over its searches and pages (decision 0181).
import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Download, Search } from 'lucide-react'
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { BingBesideView } from '@/components/site/BingBeside'
import { BingCrawlView, BingLinksView } from '@/components/site/BingCrawl'
import { BingPanel, pageLink } from '@/components/site/BingPanel'
import { Blank, Change, Figure, Foot, Pick, primary, SiteHead, SortBy } from '@/components/site/bits'
import { Dates } from '@/components/site/Dates'
import { PerformanceChart } from '@/components/site/PerformanceChart'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, daysName, MEASURES, plural, shortAddress, shown, valueOf, type Measure } from '@/lib/sites'
import type { BingPerformance, BingTable, Site } from '@/lib/types'
import { useImport } from '@/components/ImportNow'
import { useLoad } from '@/lib/useLoad'

const MEASURED: Measure[] = ['clicks', 'impressions', 'ctr', 'position']
const WIDTHS: Record<Measure, number> = { clicks: 88, impressions: 116, ctr: 84, position: 96 }
const LISTS = { queries: { many: 'Queries', one: 'Query' }, pages: { many: 'Pages', one: 'Page' } }
type Sort = 'name' | Measure

export function Bing() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Bing"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Figures key={site.id} site={site} />}</WithSite>
}

function Figures({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim(), page: '' }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])

  const top = new URLSearchParams()
  for (const key of ['range', 'compare']) if (get(key)) top.set(key, get(key))
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<BingPerformance>(`/sites/${site.id}/bing/performance?${top}`), [top.toString()], moving ? 10_000 : null)
  const importing = data?.search.importing ?? false
  if (importing !== moving) setMoving(importing)
  const fetching = useImport(`/sites/${site.id}/bing/import`, {}, data?.search, reload)

  const chart = data?.chart ?? null
  const by = get('by') === 'pages' ? 'pages' : 'queries'
  const table = new URLSearchParams(top)
  table.set('by', by)
  for (const key of ['q', 'show', 'sort', 'direction']) if (get(key)) table.set(key, get(key))
  const listed = table.toString()
  if (get('page')) table.set('page', get('page'))
  const rows = useLoad(() => (chart ? api.get<BingTable>(`/sites/${site.id}/bing/performance/table?${table}`) : Promise.resolve(null)), [table.toString(), !!chart, data?.search.days_done])

  const list = useNarrow(1000)
  const over = useNarrow(1280)
  const phone = useNarrow(640)
  const found = rows.data?.by === by ? rows.data : null
  const open = get('open')
  // Nothing is rising or falling without a comparison.
  const show = found && !found.compared ? '' : get('show')
  const sort = (get('sort') || (show ? '' : 'clicks')) as Sort | ''
  const first = (s: Sort) => (s === 'position' || s === 'name' ? 'asc' : 'desc')
  const direction = get('direction') || (sort ? first(sort) : '')
  const opener = useRef<HTMLElement | null>(null)
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const columns = MEASURED.filter((m) => !(open && !over) || m !== 'ctr')
  const main = (name: string, pageId: string | null, address?: string | null) => {
    const title = by === 'pages' ? shortAddress(name, site.home) : name
    return (
      <>
        <button className={`block w-full text-left font-medium hover:underline ${by === 'pages' ? 'truncate' : 'line-clamp-2 wrap-anywhere'}`} title={name} aria-expanded={name === open} onClick={(e) => { opener.current = e.currentTarget; change({ open: name }) }}>{title}</button>
        {pageId && <Link to={pageLink(site, address ?? name, pageId)} className="text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">Open page</Link>}
      </>
    )
  }
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key), page: '' })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const search = data?.search
  const view = ['crawl', 'links', 'google'].includes(get('view')) ? get('view') : ''
  const linked = !!data && data.search.state !== 'connect'
  const compared = chart?.before ? search?.before ?? null : null

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Bing">
        {linked && (
          <span role="group" aria-label="View" className="seg max-sm:flex-wrap">
            {[['', 'Search'], ['google', 'Beside Google'], ['crawl', 'Crawl'], ['links', 'Links']].map(([v, label]) => <button key={v} aria-pressed={view === v} className="max-sm:h-9!" onClick={() => change({ view: v!, open: '', page: '' })}>{label}</button>)}
          </span>
        )}
        {data && (!view || view === 'google') && <Dates search={data.search} asked={params} change={(next) => change({ ...next, open: '', page: '' })} />}
        {fetching.button}
      </SiteHead>
      {fetching.problem}
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : data.search.state === 'connect' ? (
        <Blank title="See how this site does on Bing"><Link to="/settings/sites" className={primary}>Choose Bing site</Link></Blank>
      ) : view === 'google' && chart ? (
        <div className="flex min-h-0 flex-1">
          <div className="min-w-0 flex-1 overflow-auto px-6 pb-6 max-sm:px-4">{data.covers_more && <p className="pb-3 text-muted-foreground">Bing’s figures are for all of {data.url}, which takes in more than this site. Google’s are for this site.</p>}<BingBesideView site={site} asked={top.toString()} open={(name) => change({ open: name })} /></div>
          {open && <BingPanel more={data.covers_more ? data.url : ''} site={site} by="queries" name={open} asked={top.toString()} search={data.search} over={over} close={() => change({ open: '' })} />}
        </div>
      ) : view === 'crawl' || view === 'links' ? (
        <>
          <div className="space-y-3 px-6 pb-3 empty:hidden max-sm:px-4"><Status data={data} /></div>
          {view === 'crawl' ? <BingCrawlView site={site} /> : <BingLinksView site={site} />}
        </>
      ) : !chart ? (
        <div className="space-y-3 px-6 max-sm:px-4"><Status data={data} /></div>
      ) : (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="@container min-h-0 flex-1 overflow-auto">
              <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
                {error && <Notice tone="over">{error.message}</Notice>}
                <Status data={data} />
                <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
                  {chart.now ? <PerformanceChart subject={{ title: 'Bing search performance', source: 'Bing Webmaster Tools', site, about: data.covers_more ? [`All of ${data.url}`] : [], hiddenAbout: data.covers_more ? ['Takes in more than this site'] : [], missing: data.search.missing, old: !fresh }} measures={['clicks', 'impressions', 'ctr']} now={chart.now} before={chart.before} points={chart.points} period={data.search.period!} compared={compared} height={phone ? 180 : 230} />
                    : <Notice>Bing gives no totals for these dates.</Notice>}
                </div>
                <p className="text-[12.5px] text-muted-foreground" title="Bing’s totals cover every kind of result. Its lists of queries and pages cover web results only, so they don’t add up to the totals.">
                  {chart.grain === 'week' && 'Totals are by week. '}
                  {chart.uneven && 'Bing has a different number of figures in the two sets of dates, so totals aren’t compared. '}
                  Lists {data.lists_grain === 'week' ? 'are by week and ' : ''}don’t add up to the totals.
                </p>
                <div className="max-w-full overflow-x-auto">
                  <span role="group" aria-label="List" className="seg">{(['queries', 'pages'] as const).map((l) => <button key={l} aria-pressed={by === l} className="max-sm:h-9!" onClick={() => { setText(''); change({ by: l === 'queries' ? '' : l, q: '', show: '', sort: '', direction: '', open: '', page: '' }) }}>{LISTS[l].many}</button>)}</span>
                </div>
                <div className="flex min-h-8 flex-wrap items-center gap-2">
                  <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                    <Search aria-hidden className="size-3.5 flex-none" />
                    <input value={text} onChange={(e) => setText(e.target.value)} placeholder={by === 'pages' ? 'Search URLs' : 'Search queries'} aria-label={by === 'pages' ? 'Search URLs' : 'Search queries'} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                  </label>
                  {found?.compared && <Pick label="Show" value={show} set={(v) => change({ show: v, sort: '', direction: '', page: '' })} options={[['', `All ${by}`], ['growing', 'Rising'], ['declining', 'Falling']]} />}
                  {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: s ? first(s as Sort) : '', page: '' })} options={[...(sort ? [] : [['', 'Change in clicks'] as [string, string]]), ...MEASURED.map((m): [string, string] => [m, MEASURES[m]]), ['name', LISTS[by].one]]} />}
                  <a className="btn ml-auto max-sm:ml-0 max-sm:h-10" href={`/api/sites/${site.id}/bing/performance.csv?${listed}`} download><Download aria-hidden className="size-3.5" />Export</a>
                </div>
                {rows.error && found && <Notice tone="over">{rows.error.message}</Notice>}
              </div>
              <div className={rows.fresh ? '' : 'opacity-60'} aria-busy={!rows.fresh}>
                {!found ? (
                  rows.error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{rows.error.message}</p><button className="btn" onClick={() => void rows.reload()}>Try again</button></Blank>
                    : <p className="px-6 pb-6 text-muted-foreground max-sm:px-4">Loading…</p>
                ) : found.rows.length === 0 ? <Blank title={q || show ? `No ${by} match` : `Bing lists no ${by} for these dates`}>{(q || show) && <button className="btn" onClick={() => { setText(''); change({ q: '', show: '', page: '' }) }}>Clear</button>}</Blank>
                  : list ? (
                    <ul className="divide-y">
                      {found.rows.map((row) => (
                        <li key={row.name} className="px-6 py-3 max-sm:px-4">
                          {main(row.name, row.page_id, row.page_address)}
                          <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                            <span>{plural(row.now.clicks, 'click')} {row.before && <Change now={row.now} before={row.before} of="clicks" />}</span>
                            <span>{plural(row.now.impressions, 'impression')}</span>
                            {row.now.ctr !== null && <span>{shown(valueOf(row.now, 'ctr'), 'ctr')} CTR</span>}
                            {row.now.position !== null && <span>position {shown(row.now.position, 'position')}</span>}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="px-3 pb-4">
                      <table className="w-full table-fixed text-left" style={{ minWidth: 240 + columns.reduce((n, m) => n + WIDTHS[m], 0) }}>
                        <colgroup><col />{columns.map((m) => <col key={m} style={{ width: WIDTHS[m] }} />)}</colgroup>
                        <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                          <tr>{sorter('name', LISTS[by].one)}{columns.map((m) => sorter(m, MEASURES[m], true))}</tr>
                        </thead>
                        <tbody>
                          {found.rows.map((row) => (
                            <tr key={row.name} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row.name === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                              <td className="px-3 py-2.5">{main(row.name, row.page_id, row.page_address)}</td>
                              {columns.map((m) => <td key={m} className="px-3 py-2.5 text-right tabular-nums"><Figure now={row.now} before={row.before} of={m} /></td>)}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
              </div>
            </div>
            {found && <Foot total={found.total} page={found.page} size={found.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />}
          </div>
          {open && <BingPanel more={data.covers_more ? data.url : ''} site={site} by={by} name={open} asked={top.toString()} search={data.search} over={over} close={close} />}
        </div>
      )}
    </div>
  )
}

/** Only when something is wrong or on its way, but for a Bing site that takes in more than this one. */
function Status({ data }: { data: BingPerformance }) {
  const { search, url, covers_more } = data
  const act = 'ml-1.5 font-semibold underline underline-offset-2'
  return (
    <>
      {search.problem && <Notice tone="over">{search.problem}<Link to="/settings/sites" className={act}>Open settings</Link></Notice>}
      {search.importing && (
        <Notice>Importing from Bing{search.days_total > 0 && `: ${count(search.days_done)} of ${plural(search.days_total, 'request')}`}.</Notice>
      )}
      {search.state === 'waiting' && !search.problem && <Notice>No Bing figures have been imported for this site yet.<Link to="/settings/sites" className={act}>Import</Link></Notice>}
      {!search.importing && search.missing && <Notice>Bing gave no total for {plural(search.missing.days, 'day')} between {daysName(search.missing.first, search.missing.last).replace(' to ', ' and ')}.</Notice>}
      {covers_more && <Notice>These figures are for all of {url}, which takes in more than this site.</Notice>}
    </>
  )
}
