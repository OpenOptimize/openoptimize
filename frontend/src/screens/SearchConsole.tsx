import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ArrowDown, ArrowUp, Download, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Change, Figure, Foot, Pick, primary, SiteHead, SortBy, Uneven } from '@/components/site/bits'
import { evenly } from '@/lib/days'
import { Dates } from '@/components/site/Dates'
import { Chips, Filters, readFilters, ready, type Field, type Filter } from '@/components/site/filters'
import { KeywordDialog } from '@/components/site/Keyword'
import { Marked } from '@/components/site/Marks'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { PagePanel } from '@/components/site/PagePanel'
import { PerformanceChart } from '@/components/site/PerformanceChart'
import { QueryPanel } from '@/components/site/QueryPanel'
import { SearchStatus } from '@/components/site/SearchStatus'
import { SearchTypePick } from '@/components/site/SearchType'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { countryName } from '@/lib/keywords'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, dayName, MEASURES, plural, shortAddress, shown, TYPES, valueOf, type Measure } from '@/lib/sites'
import type { Performance, PerformanceList, PerformanceRow, PerformanceTable, Site, SitePageRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const LISTS: Record<PerformanceList, { many: string; one: string }> = {
  queries: { many: 'Queries', one: 'Query' }, pages: { many: 'Pages', one: 'Page' }, countries: { many: 'Countries', one: 'Country' },
  devices: { many: 'Devices', one: 'Device' }, dates: { many: 'Dates', one: 'Date' },
}
const BANDS: ['3' | '10' | '20' | 'more', string][] = [['3', 'Top 3'], ['10', '4 to 10'], ['20', '11 to 20'], ['more', '21 and lower']]
const WIDTHS: Record<Measure, number> = { clicks: 88, impressions: 116, ctr: 84, position: 96 }
const DEVICES: [string, string][] = [['desktop', 'Desktop'], ['mobile', 'Mobile'], ['tablet', 'Tablet']]
const FIGURES: Field[] = ['clicks', 'clicks_change', 'impressions', 'ctr', 'position']
const country = (short: string) => (short ? countryName(short) : 'Unknown')
type Sort = 'name' | Measure

export function SearchConsole() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Search Console"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Console key={site.id} site={site} />}</WithSite>
}

function Console({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
  const [filters, setFilters] = useState<Filter[]>(() => readFilters(params.get('filters')))
  const [optimizing, setOptimizing] = useState<SitePageRow | null>(null)
  const [choosing, setChoosing] = useState<SitePageRow | null>(null)
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])
  const putFilters = (list: Filter[]) => {
    setFilters(list)
    const used = list.filter(ready)
    const next = used.length ? JSON.stringify(used) : ''
    if (next !== get('filters')) change({ filters: next })
  }

  const top = new URLSearchParams()
  for (const key of ['type', 'range', 'compare', 'country', 'device']) if (get(key)) top.set(key, get(key))
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<Performance>(`/sites/${site.id}/performance?${top}`), [top.toString()], moving ? 10_000 : null)
  const importing = data?.search.importing ?? false
  if (importing !== moving) setMoving(importing)

  // The server gives web instead of a type the site has none of, and the table has to follow.
  const type = data?.type ?? 'web'
  const chart = data?.chart ?? null
  const lists = data?.lists ?? []
  const by = lists.find((l) => l === get('by')) ?? lists[0] ?? 'queries'
  const measures: Measure[] = data?.position === false ? ['clicks', 'impressions', 'ctr'] : ['clicks', 'impressions', 'ctr', 'position']
  const named = lists.includes('queries')
  const words = by === 'queries' || by === 'pages'
  const even = evenly(data?.search)
  const table = new URLSearchParams(top)
  table.set('type', type)
  const shared = table.toString()
  table.set('by', by)
  if (words) {
    for (const key of ['q', 'show']) if (get(key)) table.set(key, get(key))
    const used = filters.filter(ready).map((f) => ({ ...f, on: f.on === 'query' || f.on === 'address' ? 'name' : f.on }))
    if (get('filters') && used.length) table.set('filters', JSON.stringify(used))
  }
  if (by === 'queries' && get('band')) table.set('band', get('band'))
  for (const key of ['sort', 'direction']) if (get(key)) table.set(key, get(key))
  const listed = table.toString()
  if (get('page')) table.set('page', get('page'))
  const rows = useLoad(() => (chart ? api.get<PerformanceTable>(`/sites/${site.id}/performance/table?${table}`) : Promise.resolve(null)), [table.toString(), !!chart, data?.search.days_done])

  const list = useNarrow(1000)
  const over = useNarrow(1280)
  const phone = useNarrow(640)
  const found = rows.data?.by === by ? rows.data : null
  const open = found?.rows.find((r) => r.name === get('open') && words)
  const beside = !!open && !over
  const columns = measures.filter((m) => !beside || m !== 'ctr')
  const sort = (get('sort') || (by === 'dates' ? 'name' : get('show') && even ? '' : 'clicks')) as Sort | ''
  const first = (s: Sort) => (s === 'position' || (s === 'name' && by !== 'dates') ? 'asc' : 'desc')
  const direction = get('direction') || (sort ? first(sort) : '')
  const opener = useRef<HTMLElement | null>(null)
  const show = (row: PerformanceRow, from: HTMLElement) => {
    opener.current = from
    change({ open: row.name })
  }
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const clear = { q: '', filters: '', band: '', show: '' }
  const reset = () => {
    setText('')
    setFilters([])
  }
  const split = (next: PerformanceList, more: Record<string, string> = {}) => {
    reset()
    change({ ...clear, by: next, sort: '', direction: '', open: '', ...more })
  }
  const titled = (row: PerformanceRow): string => {
    if (by === 'countries') return country(row.short)
    if (by === 'devices') return DEVICES.find(([d]) => d === row.name)?.[1] ?? row.name
    if (by === 'dates') return dayName(row.name, true)
    if (by === 'pages') return row.page ? titleOf(row.page, shortAddress(row.name, site.home)) : shortAddress(row.name, site.home)
    return row.name
  }
  const main = (row: PerformanceRow) => {
    const title = titled(row)
    if (by === 'dates') return <span className="font-medium">{title}</span>
    if (by === 'countries' || by === 'devices') {
      return <button className="block w-full truncate text-left font-medium hover:underline" title={`Show only ${title}`} onClick={() => split(named ? 'queries' : 'pages', by === 'countries' ? { country: row.name } : { device: row.name })}>{title}</button>
    }
    const address = row.address && shortAddress(row.address, site.home)
    return (
      <>
        {by === 'pages' && !row.page ? <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate font-medium hover:underline">{title}</a>
          : <button className={`block w-full text-left font-medium hover:underline ${by === 'pages' ? 'truncate' : 'line-clamp-2 wrap-anywhere'}`} title={title} aria-expanded={row === open} onClick={(e) => show(row, e.currentTarget)}>{title}</button>}
        {address && address !== title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
      </>
    )
  }
  const step = (row: PerformanceRow) => row.page && <NextStep row={row.page} title={by === 'queries' ? `the page for ${row.name}` : titled(row)} onOptimize={() => setOptimizing(row.page)} />
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )

  const narrowed = !!q || !!get('band') || (even && !!get('show')) || filters.some((f) => ready(f) && (even || f.on !== 'clicks_change'))
  /** What a picture says the figures are narrowed to. */
  const about = [type !== 'web' && TYPES[type].name, get('country') && country(data?.countries.find(([code]) => code === get('country'))?.[1] ?? ''), lists.includes('devices') && DEVICES.find(([d]) => d === get('device'))?.[1]].filter((a): a is string => !!a)
  const cut = !!get('country') || (lists.includes('devices') && !!get('device'))
  const hidden = chart && found && fresh && rows.fresh && !narrowed && by === 'queries' && found.counted === chart.counted ? chart.now.clicks - found.clicks : 0
  const note = found?.absent || !chart ? '' : hidden > 0 ? `Google hides the queries behind ${count(hidden)} of ${plural(chart.now.clicks, 'click')}.`
    : cut && by === 'pages' && found?.partial ? 'With a country or device chosen, Google leaves some figures out of this list.' : ''
  const waiting = (what: string) => (importing ? `${what} still importing` : `Google hasn’t given ${what.replace(/^./, (c) => c.toLowerCase()).replace(/ are$/, '')}`)
  const what = `${LISTS[by].many}${cut ? ` by ${[get('country') && 'country', get('device') && 'device'].filter(Boolean).join(' and ')}` : ''} are`

  // The days Google may still change come after the period, on the same chart.
  const marked = data?.search.period ? { start: data.search.period.start, end: chart?.changing?.at(-1)?.day ?? data.search.period.end } : null
  return (
    <Uneven value={!!data?.search.before && !even}><Marked site={site} days={marked}><div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Search Console">{data && <Dates search={data.search} asked={params} change={(next) => change({ ...next, open: '' })} />}</SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : data.search.state === 'connect' ? (
        <Blank title="See how this site does on Google"><Link to="/settings/sites" className={primary}>Connect Search Console</Link></Blank>
      ) : !chart ? <div className="space-y-3 px-6 max-sm:px-4"><SearchStatus search={data.search} /></div> : (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="@container min-h-0 flex-1 overflow-auto">
              <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
                {error && <Notice tone="over">{error.message}</Notice>}
                <SearchStatus search={data.search} />
                <div className="flex flex-wrap items-center gap-2">
                  <SearchTypePick types={data.types} value={type} set={(next) => { reset(); change({ ...clear, type: next === 'web' ? '' : next, open: '', sort: '', direction: '' }) }} />
                  <Pick label="Country" value={get('country')} set={(v) => change({ country: v, open: '' })} options={[['', 'All countries'], ...data.countries.map(([code, short]): [string, string] => [code, country(short)])]} className="max-w-[190px]" />
                  {lists.includes('devices') && <Pick label="Device" value={get('device')} set={(v) => change({ device: v, open: '' })} options={[['', 'All devices'], ...DEVICES]} />}
                  {cut && <button className="btn max-sm:h-10" onClick={() => change({ country: '', device: '', open: '' })}>Clear</button>}
                </div>
                <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
                  {chart.absent ? <Notice>{waiting('Totals for this country and device are')}.</Notice>
                    : <PerformanceChart subject={{ title: 'Google Search performance', site, about, missing: data.search.missing, old: !fresh }} measures={measures} now={chart.now} before={chart.before} points={chart.points} changing={chart.changing} period={data.search.period!} compared={data.search.before} height={phone ? 180 : 230} />}
                </div>
                <div className="max-w-full overflow-x-auto">
                  <span role="group" aria-label="List" className="seg">{lists.map((l) => <button key={l} aria-pressed={by === l} className="max-sm:h-9!" onClick={() => split(l)}>{LISTS[l].many}</button>)}</span>
                </div>
                <div className="flex min-h-8 flex-wrap items-center gap-2">
                  {words && (
                    <>
                      <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                        <Search aria-hidden className="size-3.5 flex-none" />
                        <input value={text} onChange={(e) => setText(e.target.value)} placeholder={by === 'pages' ? 'Search URLs' : 'Search queries'} aria-label={by === 'pages' ? 'Search URLs' : 'Search queries'} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                      </label>
                      {even && <Pick label="Show" value={get('show')} set={(v) => change({ show: v, sort: '', direction: '' })} options={[['', `All ${by}`], ['growing', 'Growing'], ['declining', 'Declining']]} />}
                      {by === 'queries' && found?.bands && <Pick label="Position" value={get('band')} set={(v) => change({ band: v })} options={[['', 'Any position'], ...BANDS.map(([b, label]): [string, string] => [b, `${label} (${count(found.bands![b])})`])]} />}
                      <Filters list={filters} set={putFilters} figures compared={even} offer={[by === 'pages' ? 'address' : 'query', ...FIGURES.filter((f) => f !== 'position' || data.position)]} />
                    </>
                  )}
                  {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: s ? first(s as Sort) : '' })} options={[...(sort ? [] : [['', 'Change in clicks'] as [string, string]]), ...measures.map((m): [string, string] => [m, MEASURES[m]]), ['name', LISTS[by].one]]} />}
                  <a className="btn ml-auto max-sm:ml-0 max-sm:h-10" href={`/api/sites/${site.id}/performance.csv?${listed}`} download><Download aria-hidden className="size-3.5" />Export</a>
                </div>
                {words && <Chips list={filters} set={putFilters} compared={even} />}
                {rows.error && found && <Notice tone="over">{rows.error.message}</Notice>}
                {note && <p className="text-[12.5px] text-muted-foreground">{note}</p>}
              </div>
              <div className={rows.fresh ? '' : 'opacity-60'} aria-busy={!rows.fresh}>
                {!found ? (
                  rows.error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{rows.error.message}</p><button className="btn" onClick={() => void rows.reload()}>Try again</button></Blank>
                    : <p className="px-6 pb-6 text-muted-foreground max-sm:px-4">Loading…</p>
                ) : found.absent ? <Blank title={waiting(what)}>{cut && <button className="btn" onClick={() => change({ country: '', device: '' })}>Show everything</button>}</Blank>
                  : found.rows.length === 0 ? <Blank title={narrowed ? `No ${by} match` : 'No figures for these dates'}>{narrowed && <button className="btn" onClick={() => { reset(); change(clear) }}>Clear</button>}</Blank>
                    : list ? (
                      <ul className="divide-y">
                        {found.rows.map((row) => (
                          <li key={row.name} className="flex items-start gap-3 px-6 py-3 max-sm:px-4">
                            <div className="min-w-0 flex-1">
                              {main(row)}
                              <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                                <span>{plural(row.now.clicks, 'click')} {row.before && <Change now={row.now} before={row.before} of="clicks" />}</span>
                                <span>{plural(row.now.impressions, 'impression')}</span>
                                {row.now.ctr !== null && <span>{shown(valueOf(row.now, 'ctr'), 'ctr')} CTR</span>}
                                {row.now.position !== null && <span>position {shown(row.now.position, 'position')}</span>}
                              </span>
                            </div>
                            {step(row)}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <div className="px-3 pb-4">
                        <table className="w-full table-fixed text-left" style={{ minWidth: 240 + (words && !beside ? 116 : 0) + columns.reduce((n, m) => n + WIDTHS[m], 0) }}>
                          <colgroup><col />{words && !beside && <col style={{ width: 116 }} />}{columns.map((m) => <col key={m} style={{ width: WIDTHS[m] }} />)}</colgroup>
                          <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                            <tr>{sorter('name', LISTS[by].one)}{words && !beside && <th scope="col"><span className="sr-only">Next step</span></th>}{columns.map((m) => sorter(m, MEASURES[m], true))}</tr>
                          </thead>
                          <tbody>
                            {found.rows.map((row) => (
                              <tr key={row.name} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                                <td className="px-3 py-2.5">{main(row)}</td>
                                {words && !beside && <td className="px-3 py-2.5 align-middle">{step(row)}</td>}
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
          {open && by === 'queries' && <QueryPanel site={site} query={open.name} asked={shared} search={data.search} measures={measures} about={about} old={!fresh} over={over} onOptimize={setOptimizing} close={close} />}
          {open?.page && by === 'pages' && <PagePanel site={site} row={open.page} search={data.search} type={type} named={named} over={over} close={close} onOptimize={() => setOptimizing(open.page)} onKeyword={() => setChoosing(open.page)} />}
        </div>
      )}
      {choosing && data && <KeywordDialog site={site} row={choosing} title={titleOf(choosing, shortAddress(choosing.address, site.home))} search={data.search} close={() => setChoosing(null)} saved={() => void rows.reload()} />}
      {optimizing && rows.data && <OptimizeDialog site={site} row={optimizing} title={titleOf(optimizing, shortAddress(optimizing.address, site.home))} cost={rows.data.cost} paid={rows.data.cost_paid} close={() => setOptimizing(null)} />}
    </div></Marked></Uneven>
  )
}
