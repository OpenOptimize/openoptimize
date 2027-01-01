// One report: its headline, its settings, and the searches or pages behind it. It draws whatever the server
// says a report has, so a new one needs nothing here. Rank tracking alone
// has a way to add to it (decision 0157). See decision 0150.
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { ArrowDown, ArrowUp, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Foot, primary, SiteHead, SortBy } from '@/components/site/bits'
import { Calendar } from '@/components/site/Calendar'
import { Dates } from '@/components/site/Dates'
import { Chips, ClearFilters, Filters, useFilters } from '@/components/site/filters'
import { KeywordDialog } from '@/components/site/Keyword'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { PagePanel } from '@/components/site/PagePanel'
import { Marked } from '@/components/site/Marks'
import { PagesLed } from '@/components/site/PagesLed'
import { QueryPanel } from '@/components/site/QueryPanel'
import { EachDay, FollowSearches, StopFollowing } from '@/components/site/Following'
import { HowWorked, ReportSettings, SaveReport } from '@/components/site/ReportTools'
import { SearchStatus } from '@/components/site/SearchStatus'
import { Stack } from '@/components/site/Stack'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { changed, figure, firstWay, inAddress, shadeOf } from '@/lib/reports'
import { useCan } from '@/lib/session'
import { shortAddress } from '@/lib/sites'
import type { ReportAnswer, ReportColumn, ReportDays, ReportList, ReportRow, ReportStack, SettingValue, Site, SitePageRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const width = (c: ReportColumn, rows: ReportRow[]) => (c.kind === 'text' ? Math.min(170, Math.max(...[c.label, ...rows.map((r) => String(r.values[c.key] ?? ''))].map((said) => said.length)) * 7.5 + 40) : Math.max(c.kind === 'date' ? 116 : 88, c.label.length * 7.5 + 40))

/** Asked for by itself: it is the same for every page and order of the table. */
function Drawn({ site, report, range, settings, held }: { site: string; report: string; range: string; settings: string; held: string }) {
  const asked = new URLSearchParams({ ...(range && { range }), ...(settings && { settings }) }).toString()
  const { data, error, loading, fresh, reload } = useLoad(() => api.get<ReportStack | ReportDays | null>(`/sites/${site}/reports/${report}/chart?${asked}`), [asked, held])
  if (error && !data) return <p className="text-muted-foreground">The chart didn’t load. <button className="underline" onClick={() => void reload()}>Try again</button></p>
  if (!data) return loading ? <p aria-busy className="h-[196px] text-muted-foreground">Loading…</p> : null
  if (error) return <p className="text-muted-foreground">{error.message} <button className="underline" onClick={() => void reload()}>Try again</button></p>
  return <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>{data.kind === 'days' ? <Calendar days={data} /> : <Stack stack={data} />}</div>
}

export function Report() {
  const can = useCan()
  const { key = '' } = useParams()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Reports"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <One key={`${site.id} ${key}`} site={site} report={key} />}</WithSite>
}

function One({ site, report }: { site: Site; report: string }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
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

  const filters = useFilters(site.id, params, change)
  const asked = new URLSearchParams()
  for (const key of ['range', 'settings', 'q', 'sort', 'direction', 'page']) if (get(key)) asked.set(key, get(key))
  if (filters.asked) asked.set('filters', filters.asked)
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<ReportAnswer>(`/sites/${site.id}/reports/${report}?${asked}`), [asked.toString()], moving ? 10_000 : null)
  const importing = data?.search?.importing ?? false
  if (importing !== moving) setMoving(importing)
  const kept = useLoad(() => (get('saved') ? api.get<ReportList>(`/sites/${site.id}/reports`) : Promise.resolve(null)), [get('saved')])
  const saved = kept.data?.saved.find((s) => s.id === get('saved')) ?? null

  // Until then, saving could change the one that is open when a new one was meant.
  const knows = !get('saved') || !kept.loading

  const list = useNarrow(1000)
  const over = useNarrow(1280)
  const open = data?.rows.find((r) => r.id === get('open'))
  const beside = !!open && !over
  const columns = data?.columns ?? []
  const sort = data?.sort ?? ''
  const inks = new Set(columns.filter((c) => c.shaded).map((c) => c.key))
  // Shaded cells sit side by side, so they are all as wide as the longest figure in them needs.
  const longest = Math.max(0, ...(data?.rows ?? []).flatMap((r) => columns.filter((c) => c.shaded).map((c) => figure(r.values[c.key], c.kind).length)))
  const rows = data?.rows ?? []
  const wide = (c: ReportColumn) => (c.shaded ? Math.max(64, longest * 8 + 20) + (sort === c.key ? 14 : 0) : Math.max(width(c, rows), ...(inks.size ? rows.map((r) => figure(r.values[c.key], c.kind).length * 8 + 24) : [])))
  const opener = useRef<HTMLElement | null>(null)
  const show = (row: ReportRow, from: HTMLElement) => {
    opener.current = from
    change({ open: row.id })
  }
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const stopped = (row: ReportRow) => {
    // Another can be open by now. The address knows before the screen is drawn again.
    if (new URLSearchParams(window.location.search).get('open') === row.id) close()
    void reload()
  }
  const set = (settings: Record<string, SettingValue>) => change({ settings: changed(settings, data!.report.settings), open: '' })
  const order = (key: string) => {
    const kind = columns.find((c) => c.key === key)?.kind
    change({ sort: key, direction: sort === key ? (data!.direction === 'asc' ? 'desc' : 'asc') : firstWay(kind) })
  }
  const titled = (row: ReportRow) => (row.on === 'query' ? row.name : row.page ? titleOf(row.page, shortAddress(row.address, site.home)) : shortAddress(row.address, site.home))
  const main = (row: ReportRow) => {
    const title = titled(row)
    const address = row.address && shortAddress(row.address, site.home)
    return (
      <>
        {row.on === 'page' && !row.page ? <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate font-medium hover:underline">{title}</a>
          : <button className={`block w-full text-left font-medium hover:underline ${row.on === 'page' && !list ? 'truncate' : 'line-clamp-2 wrap-anywhere'}`} title={title} aria-expanded={row === open} onClick={(e) => show(row, e.currentTarget)}>{title}</button>}
        {address && address !== title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
      </>
    )
  }
  const step = (row: ReportRow) => row.page && <NextStep row={row.page} title={row.on === 'query' ? `the page for ${row.name}` : titled(row)} onOptimize={() => setOptimizing(row.page)} />
  const sorter = (key: string, label: string, help = '', right = false, shaded = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (data!.direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`${shaded ? 'px-2' : 'px-3'} py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button title={help || undefined} className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => order(key)}>
        {label}{sort === key && (data!.direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const named = data?.on === 'page' ? 'Page' : 'Search'
  const why = open?.why ? (
    <>
      <section><h3 className="mb-1 font-medium">Why it’s here</h3><p className="text-muted-foreground">{open.why}</p></section>
      {open.turns && <PagesLed site={site} turns={open.turns} />}
      {open.follows && data?.search && <EachDay site={site} row={open} search={data.search} />}
    </>
  ) : undefined
  const title = saved?.name ?? data?.report.title ?? 'Report'
  // Again as more is imported, but not for each day of it.
  const held = `${data?.search?.first} ${data?.search?.last} ${importing} ${Math.floor((data?.search?.days_done ?? 0) / 28)}`
  const connect = data?.search?.state === 'connect' && data.report.needs_search

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title={title} back={{ to: `/sites/${site.id}/reports`, label: 'Reports' }}>
        {data?.search?.period && (data.report.dates ? <Dates alone search={data.search} asked={params} change={(next) => change({ ...next, open: '' })} /> : data.over !== '' && <span className="text-muted-foreground max-sm:w-full">{data.over ?? 'Last 28 days'}</span>)}
      </SiteHead>
      {!data ? (
        error ? <Blank title={error.status === 404 ? 'That report isn’t here' : 'This didn’t load'}><p className="text-muted-foreground">{error.message}</p>{error.status === 404 ? <Link to={`/sites/${site.id}/reports`} className="btn">Reports</Link> : error.status === 400 && get('settings') ? <button className="btn" onClick={() => change({ settings: '' })}>Use the usual settings</button> : <button className="btn" onClick={() => void reload()}>Try again</button>}<ClearFilters filters={filters} change={change} /></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : connect ? (
        <Blank title="See what this site’s searches say"><Link to="/settings/sites" className={primary}>Connect Search Console</Link></Blank>
      ) : !data.card ? <div className="space-y-3 px-6 max-sm:px-4"><SearchStatus search={data.search} /></div> : (
        <>
          <div className="flex min-h-0 flex-1">
            <div className="@container min-w-0 flex-1 overflow-auto">
          <div className="sticky left-0 space-y-3 px-6 pb-3 max-sm:px-4">
            {error && <Notice tone="over">{error.message}</Notice>}
            <SearchStatus search={data.search} />
            <div>
              <p className="flex flex-wrap items-baseline gap-x-2"><b className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{figure(data.card.value, data.card.kind)}</b> <span>{data.card.label}</span></p>
              <p className="text-muted-foreground">{data.card.sentence}</p>
            </div>
            {data.report.chart && <Drawn site={site.id} report={report} range={get('range')} settings={get('settings')} held={held} />}
            <div className="flex min-h-8 flex-wrap items-center gap-2">
              <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                <Search aria-hidden className="size-3.5 flex-none" />
                <input value={text} onChange={(e) => setText(e.target.value)} placeholder={`Find a ${named.toLowerCase()}`} aria-label={`Find a ${named.toLowerCase()}`} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
              </label>
              {report === 'rank-tracking' && <FollowSearches site={site.id} done={() => void reload()} />}
              {!!data.report.filters?.length && <Filters filters={filters} figures compared={false} offer={data.report.filters} />}
              <ReportSettings offered={data.report.settings} settings={inAddress(get('settings'), data.report.settings)} set={set} />
              {list && data.rows.length > 0 && <SortBy value={sort} set={(s) => change({ sort: s, direction: firstWay(columns.find((c) => c.key === s)?.kind) })} options={[...columns.map((c): [string, string] => [c.key, c.label]), ['name', named]]} />}
              <SaveReport site={site.id} answer={data} fresh={fresh && knows} saved={saved} done={(s) => { change({ saved: s.id, page: get('page') }); void kept.reload() }} gone={() => change({ saved: '', page: get('page') })} />
              <HowWorked how={data.how} leftOut={data.left_out} />
            </div>
            <Chips filters={filters} compared={false} />
            {filters.asked && <p className="text-[12.5px] text-muted-foreground">Filters choose rows of the table. {data.report.chart ? 'The figure and the chart above are' : 'The figure above is'} for every row.</p>}
          </div>
            <div className={`${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
              {data.rows.length === 0 ? (
                q || filters.asked ? <Blank title="Nothing matches"><button className="btn" onClick={() => { setText(''); filters.reset(); change({ q: '', filters: '' }) }}>Clear</button></Blank>
                  : <Blank title={data.empty}>{data.offer && <button className="btn h-auto! py-2 whitespace-normal!" onClick={() => set(data.offer!.settings)}>{data.offer.label}</button>}</Blank>
              ) : list ? (
                <ul className="divide-y">
                  {data.rows.map((row) => (
                    <li key={row.id} className="flex items-start gap-3 px-6 py-3 max-sm:px-4">
                      <div className="min-w-0 flex-1">
                        {main(row)}
                        <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">{columns.filter((c) => !inks.has(c.key)).map((c) => <span key={c.key}>{c.label} <span className="text-foreground">{figure(row.values[c.key], c.kind)}</span></span>)}</span>
                        {inks.size > 0 && (
                          <span style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${Math.max(44, longest * 7.5 + 6)}px, 1fr))` }} className="mt-2 grid gap-0.5 text-center text-[12.5px] tabular-nums">
                            {columns.filter((c) => inks.has(c.key)).map((c) => (
                              <span key={c.key} className="rounded-[4px] py-0.5" style={{ background: shadeOf(row.shades?.[c.key] ?? 0) }}>
                                <span className="block text-[11px]">{c.label}</span> {figure(row.values[c.key], c.kind)}
                              </span>
                            ))}
                          </span>
                        )}
                      </div>
                      {step(row)}
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="px-3 pb-4">
                  <table className="w-full table-fixed text-left" style={{ minWidth: (inks.size ? 200 : 240) + (beside ? 0 : 116) + columns.reduce((n, c) => n + wide(c), 0) }}>
                    <colgroup><col />{!beside && <col style={{ width: 116 }} />}{columns.map((c) => <col key={c.key} style={{ width: wide(c) }} />)}</colgroup>
                    <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                      <tr>{sorter('name', named)}{!beside && <th scope="col"><span className="sr-only">Next step</span></th>}{columns.map((c) => sorter(c.key, c.label, c.help, c.kind !== 'text', inks.has(c.key)))}</tr>
                    </thead>
                    <tbody>
                      {data.rows.map((row) => (
                        <tr key={row.id} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                          <td className="px-3 py-2.5">{main(row)}</td>
                          {!beside && <td className="px-3 py-2.5 align-middle">{step(row)}</td>}
                          {columns.map((c) => inks.has(c.key)
                            ? <td key={c.key} className="h-px p-px text-right tabular-nums"><span className="block h-full rounded-[4px] px-2 pt-[9px]" style={{ background: shadeOf(row.shades?.[c.key] ?? 0) }}>{figure(row.values[c.key], c.kind)}</span></td>
                            : <td key={c.key} className={`px-3 py-2.5 ${c.kind === 'text' ? '' : 'text-right tabular-nums'}`}>{figure(row.values[c.key], c.kind)}</td>)}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            </div>
            {open?.on === 'query' && data.search && <Marked site={site} days={data.search.period}><QueryPanel site={site} query={open.name} asked={new URLSearchParams({ range: data.search.range, compare: data.search.compare || 'none' }).toString()} search={data.search} measures={['clicks', 'impressions', 'ctr', 'position']} about={[]} hiddenAbout={[]} old={!fresh} over={over} why={why} follow={open.follows ? <StopFollowing key={open.id} site={site.id} search={open.name} page={open.follows.page} done={() => stopped(open)} /> : undefined} onOptimize={setOptimizing} close={close} /></Marked>}
            {open?.on === 'page' && open.page && <PagePanel site={site} row={open.page} search={data.search} over={over} why={why} close={close} onOptimize={() => setOptimizing(open.page)} onKeyword={() => setChoosing(open.page)} />}
          </div>
          <Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />
        </>
      )}
      {choosing && data && <KeywordDialog site={site} row={choosing} title={titleOf(choosing, shortAddress(choosing.address, site.home))} search={data.search} close={() => setChoosing(null)} saved={() => void reload()} />}
      {optimizing && data && <OptimizeDialog site={site} row={optimizing} title={titleOf(optimizing, shortAddress(optimizing.address, site.home))} cost={data.cost} paid={data.cost_paid} close={() => setOptimizing(null)} />}
    </div>
  )
}
