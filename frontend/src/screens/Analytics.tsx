import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ArrowDown, ArrowUp, Download, Search, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Foot, Pick, primary, SiteHead, SortBy, Uneven } from '@/components/site/bits'
import { Dates } from '@/components/site/Dates'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { SearchStatus } from '@/components/site/SearchStatus'
import { VisitChange, VisitFigure, VisitsChart, VisitsPanel } from '@/components/site/Visits'
import { WithSite } from '@/components/site/WithSite'
import { VISITS, visitShown, visitValue } from '@/lib/analytics'
import { api } from '@/lib/api'
import { evenly } from '@/lib/days'
import { countryName } from '@/lib/keywords'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { dayName, plural, shortAddress } from '@/lib/sites'
import type { Site, SitePageRow, VisitCut, VisitList, VisitMeasure, VisitRow, VisitScreen, VisitTable } from '@/lib/types'
import { useImport } from '@/components/ImportNow'
import { useLoad } from '@/lib/useLoad'

const LISTS: Record<VisitList, { many: string; one: string; cut?: VisitCut }> = {
  channels: { many: 'Channels', one: 'Channel', cut: 'channel' }, sources: { many: 'Sources', one: 'Source / medium', cut: 'source' }, ai: { many: 'AI tools', one: 'AI tool', cut: 'ai' }, pages: { many: 'Landing pages', one: 'Landing page' },
  countries: { many: 'Countries', one: 'Country', cut: 'country' }, devices: { many: 'Devices', one: 'Device', cut: 'device' }, events: { many: 'Key events', one: 'Key event', cut: 'event' }, dates: { many: 'Dates', one: 'Date' },
}
const CUTS: Record<VisitCut, string> = { channel: 'Channel', source: 'Source', ai: 'AI tool', country: 'Country', device: 'Device', event: 'Key event' }
const WIDTHS: Record<VisitMeasure, number> = { sessions: 96, new_people: 108, engagement: 112, key_events: 108, revenue: 116 }
const SHARE = 72
/** What Google writes for one it couldn't place. */
const written = (cut: VisitCut | undefined, name: string) => (!name ? (cut === 'ai' ? 'All AI tools' : 'Unknown') : cut === 'country' ? countryName(name) : cut === 'device' ? name.replace(/^./, (c) => c.toUpperCase()) : name)
type Sort = 'name' | VisitMeasure

export function Analytics() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Analytics"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Screen key={site.id} site={site} />}</WithSite>
}

function Screen({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
  const [optimizing, setOptimizing] = useState<SitePageRow | null>(null)
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])

  const cut = Object.keys(CUTS).find((c) => c === get('cut')) as VisitCut | undefined
  const only = cut && written(cut, get('value'))
  const top = new URLSearchParams()
  for (const key of ['range', 'compare', ...(cut ? ['cut', 'value'] : [])]) if (get(key)) top.set(key, get(key))
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<VisitScreen>(`/sites/${site.id}/visits?${top}`), [top.toString()], moving ? 10_000 : null)
  const importing = data?.search.importing ?? false
  const updating = importing || !!data?.search.updating
  if (updating !== moving) setMoving(updating)
  const fetching = useImport(`/sites/${site.id}/analytics/import`, {}, data?.search, reload)

  const chart = data?.chart ?? null
  const lists = data?.lists ?? []
  const by = lists.find((l) => l === get('by')) ?? lists[0] ?? 'channels'
  const about = LISTS[by]
  const events = by === 'events' || cut === 'event'
  const measures: VisitMeasure[] = events ? ['key_events'] : data?.measures ?? []
  const counted = events ? 'key_events' : 'sessions'
  const words = by === 'pages' || by === 'sources' || by === 'events'
  const even = evenly(data?.search)
  const table = new URLSearchParams(top)
  table.set('by', by)
  if (words) for (const key of ['q', 'show']) if (get(key)) table.set(key, get(key))
  // One another list was in the order of can be one this list doesn't have.
  const asked = get('sort') as Sort
  const sort: Sort | '' = asked === 'name' || measures.includes(asked as VisitMeasure) ? asked : by === 'dates' ? 'name' : words && get('show') && even ? '' : counted
  const first = (s: Sort) => (s === 'name' && by !== 'dates' ? 'asc' : 'desc')
  const direction = sort === asked && get('direction') ? get('direction') : sort ? first(sort) : ''
  if (sort) {
    table.set('sort', sort)
    table.set('direction', direction)
  }
  const listed = table.toString()
  if (get('page')) table.set('page', get('page'))
  const rows = useLoad(() => (chart ? api.get<VisitTable>(`/sites/${site.id}/visits/table?${table}`) : Promise.resolve(null)), [table.toString(), !!chart, data?.search.days_done])

  const list = useNarrow(1000)
  const over = useNarrow(1280)
  const phone = useNarrow(640)
  const found = rows.data?.by === by ? rows.data : null
  const open = by === 'pages' ? found?.rows.find((r) => r.name === get('open')) : undefined
  const beside = !!open && !over
  const columns = measures.filter((m) => !beside || (m !== 'new_people' && m !== 'engagement'))
  const shares = by !== 'dates' && !beside && !!found?.whole
  const opener = useRef<HTMLElement | null>(null)
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const split = (more: Record<string, string>) => {
    setText('')
    change({ q: '', show: '', sort: '', direction: '', open: '', ...more })
  }
  const titled = (row: VisitRow): string => {
    if (by === 'dates') return dayName(row.name, true)
    if (by !== 'pages') return written(about.cut, row.name)
    return row.page ? titleOf(row.page, shortAddress(row.address, site.home)) : shortAddress(row.address, site.home)
  }
  const main = (row: VisitRow) => {
    const title = titled(row)
    if (by === 'dates') return <span className="font-medium">{title}</span>
    if (about.cut) return <button className="block w-full text-left font-medium wrap-anywhere hover:underline" title={`Show only ${title}`} onClick={() => split({ by: 'pages', cut: about.cut!, value: row.name })}>{title}</button>
    const address = shortAddress(row.address, site.home)
    return (
      <>
        <button className="block w-full truncate text-left font-medium hover:underline" title={title} aria-expanded={row === open} onClick={(e) => { opener.current = e.currentTarget; change({ open: row.name }) }}>{title}</button>
        {address !== title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
      </>
    )
  }
  const step = (row: VisitRow) => row.page && <NextStep row={row.page} title={titled(row)} onOptimize={() => setOptimizing(row.page)} />
  const share = (row: VisitRow) => `${((100 * (row.now[counted] ?? 0)) / found!.whole).toFixed(1)}%`
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} title={key === 'name' ? undefined : VISITS[key].why} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )

  const narrowed = words && (!!q || (even && !!get('show')))
  const many = by === 'ai' ? 'AI tools' : about.many.toLowerCase()
  const clear = <button className="btn" onClick={() => split({ cut: '', value: '' })}>Show everything</button>
  const absent = found?.refused ? `Google won’t split this site’s figures by ${by === 'ai' ? 'source' : about.one.toLowerCase()}` : importing ? `${about.many} are still importing` : `Google hasn’t given ${many} for these dates`

  return (
    <Uneven value={!!data?.search.before && !even}><div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Analytics">{chart && <Link to={`/sites/${site.id}/analytics/not-found`} className="btn max-sm:h-10">Pages not found</Link>}{data && <Dates search={data.search} asked={params} change={(next) => change({ ...next, open: '' })} />}{fetching.button}</SiteHead>
      {fetching.problem}
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : data.search.state === 'connect' ? (
        <Blank title="See what people do on this site"><Link to="/settings/sites" className={primary}>Connect Google Analytics</Link></Blank>
      ) : !chart ? <div className="space-y-3 px-6 max-sm:px-4"><SearchStatus search={data.search} /></div> : (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="@container min-h-0 flex-1 overflow-auto">
              <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
                {error && <Notice tone="over">{error.message}</Notice>}
                <SearchStatus search={data.search} />
                {cut && (
                  <button className="btn max-w-full max-sm:h-10" aria-label={`Stop showing only ${only}`} onClick={() => split({ cut: '', value: '' })}>
                    <span className="font-normal text-muted-foreground">{CUTS[cut]}</span><span className="truncate">{only}</span><X aria-hidden className="size-3.5 flex-none" />
                  </button>
                )}
                <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
                  {chart.absent ? <Notice>{importing ? 'These totals are still importing.' : 'Google hasn’t given these totals.'}</Notice>
                    : <VisitsChart measures={data.measures} now={chart.now} before={chart.before} points={chart.points} changing={chart.changing} period={data.search.period!} compared={data.search.before} currency={data.currency} height={phone ? 180 : 230} />}
                </div>
                <LeftOut data={data} importing={importing} />
                <div className="max-w-full overflow-x-auto">
                  <span role="group" aria-label="List" className="seg max-sm:flex-wrap">{lists.map((l) => <button key={l} aria-pressed={by === l} className="max-sm:h-9!" onClick={() => split({ by: l })}>{LISTS[l].many}</button>)}</span>
                </div>
                <div className="flex min-h-8 flex-wrap items-center gap-2">
                  {words && (
                    <>
                      <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                        <Search aria-hidden className="size-3.5 flex-none" />
                        <input value={text} onChange={(e) => setText(e.target.value)} placeholder={`Search ${many}`} aria-label={`Search ${many}`} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                      </label>
                      {even && <Pick label="Show" value={get('show')} set={(v) => change({ show: v, sort: '', direction: '' })} options={[['', `All ${many}`], ['growing', 'Growing'], ['declining', 'Declining']]} />}
                    </>
                  )}
                  {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: s ? first(s as Sort) : '' })} options={[...(sort ? [] : [['', `Change in ${VISITS[counted].label.toLowerCase()}`] as [string, string]]), ...measures.map((m): [string, string] => [m, VISITS[m].label]), ['name', about.one]]} />}
                  {!found?.absent && <a className="btn ml-auto max-sm:ml-0 max-sm:h-10" href={`/api/sites/${site.id}/visits.csv?${listed}`} download><Download aria-hidden className="size-3.5" />Export</a>}
                </div>
                {(by === 'ai' || cut === 'ai') && (
                  <p className="text-[12.5px] text-muted-foreground">
                    Visits from a link in an AI tool’s answer. Many are missing: apps and copied links often don’t say where a visit came from, so Google counts those as Direct. Visits from Google’s own AI Overviews and AI Mode are in Organic Search.
                    {by === 'ai' && !cut && !!found?.rows.length && <> <button className="font-medium text-foreground underline underline-offset-2" onClick={() => split({ by: 'ai', cut: 'ai', value: '' })}>See all AI tools over time</button></>}
                  </p>
                )}
                {rows.error && found && <Notice tone="over">{rows.error.message}</Notice>}
                {found && !found.absent && found.missing > 0 && !importing && <p className="text-[12.5px] text-muted-foreground">{plural(found.missing, 'day')} of this list {found.missing === 1 ? 'is' : 'are'} missing{data.search.before ? ', counting the dates it is compared with' : ''}, so its figures can be too low.</p>}
              </div>
              <div className={rows.fresh ? '' : 'opacity-60'} aria-busy={!rows.fresh}>
                {!found ? (
                  rows.error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{rows.error.message}</p><button className="btn" onClick={() => void rows.reload()}>Try again</button></Blank>
                    : <p className="px-6 pb-6 text-muted-foreground max-sm:px-4">Loading…</p>
                ) : found.absent ? <Blank title={absent}>{cut && clear}</Blank>
                  : found.rows.length === 0 ? (
                    <Blank title={narrowed ? `No ${many} match` : by === 'events' ? 'No key events on these dates' : by === 'ai' ? 'No visits from AI tools on these dates' : 'No visits on these dates'}>
                      {narrowed ? <button className="btn" onClick={() => split({})}>Clear</button> : by === 'events' ? <p className="text-muted-foreground">Mark an event as a key event in Google Analytics to count it here.</p> : cut && clear}
                    </Blank>
                  ) : list ? (
                    <ul className="divide-y">
                      {found.rows.map((row) => (
                        <li key={row.name} className="flex items-start gap-3 px-6 py-3 max-sm:px-4">
                          <div className="min-w-0 flex-1">
                            {main(row)}
                            <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                              {measures.map((m) => row.now[m] !== null && (
                                <span key={m}>{VISITS[m].label} {visitShown(visitValue(row.now, m), m, data.currency)}{m === counted && row.before && <> <VisitChange now={row.now} before={row.before} of={m} currency={data.currency} /></>}</span>
                              ))}
                            </span>
                          </div>
                          {step(row)}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="px-3 pb-4">
                      <table className="w-full table-fixed text-left" style={{ minWidth: 220 + (by === 'pages' && !beside ? 116 : 0) + (shares ? SHARE : 0) + columns.reduce((n, m) => n + WIDTHS[m], 0) }}>
                        <colgroup><col />{by === 'pages' && !beside && <col style={{ width: 116 }} />}{columns.map((m) => <col key={m} style={{ width: WIDTHS[m] }} />)}{shares && <col style={{ width: SHARE }} />}</colgroup>
                        <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                          <tr>
                            {sorter('name', about.one)}{by === 'pages' && !beside && <th scope="col"><span className="sr-only">Next step</span></th>}{columns.map((m) => sorter(m, VISITS[m].label, true))}
                            {shares && <th scope="col" title={`Of the ${visitShown(found.whole, counted)} ${VISITS[counted].label.toLowerCase()} in this whole list`} className="px-3 py-2 text-right font-medium">Share</th>}
                          </tr>
                        </thead>
                        <tbody>
                          {found.rows.map((row) => (
                            <tr key={row.name} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                              <td className="px-3 py-2.5">{main(row)}</td>
                              {by === 'pages' && !beside && <td className="px-3 py-2.5 align-middle">{step(row)}</td>}
                              {columns.map((m) => <td key={m} className="px-3 py-2.5 text-right tabular-nums"><VisitFigure now={row.now} before={row.before} of={m} currency={data.currency} /></td>)}
                              {shares && <td className="px-3 py-2.5 text-right tabular-nums text-muted-foreground">{share(row)}</td>}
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
          {open && <VisitsPanel site={site} row={open} search={data.search} cut={only ?? ''} over={over} close={close} onOptimize={() => setOptimizing(open.page)} />}
        </div>
      )}
      {optimizing && rows.data && <OptimizeDialog site={site} row={optimizing} title={titleOf(optimizing, shortAddress(optimizing.address, site.home))} cost={rows.data.cost} paid={rows.data.cost_paid} close={() => setOptimizing(null)} />}
    </div></Uneven>
  )
}

/** Why these aren't what Google Analytics shows. What makes a total wrong is in the open, and the rest a press away. */
function LeftOut({ data, importing }: { data: VisitScreen; importing: boolean }) {
  const left = data.left_out
  if (!left) return null
  const days = (n: number) => plural(n, 'day')
  const both = data.search.before ? ', counting the dates these are compared with' : ''
  const reasons = [
    left.nowhere > 0 && `Google didn’t say which page ${plural(left.nowhere, 'visit')} began on, so ${left.nowhere === 1 ? 'it isn’t' : 'they aren’t'} counted.`,
    left.held_back > 0 && `On ${days(left.held_back)}${both}${both && ','} Google held back small figures so nobody can be recognized.`,
    left.rolled_up > 0 && `On ${days(left.rolled_up)}${both}${both && ','} Google put its smallest rows together as “(other)”.`,
    left.sampled > 0 && `Google worked out ${days(left.sampled)}${both}${both && ','} from a sample of visits.`,
  ].filter((r): r is string => !!r)
  return (
    <>
      {data.measures.includes('revenue') && data.revenue_unknown === 'hidden' && <Notice>Some revenue is unknown, because the connected Google account isn’t allowed to see it.<Link to="/settings/sites" className="ml-1.5 font-semibold underline underline-offset-2">Open settings</Link></Notice>}
      {data.measures.includes('revenue') && data.revenue_unknown === 'currencies' && <Notice>Revenue on these dates is in more than one currency, so it isn’t added up or compared.</Notice>}
      {left.short > 0 && !importing && <Notice>On {days(left.short)}{both}{both && ','} figures came in for only some of this site’s properties, so totals can be too low.</Notice>}
      {reasons.length > 0 && (
        <details className="text-[12.5px] text-muted-foreground">
          <summary className="w-fit cursor-pointer hover:text-foreground">Why Google Analytics can show other totals</summary>
          <ul className="mt-1.5 list-disc space-y-1 pl-5">{reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        </details>
      )}
    </>
  )
}
