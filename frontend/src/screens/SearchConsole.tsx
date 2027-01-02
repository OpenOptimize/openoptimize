import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ArrowDown, ArrowUp, ChartNoAxesColumn, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Change, Figure, Foot, Pick, primary, SiteHead, SortBy, Uneven } from '@/components/site/bits'
import { evenly } from '@/lib/days'
import { Branded } from '@/components/site/Branded'
import { Anonymized } from '@/components/site/Anonymized'
import { Dates } from '@/components/site/Dates'
import { ExportMenu } from '@/components/site/ExportMenu'
import { Chips, ClearFilters, Filters, useFilters } from '@/components/site/filters'
import { KeywordDialog } from '@/components/site/Keyword'
import { Marked } from '@/components/site/Marks'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { PagePanel } from '@/components/site/PagePanel'
import { PerformanceChart } from '@/components/site/PerformanceChart'
import { QueryPanel } from '@/components/site/QueryPanel'
import { SearchStatus } from '@/components/site/SearchStatus'
import { SearchTypePick } from '@/components/site/SearchType'
import { carried, ShareSite } from '@/components/site/ShareSite'
import { SiteBeside } from '@/components/site/Visits'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { byFigures, describe, every, isGroup, make, NONE, ofChart, used, type Choice, type Field } from '@/lib/filters'
import { country, DEVICES, LISTS, WIDTHS } from '@/lib/performance'
import { useAddress, useKept, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, dayName, MEASURES, noFigures, plural, shortAddress, shown, TYPES, valueOf, type Measure } from '@/lib/sites'
import type { LinkShows, Performance, PerformanceList, PerformanceRow, PerformanceTable, Site, SitePageRow } from '@/lib/types'
import { useImport } from '@/components/ImportNow'
import { useLoad } from '@/lib/useLoad'

const BANDS: ['3' | '10' | '20' | 'more', string][] = [['3', 'Top 3'], ['10', '4 to 10'], ['20', '11 to 20'], ['more', '21 and lower']]
const QUERIES: Field[] = ['query', 'query_is', 'query_words', 'branded', 'query_group']
const FIGURES: Field[] = ['clicks', 'clicks_change', 'impressions', 'impressions_change', 'ctr']
const PLACES: Field[] = ['position', 'position_change']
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
  const filters = useFilters(site.id, params, change, get('by') === 'pages' ? 'address' : 'query')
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

  const top = new URLSearchParams()
  for (const key of ['type', 'range', 'compare', 'country', 'device']) if (get(key)) top.set(key, get(key))
  if (filters.asked) top.set('filters', filters.asked)
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<Performance>(`/sites/${site.id}/performance?${top}`), [top.toString()], moving ? 10_000 : null)
  const importing = data?.search.importing ?? false
  if (importing !== moving) setMoving(importing)
  // A month keeps however far back it already goes; the first import takes all there is.
  const fetching = useImport(`/sites/${site.id}/search-console/import`, { months: data?.search.first ? 1 : 16 }, data?.search, reload)

  // The server gives web instead of a type the site has none of, and the table has to follow.
  const type = data?.type ?? 'web'
  const chart = data?.chart ?? null
  const lists = data?.lists ?? []
  const by = lists.find((l) => l === get('by')) ?? lists[0] ?? 'queries'
  const measures: Measure[] = data?.position === false ? ['clicks', 'impressions', 'ctr'] : ['clicks', 'impressions', 'ctr', 'position']
  const named = lists.includes('queries')
  const branded = named && get('by') === 'branded'
  const hiding = named && get('by') === 'anonymized'
  // These two are not lists of rows.
  const apart = branded || hiding
  const words = !apart && (by === 'queries' || by === 'pages')
  const even = evenly(data?.search)
  const table = new URLSearchParams(top)
  table.set('type', type)
  const shared = table.toString()
  table.set('by', by)
  if (words) {
    for (const key of ['q', 'show']) if (get(key)) table.set(key, get(key))
  }
  if (by === 'queries' && get('band')) table.set('band', get('band'))
  for (const key of ['sort', 'direction']) if (get(key)) table.set(key, get(key))
  const listed = table.toString()
  if (get('page')) table.set('page', get('page'))
  const rows = useLoad(() => (chart && !apart ? api.get<PerformanceTable>(`/sites/${site.id}/performance/table?${table}`) : Promise.resolve(null)), [table.toString(), !!chart, apart, data?.search.days_done])

  const [analytics, flipAnalytics] = useKept('openoptimize.search-console.analytics')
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
  // What is of one list only. The filters are for the chart and every list, so they stay.
  const own = { q: '', band: '', show: '' }
  const reset = () => {
    setText('')
    filters.reset()
  }
  const split = (next: PerformanceList | 'branded' | 'anonymized', more: Record<string, string> = {}) => {
    setText('')
    change({ ...own, by: next, sort: '', direction: '', open: '', ...more })
  }
  // A group inside a group is as deep as filters go.
  const canNarrow = !filters.waiting && (filters.group.join === 'all' || !filters.group.items.some(isGroup))
  const onlyBranded = (value: 'yes' | 'no') => {
    const { group } = filters
    const rest = group.join === 'all' ? group.items.filter((x) => isGroup(x) || x.on !== 'branded') : [group]
    filters.set({ join: 'all', items: [...rest, make('branded', 'is', value)] })
    split('queries')
  }
  const openPage = (address: string) => {
    // By a filter and not the search box, which would find every address this one is a part of. Filters on
    // figures go: they could leave out the very page.
    const kept = filters.group.join === 'all' ? filters.group.items.filter((x) => !byFigures({ join: 'all', items: [x] }) && (isGroup(x) || x.on !== 'address')) : []
    filters.set({ join: 'all', items: [...kept, make('address', 'is', address)] })
    split('pages', { open: address })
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

  const filtered = every(used(filters.group, even))
  const narrowed = !!q || !!get('band') || (even && !!get('show')) || filtered.length > 0
  const cut = !!get('country') || (lists.includes('devices') && !!get('device'))
  // Google gives each split apart, and a filter can need one of its own.
  const splits = cut || filtered.length > 0
  const countries: Choice[] = (data?.countries ?? []).map(([code, short]) => [code, country(short)])
  const offer: Field[] = [...(named ? QUERIES : []), 'address', 'page_group', 'tag', 'country', ...(lists.includes('devices') ? ['device' as const] : []), ...FIGURES, ...(data?.position === false ? [] : PLACES)]
  const ofQueries = filtered.some((f) => QUERIES.includes(f.on))
  // Whether the list is of all the chart counts, so that what it comes to less by is what Google leaves out.
  const whole = !q && !get('band') && !(even && get('show')) && !ofQueries && !byFigures({ join: 'all', items: filtered })
  const hidden = chart && found && fresh && rows.fresh && whole && (by === 'queries' || filtered.length > 0) && found.counted === chart.counted ? chart.now.clicks - found.clicks : 0
  const note = apart || found?.absent || !chart ? '' : hidden > 0 ? `Google ${by === 'queries' ? 'anonymizes the queries behind' : 'leaves out of this list'} ${count(hidden)} of ${plural(chart.now.clicks, 'click')}.`
    : cut && by === 'pages' && found?.partial ? 'With a country or device chosen, Google leaves some figures out of this list.' : ''
  const rare = !!chart && !chart.absent && chart.rare_left_out && (ofQueries ? 'These totals leave out searches Google anonymizes. A filter on queries can only find the ones it names.' : 'These totals leave out searches Google anonymizes when it splits figures this way.')
  const about = !chart || chart.absent ? [] : [
    rare,
    byFigures(used(filters.group, even)) && 'Filters on figures change the list, not the chart.',
  ].filter((said) => typeof said === 'string')
  /** What a picture says the figures are narrowed to. With the site hidden, words typed into a filter could still name it. */
  const chosen = [type !== 'web' && TYPES[type].name, get('country') && country(data?.countries.find(([code]) => code === get('country'))?.[1] ?? ''), lists.includes('devices') && DEVICES.find(([d]) => d === get('device'))?.[1]].filter((a): a is string => !!a)
  // Those that can't be used are still shown above, and the figures don't follow them.
  const drawn = filters.problem ? NONE : ofChart(used(filters.group, even))
  const given = { ...filters.given, country: countries }
  const pictured = drawn.items.length ? [...chosen, describe(drawn, given)] : chosen
  const hiddenPictured = drawn.items.length ? [...chosen, every(drawn).some((f) => f.on !== 'country' && f.on !== 'device') ? 'Filtered' : describe(drawn, given)] : chosen
  const waiting = (what: string) => (importing ? `${what} still importing` : `Google hasn’t given ${what.replace(/^./, (c) => c.toLowerCase()).replace(/ are$/, '')}`)
  const undated = chart?.absent && !splits ? noFigures(importing) : ''
  const what = filtered.length ? 'Figures for these filters are' : `${LISTS[by].many}${cut ? ` by ${[get('country') && 'country', get('device') && 'device'].filter(Boolean).join(' and ')}` : ''} are`

  // What narrows the list and isn't one of the filters, as a link can't keep to it.
  const besides = [
    q ? `The search for “${q}”` : '',
    BANDS.filter(([b]) => by === 'queries' && b === get('band')).map(([, label]) => `Position: ${label}`)[0] ?? '',
    even && by !== 'dates' && get('show') ? `Only what is ${get('show')}` : '',
  ].filter(Boolean)
  // The days Google may still change come after the period, on the same chart.
  const marked = data?.search.period ? { start: data.search.period.start, end: chart?.changing?.at(-1)?.day ?? data.search.period.end } : null
  return (
    <Uneven value={!!data?.search.before && !even}><Marked site={site} days={marked}><div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Search Console">{data && <><Dates search={data.search} asked={params} change={(next) => change({ ...next, open: '' })} />{chart && <ShareSite site={site} start={{ type, range: data.search.range || '28', compare: data.search.compare || 'previous', country: get('country'), device: get('device') as LinkShows['device'], ...carried(used(filters.group, even), given, besides) }} />}</>}{fetching.button}</SiteHead>
      {fetching.problem}
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button><ClearFilters filters={filters} change={change} /></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : data.search.state === 'connect' ? (
        <Blank title="See how this site does on Google"><Link to="/settings/sites" className={primary}>Connect Search Console</Link></Blank>
      ) : !chart ? <div className="space-y-3 px-6 max-sm:px-4"><SearchStatus search={data.search} /></div> : (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="@container min-h-0 flex-1 overflow-auto">
              <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
                {error && <Notice tone="over">{error.message}</Notice>}
                <SearchStatus search={data.search} none={!!undated} />
                <div className="flex flex-wrap items-center gap-2">
                  <SearchTypePick types={data.types} value={type} set={(next) => { reset(); change({ ...own, filters: '', type: next === 'web' ? '' : next, open: '', sort: '', direction: '' }) }} />
                  <Pick label="Country" value={get('country')} set={(v) => change({ country: v, open: '' })} options={[['', 'All countries'], ...countries]} className="max-w-[190px]" />
                  {lists.includes('devices') && <Pick label="Device" value={get('device')} set={(v) => change({ device: v, open: '' })} options={[['', 'All devices'], ...DEVICES]} />}
                  <Filters filters={filters} figures compared={even} offer={offer} countries={countries} />
                  <button aria-pressed={analytics} title="Show visits, key events and revenue under the chart" className={`btn max-sm:h-10 ${analytics ? 'bg-accent!' : ''}`} onClick={flipAnalytics}><ChartNoAxesColumn aria-hidden className="size-3.5" />Google Analytics</button>
                  {cut && <button className="btn max-sm:h-10" onClick={() => change({ country: '', device: '', open: '' })}>Clear</button>}
                </div>
                <Chips filters={filters} compared={even} countries={countries} />
                {about.map((said) => <p key={said} className="text-[12.5px] text-muted-foreground">{said}</p>)}
                <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
                  {chart.absent ? (!undated || importing || !data.search.missing) && <Notice>{undated || waiting(filtered.length ? 'Totals for these filters are' : 'Totals for this country and device are')}.</Notice>
                    : <PerformanceChart subject={{ title: 'Google Search performance', site, about: pictured, hiddenAbout: hiddenPictured, notes: rare ? [rare] : [], missing: data.search.missing, old: !fresh || filters.waiting }} measures={measures} now={chart.now} before={chart.before} points={chart.points} changing={chart.changing} period={data.search.period!} compared={data.search.before} height={phone ? 180 : 230} />}
                </div>
                {analytics && <SiteBeside site={site} period={data.search.period!} before={data.search.before} until={chart.changing.at(-1)?.day} narrowed={type !== 'web' || cut || drawn.items.length > 0} height={phone ? 140 : 160} />}
                <div className="max-w-full overflow-x-auto">
                  <span role="group" aria-label="List" className="seg max-sm:flex-wrap">{lists.map((l) => <button key={l} aria-pressed={!apart && by === l} className="max-sm:h-9!" onClick={() => split(l)}>{LISTS[l].many}</button>)}{named && <button aria-pressed={branded} className="max-sm:h-9!" onClick={() => split('branded')}>Branded</button>}{named && <button aria-pressed={hiding} className="max-sm:h-9!" onClick={() => split('anonymized')}>Anonymized</button>}</span>
                </div>
                {!apart && <div className="flex min-h-8 flex-wrap items-center gap-2">
                  {words && (
                    <>
                      <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                        <Search aria-hidden className="size-3.5 flex-none" />
                        <input value={text} onChange={(e) => setText(e.target.value)} placeholder={by === 'pages' ? 'Search URLs' : 'Search queries'} aria-label={by === 'pages' ? 'Search URLs' : 'Search queries'} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                      </label>
                      {even && <Pick label="Show" value={get('show')} set={(v) => change({ show: v, sort: '', direction: '' })} options={[['', `All ${by}`], ['growing', 'Growing'], ['declining', 'Declining']]} />}
                      {by === 'queries' && found?.bands && <Pick label="Position" value={get('band')} set={(v) => change({ band: v })} options={[['', 'Any position'], ...BANDS.map(([b, label]): [string, string] => [b, `${label} (${count(found.bands![b])})`])]} />}
                    </>
                  )}
                  {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: s ? first(s as Sort) : '' })} options={[...(sort ? [] : [['', 'Change in clicks'] as [string, string]]), ...measures.map((m): [string, string] => [m, MEASURES[m]]), ['name', LISTS[by].one]]} />}
                  <ExportMenu path={`/sites/${site.id}/performance`} asked={listed} className="ml-auto max-sm:ml-0" />
                </div>}
                {rows.error && found && <Notice tone="over">{rows.error.message}</Notice>}
                {note && <p className="text-[12.5px] text-muted-foreground">{note}</p>}
              </div>
              {branded ? <Branded site={site} asked={shared} compared={even} filter={canNarrow ? onlyBranded : undefined} changed={() => void reload()} fed={data?.search.days_done ?? 0} /> : hiding ? <Anonymized site={site} asked={shared} show={filters.waiting ? undefined : openPage} fed={data?.search.days_done ?? 0} /> : <div className={rows.fresh ? '' : 'opacity-60'} aria-busy={!rows.fresh}>
                {!found ? (
                  rows.error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{rows.error.message}</p><button className="btn" onClick={() => void rows.reload()}>Try again</button></Blank>
                    : <p className="px-6 pb-6 text-muted-foreground max-sm:px-4">Loading…</p>
                ) : found.absent ? <Blank title={undated || waiting(what)}>{splits && <button className="btn" onClick={() => { filters.reset(); change({ country: '', device: '', filters: '' }) }}>Show everything</button>}</Blank>
                  : found.rows.length === 0 ? <Blank title={narrowed ? `No ${by} match` : 'No figures for these dates'}>{narrowed && <button className="btn" onClick={() => { reset(); change({ ...own, filters: '' }) }}>Clear</button>}</Blank>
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
              </div>}
            </div>
            {found && !apart && <Foot total={found.total} page={found.page} size={found.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />}
          </div>
          {open && by === 'queries' && <QueryPanel site={site} query={open.name} asked={shared} search={data.search} measures={measures} about={pictured} hiddenAbout={hiddenPictured} old={!fresh || filters.waiting} over={over} onOptimize={setOptimizing} close={close} />}
          {open?.page && by === 'pages' && <PagePanel site={site} row={open.page} search={data.search} type={type} named={named} over={over} close={close} onOptimize={() => setOptimizing(open.page)} onKeyword={() => setChoosing(open.page)} />}
        </div>
      )}
      {choosing && data && <KeywordDialog site={site} row={choosing} title={titleOf(choosing, shortAddress(choosing.address, site.home))} search={data.search} close={() => setChoosing(null)} saved={() => void rows.reload()} />}
      {optimizing && rows.data && <OptimizeDialog site={site} row={optimizing} title={titleOf(optimizing, shortAddress(optimizing.address, site.home))} cost={rows.data.cost} paid={rows.data.cost_paid} close={() => setOptimizing(null)} />}
    </div></Marked></Uneven>
  )
}
