// Whether Google has a site's pages in its index: over time, why not, and page by page (decision 0196).
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ArrowDown, ArrowUp, Search, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Foot, Pick, primary, SiteHead, SortBy } from '@/components/site/bits'
import { Explain } from '@/components/site/Explain'
import { IndexChart } from '@/components/site/IndexChart'
import { IndexPanel } from '@/components/site/IndexPanel'
import { Marked } from '@/components/site/Marks'
import { Sitemaps } from '@/components/site/Sitemaps'
import { WithSite } from '@/components/site/WithSite'
import { api, ApiError } from '@/lib/api'
import { shortDate } from '@/lib/format'
import { leftFor, leftToday, named, NEEDS, PROBLEMS, roundOf, roundWhy, STATUS } from '@/lib/indexing'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, plural, shortAddress } from '@/lib/sites'
import type { IndexChecking, IndexList, IndexNeed, IndexNow, IndexRow, IndexStatus, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

type Sort = 'title' | 'reason' | 'clicks' | 'crawled' | 'checked' | 'changed'
const COLUMNS: [Sort, string, number][] = [['reason', 'Google says', 210], ['clicks', 'Clicks', 80], ['crawled', 'Last crawled', 112]]
const MORE: [Sort, string][] = [['checked', 'Last checked'], ['changed', 'Last changed']]
const first = (sort: Sort) => (['title', 'reason', 'crawled', 'checked'].includes(sort) ? 'asc' : 'desc')
const act = 'ml-1.5 font-semibold underline underline-offset-2'
const said = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')

export function Indexing() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Indexing"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Screen key={site.id} site={site} />}</WithSite>
}

const going = (now: IndexNow | null) => now?.state === 'queued' || now?.state === 'running'

function Screen({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
  const [ticked, setTicked] = useState<ReadonlyMap<string, string>>(new Map())
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [moving, setMoving] = useState(false)
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])
  const asked = new URLSearchParams()
  for (const key of ['q', 'status', 'reason', 'need', 'sitemap', 'sort', 'direction', 'page']) if (get(key)) asked.set(key, get(key))
  const base = `/sites/${site.id}/google-index`
  const every = moving ? 4000 : null
  // Slower between turns, as the next one starts by itself.
  const [on, setOn] = useState(false)
  const check = useLoad(() => api.get<IndexChecking>(base), [], every ?? (on ? 30_000 : null))
  const pages = useLoad(() => api.get<IndexList>(`${base}/pages?${asked}`), [asked.toString()], every)
  const state = check.data
  const data = pages.data
  const active = !!state && (state.checking || going(state.now))
  if (active !== moving) setMoving(active)
  if (state && (state.state === 'on') !== on) setOn(state.state === 'on')
  const reloading = useRef(pages.reload)
  reloading.current = pages.reload
  // The last answers can come after the list was last loaded, and a short turn can begin and end between two looks.
  const stands = state && [active, state.checked, state.indexed, ...state.properties.map((p) => p.checked_today)].join()
  const was = useRef(stands)
  useEffect(() => {
    if (was.current && was.current !== stands && !active) void reloading.current()
    was.current = stands
  }, [stands, active])
  // What is chosen is always in the list as it is narrowed now, on this page of it or another.
  const narrowed = [q, get('status'), get('reason'), get('need'), get('sitemap')].join('\n')
  const before = useRef(narrowed)
  if (before.current !== narrowed) {
    before.current = narrowed
    if (ticked.size > 0) setTicked(new Map())
  }

  const list = useNarrow(1000)
  const over = useNarrow(1280)
  const phone = useNarrow(640)
  // A page can leave a narrowed list just as its answer comes. Its panel stays.
  const last = useRef<IndexRow | undefined>(undefined)
  const open = data?.rows.find((r) => r.id === get('open')) ?? (last.current?.id === get('open') ? last.current : undefined)
  last.current = open
  const beside = !!open && !over
  const columns = COLUMNS.filter(([c]) => c !== 'clicks' || state?.has_figures)
  const usual: Sort = state?.has_figures ? 'clicks' : 'title'
  const sort = (get('sort') || usual) as Sort
  const direction = get('direction') || first(sort)
  const opener = useRef<HTMLElement | null>(null)
  const show = (row: IndexRow, from: HTMLElement) => {
    opener.current = from
    change({ open: row.id })
  }
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const tick = (rows: IndexRow[], on: boolean) => setTicked((old) => {
    const next = new Map(old)
    for (const row of rows) {
      if (on) next.set(row.id, row.site_url)
      else next.delete(row.id)
    }
    return next
  })
  const send = async (work: () => Promise<IndexChecking>) => {
    setBusy(true)
    setProblem('')
    try {
      check.set(await work())
      void pages.reload()
      setBusy(false)
      return true
    } catch (e) {
      setProblem(said(e))
      setBusy(false)
      return false
    }
  }
  const automatic = (on: boolean) => send(() => api.put<IndexChecking>(`${base}/automatic`, { on }))
  const checkNow = async (ids: string[]) => {
    if (!await send(() => api.post<IndexChecking>(`${base}/check`, { pages: ids }))) return
    // Those ticked for something else stay when one page is checked from its panel.
    setTicked((old) => new Map([...old].filter(([id]) => !ids.includes(id))))
  }
  const clear = () => {
    setText('')
    change({ q: '', status: '', reason: '', need: '', sitemap: '' })
  }
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const box = (row: IndexRow, title: string, look: string) => <input type="checkbox" aria-label={`Select ${title}`} className={`${look} size-4 flex-none accent-(--brand)`} disabled={!row.site_url} title={row.site_url ? undefined : 'In none of the site’s Search Console properties'} checked={ticked.has(row.id)} onChange={(e) => tick([row], e.target.checked)} />
  const need = NEEDS[get('need') as IndexNeed]?.[0]
  const failed = check.error && !state ? check.error : pages.error && !data ? pages.error : null
  const wrong = [...new Set((state?.properties ?? []).map((p) => p.problem))].filter((p) => p !== '')
  const { left, fits } = state && ticked.size > 0 ? leftToday(state, [...ticked.values()]) : { left: 0, fits: false }
  const able = data?.rows.filter((r) => r.site_url) ?? []
  const elsewhere = [...ticked.keys()].filter((id) => !data?.rows.some((r) => r.id === id)).length
  const maps = get('view') === 'sitemaps'
  const views = (
    <span className="seg" role="group" aria-label="Show">
      {([['', 'Pages'], ['sitemaps', 'Sitemaps']] as const).map(([v, label]) => <button key={v} aria-pressed={get('view') === v} onClick={() => change({ view: v, open: '' })}>{label}</button>)}
    </span>
  )
  const started = !!state && (state.state === 'on' || state.checked > 0 || !!state.now)

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Indexing">
        {started && state.state === 'on' && <button className="btn max-sm:h-10" disabled={busy} onClick={() => void automatic(false)}>Stop checking</button>}
        {started && state.state === 'off' && <button className={primary} disabled={busy} onClick={() => void automatic(true)}>Start checking</button>}
      </SiteHead>
      {!state || !data ? (
        failed ? <Blank title="This didn’t load"><p className="text-muted-foreground">{failed.message}</p><button className="btn" onClick={() => { void check.reload(); void pages.reload() }}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : state.state === 'connect' && !started ? (
        <Blank title="See which pages Google has indexed"><Link to="/settings/sites" className={primary}>Connect Search Console</Link></Blank>
      ) : state.pages === 0 ? (
        <Blank title="Find this site’s pages first"><Link to={`/sites/${site.id}/pages`} className={primary}>Open Pages</Link></Blank>
      ) : !started ? (
        <Blank title="See which pages Google has indexed">
          <div className="max-w-[420px] space-y-1 text-muted-foreground"><p>Google is asked about your pages in turn, and every change is kept.</p><p>{roundOf(state)}<Explain of="how long it takes">{roundWhy(state)}</Explain></p></div>
          {problem && <Notice tone="over">{problem}</Notice>}
          <button className={primary} disabled={busy} onClick={() => void automatic(true)}>Start checking</button>
        </Blank>
      ) : maps ? (
        <div className="min-h-0 flex-1 overflow-auto">
          <div className="sticky left-0 px-6 pb-4 max-sm:px-4">{views}</div>
          <Sitemaps site={site} narrow={list} show={(sitemap, status) => { setText(''); change({ view: '', sitemap: sitemap.id, status, q: '', reason: '', need: '' }) }} />
        </div>
      ) : (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="@container min-h-0 flex-1 overflow-auto">
              <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
                {views}
                {(check.error || pages.error) && <Notice tone="over">{(check.error ?? pages.error)!.message}</Notice>}
                {problem && <Notice tone="over">{problem}</Notice>}
                {wrong.map((p) => <Notice key={p} tone={p === 'quota' || p === 'unreachable' ? 'low' : 'over'}>{PROBLEMS[p]}{p !== 'quota' && p !== 'unreachable' && <Link to={p === 'connect' || p === 'reconnect' ? '/settings/integrations' : '/settings/sites'} className={act}>Open settings</Link>}</Notice>)}
                {state.state === 'connect' && <Notice>This site has no Search Console property, so pages can’t be checked.<Link to="/settings/sites" className={act}>Connect</Link></Notice>}
                {state.now && <Now now={state.now} />}
                <div className="grid gap-4 @[900px]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
                  <Totals site={site} state={state} data={data} height={phone ? 140 : 170} />
                  <Reasons data={data} picked={get('reason')} pick={(reason, status) => change({ reason, status, need: '' })} />
                </div>
                <Attention data={data} picked={get('need')} pick={(need) => change({ need, reason: '', status: '' })} />
                <div className="flex min-h-8 flex-wrap items-center gap-2">
                  {ticked.size > 0 ? (
                    <>
                      <b className="mr-1 font-semibold" role="status">{count(ticked.size)} selected{elsewhere > 0 && `, ${count(elsewhere)} not on this page`}</b>
                      <button className={primary} disabled={busy || going(state.now) || !fits} onClick={() => void checkNow([...ticked.keys()])}>Check now</button>
                      <span className="tabular-nums text-muted-foreground">{plural(left, 'check')} left today</span>
                      <button aria-label="Clear selection" className="tool tool-touch" onClick={() => setTicked(new Map())}><X className="size-4" /></button>
                    </>
                  ) : (
                    <>
                      <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                        <Search aria-hidden className="size-3.5 flex-none" />
                        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search pages" aria-label="Search pages" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                      </label>
                      <Pick label="Status" value={get('status')} set={(status) => change({ status, reason: '', need: '' })} options={[['', 'Any status'], ...(Object.keys(STATUS) as IndexStatus[]).map((s): [string, string] => [s, `${STATUS[s]} (${count(data.counts[s === 'not-indexed' ? 'not_indexed' : s])})`])]} />
                      {get('reason') && <button className="btn min-w-0 max-sm:h-10" onClick={() => change({ reason: '' })} aria-label={`Show every reason, not only ${get('reason')}`}><span className="truncate">{get('reason')}</span><X aria-hidden className="size-3.5 flex-none" /></button>}
                      {get('sitemap') && <button className="btn min-w-0 max-sm:h-10" onClick={() => change({ sitemap: '' })} aria-label={`Show every page, not only those in ${data.sitemap || 'this sitemap'}`}><span className="truncate">{data.sitemap ? `In ${shortAddress(data.sitemap, site.home)}` : 'In a sitemap that has gone'}</span><X aria-hidden className="size-3.5 flex-none" /></button>}
                      {need && <button className="btn min-w-0 max-sm:h-10" onClick={() => change({ need: '' })} aria-label={`Show every page, not only ${need}`}><span className="truncate">{need}</span><X aria-hidden className="size-3.5 flex-none" /></button>}
                      {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: first(s as Sort) })} options={[...columns.map(([c, label]): [string, string] => [c, label]), ...MORE, ['title', 'Title']]} />}
                    </>
                  )}
                </div>
              </div>
              <div className={pages.fresh ? '' : 'opacity-60'} aria-busy={!pages.fresh}>
                {data.rows.length === 0 ? <Blank title="No pages match"><button className="btn" onClick={clear}>Clear</button></Blank> : list ? (
                  <ul className="divide-y">
                    {data.rows.map((row) => {
                      const address = shortAddress(row.address, site.home)
                      const title = row.title || address
                      return (
                        <li key={row.id} className="flex items-start gap-3 px-6 py-3 max-sm:px-4">
                          {box(row, title, 'mt-0.5')}
                          <button className="min-w-0 flex-1 text-left" onClick={(e) => show(row, e.currentTarget)}>
                            <span className="line-clamp-2 wrap-anywhere font-medium">{title}</span>
                            {row.title && <span className="block truncate text-[12.5px] text-muted-foreground">{address}</span>}
                            <span className="mt-0.5 block"><Said row={row} /></span>
                            <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                              {row.clicks !== null && <span>{plural(row.clicks, 'click')}</span>}
                              {row.checked && <span>{row.crawled ? `crawled ${shortDate(row.crawled)}` : 'never crawled'}</span>}
                              {row.google_address && <span className="wrap-anywhere">Google shows {shortAddress(row.google_address, site.home)}</span>}
                              {row.rich_types.length > 0 && <span>{row.rich_types.join(', ')}</span>}
                            </span>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                ) : (
                  <div className="px-3 pb-4">
                    <table className="w-full table-fixed text-left" style={{ minWidth: 276 + columns.reduce((n, c) => n + c[2], 0) + (beside ? 0 : 330) }}>
                      <colgroup><col style={{ width: 36 }} /><col />{columns.map(([c, , width]) => <col key={c} style={{ width }} />)}{!beside && <><col style={{ width: 180 }} /><col style={{ width: 150 }} /></>}</colgroup>
                      <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                        <tr>
                          <th scope="col" className="pl-3"><input type="checkbox" aria-label="Select every page listed" className="block size-4 accent-(--brand)" disabled={able.length === 0} checked={able.length > 0 && able.every((r) => ticked.has(r.id))} onChange={(e) => tick(able, e.target.checked)} /></th>
                          {sorter('title', 'Page')}{columns.map(([c, label]) => sorter(c, label, c !== 'reason'))}
                          {!beside && <><th scope="col" className="px-3 py-2 font-medium">Google’s address</th><th scope="col" className="px-3 py-2 font-medium">Rich results</th></>}
                        </tr>
                      </thead>
                      <tbody>
                        {data.rows.map((row) => {
                          const address = shortAddress(row.address, site.home)
                          const title = row.title || address
                          return (
                            <tr key={row.id} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                              <td className="pl-3 pt-3">{box(row, title, 'block')}</td>
                              <td className="px-3 py-2.5">
                                <button className="block w-full truncate text-left font-medium hover:underline" title={title} aria-expanded={row === open} onClick={(e) => show(row, e.currentTarget)}>{title}</button>
                                {row.title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
                              </td>
                              {columns.map(([c]) => c === 'reason' ? <td key={c} className="px-3 py-2.5"><Said row={row} /></td>
                                : c === 'clicks' ? <td key={c} className="px-3 py-2.5 text-right tabular-nums">{row.clicks === null ? '–' : count(row.clicks)}</td>
                                  : <td key={c} className="px-3 py-2.5 text-right tabular-nums">{row.crawled ? shortDate(row.crawled) : row.checked ? 'Never' : '–'}</td>)}
                              {!beside && (
                                <>
                                  <td className="px-3 py-2.5">{row.google_address ? <span title={row.google_address} className="line-clamp-2 wrap-anywhere">{shortAddress(row.google_address, site.home)}</span> : <span className="text-muted-foreground">{row.status === 'indexed' ? 'Same' : '–'}</span>}</td>
                                  <td className="px-3 py-2.5">{row.rich_types.length > 0 ? <><span className="line-clamp-2">{row.rich_types.join(', ')}</span>{row.rich === 'FAIL' && <span className="block text-[12.5px] text-over">{named('FAIL')}</span>}</> : <span className="text-muted-foreground">{row.crawled ? 'None' : '–'}</span>}</td>
                                </>
                              )}
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
            <Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />
          </div>
          {open && <IndexPanel site={site} row={open} over={over} busy={busy || going(state.now) || leftFor(state, open.site_url) < 1} every={every} problem={problem} now={state.now && <Now now={state.now} />} onCheck={open.site_url ? () => void checkNow([open.id]) : undefined} close={close} />}
        </div>
      )}
    </div>
  )
}

/** Google's own words, or that it hasn't been asked. */
function Said({ row }: { row: IndexRow }) {
  if (row.status === 'unknown') return <span className="text-muted-foreground">{row.checked ? row.reason || STATUS.unknown : 'Not checked yet'}</span>
  return <><span className={row.status === 'indexed' ? '' : 'font-medium text-over'}>{row.reason || STATUS[row.status]}</span>{row.dropped && <span className="block text-[12.5px] text-muted-foreground">Dropped out {shortDate(row.dropped)}</span>}</>
}

function Totals({ site, state, data, height }: { site: Site; state: IndexChecking; data: IndexList; height: number }) {
  const { waiting } = state
  return (
    <section aria-label="Indexed pages" className="min-w-0 rounded-[12px] border p-4">
      <h2 className="flex items-center font-medium text-muted-foreground">
        Indexed pages
        <Explain of="indexed pages">
          <p>Pages in Google’s index when it was last asked about each. A page Google hasn’t been asked about isn’t counted either way.</p>
          <p>{roundOf(state)} {roundWhy(state)}</p>
          {state.outside > 0 && <p>{plural(state.outside, 'page')} can’t be checked, as none of the site’s Search Console properties has them.</p>}
        </Explain>
      </h2>
      <div className="mb-3 flex flex-wrap items-baseline gap-x-2">
        <b className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{state.checked ? count(state.indexed) : '–'}</b>
        <span className="tabular-nums text-muted-foreground">of {count(state.checked)} checked{waiting > 0 ? `, ${count(waiting)} to go` : ''}</span>
      </div>
      {data.days.length > 0 ? <Marked site={site} days={{ start: data.days[0]!.day, end: data.days.at(-1)!.day }}><IndexChart days={data.days} height={height} /></Marked> : <p className="py-6 text-muted-foreground">{state.checking ? 'Checking the first pages…' : 'The first check starts soon.'}</p>}
    </section>
  )
}

function Reasons({ data, picked, pick }: { data: IndexList; picked: string; pick: (reason: string, status: string) => void }) {
  return (
    <section aria-label="What Google says" className="flex max-h-[330px] min-w-0 flex-col rounded-[12px] border py-4">
      <h2 className="px-4 pb-1 font-medium text-muted-foreground">What Google says</h2>
      {data.reasons.length === 0 ? <p className="px-4 py-2.5 text-muted-foreground">Nothing yet</p> : (
        <ul className="min-h-0 overflow-y-auto px-2">
          {data.reasons.map((r) => (
            <li key={`${r.reason}${r.indexed}`} className={`flex items-center rounded-lg ${r.reason && picked === r.reason ? 'bg-muted' : 'hover:bg-muted'}`}>
              <button aria-pressed={!!r.reason && picked === r.reason} className="flex min-w-0 flex-1 items-center gap-2 px-2 py-2 text-left" onClick={() => (r.reason ? pick(picked === r.reason ? '' : r.reason, '') : pick('', r.indexed ? 'indexed' : 'not-indexed'))}>
                <span aria-hidden className={`size-1.5 flex-none rounded-full ${r.indexed ? 'bg-good' : 'bg-over'}`} />
                <span className="min-w-0 flex-1">{r.reason || (r.indexed ? STATUS.indexed : STATUS['not-indexed'])}</span>
                <b className="font-semibold tabular-nums">{count(r.pages)}</b>
              </button>
              {r.meaning ? <Explain of={r.reason}>{r.meaning}</Explain> : <span className="w-6 max-sm:w-9" />}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** What wants looking at. Those with no pages are left out, and one that can't be counted says why. */
function Attention({ data, picked, pick }: { data: IndexList; picked: string; pick: (need: string) => void }) {
  if (data.counts.indexed + data.counts.not_indexed === 0) return null
  const found = data.needs.filter((n) => n.pages !== 0)
  const why = (need: IndexNeed, figures: boolean) => (figures ? 'It needs Search Console figures, and none have come in yet.' : `${need === 'clicks-no-sitemap' ? 'Some pages with clicks' : 'Some of these pages'} were found since the site’s sitemap was last read, or it couldn’t be read, or there is none.`)
  return (
    <section aria-label="Needs attention" className="rounded-[12px] border py-4">
      <h2 className="px-4 pb-1 font-medium text-muted-foreground">Needs attention</h2>
      {found.length === 0 ? <p className="px-4 pt-1">Nothing right now</p> : (
        <ul className="grid gap-x-4 px-2 @[700px]:grid-cols-2 @[1050px]:grid-cols-3">
          {found.map(({ need, pages, least, figures }) => {
            const [label, meaning] = NEEDS[need]
            return (
              <li key={need} className={`flex items-center rounded-lg ${picked === need ? 'bg-muted' : pages === null ? '' : 'hover:bg-muted'}`}>
                <button disabled={pages === null} aria-pressed={picked === need} className="flex min-w-0 flex-1 items-center gap-2 px-2 py-2 text-left" onClick={() => pick(picked === need ? '' : need)}>
                  <span className={`min-w-0 flex-1 ${pages === null ? 'text-muted-foreground' : ''}`}>{label}</span>
                  <b className="font-semibold tabular-nums">{pages === null ? '–' : `${count(pages)}${least ? '+' : ''}`}</b>
                </button>
                <Explain of={label}>{pages !== null && <p>{meaning}</p>}{(pages === null || least) && <p className={pages === null ? '' : 'mt-2'}>{pages === null ? 'Not known. ' : 'There may be more. '}{why(need, figures)}{!figures && ' To read it again, open Pages, then More, then Find new pages.'}</p>}</Explain>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

function Now({ now }: { now: IndexNow }) {
  if (now.state === 'failed') return <Notice tone="over">{now.error}{now.done > 0 && ` ${count(now.done)} of ${plural(now.total, 'page')} were checked.`}</Notice>
  if (now.state === 'done' && now.done < now.total) return <Notice>{count(now.done)} of {plural(now.total, 'page')} were checked. Google gave no answer for the rest.</Notice>
  if (!going(now)) return null
  return (
    <div role="status">
      <div className="flex justify-between gap-2"><span className="font-medium">Checking the chosen pages</span><span className="tabular-nums text-muted-foreground">{count(now.done)} of {count(now.total)}</span></div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-track" role="progressbar" aria-label="Check" aria-valuemin={0} aria-valuemax={now.total || 1} aria-valuenow={now.done}>
        <div className="h-full rounded-full bg-foreground" style={{ width: `${(100 * now.done) / (now.total || 1)}%` }} />
      </div>
    </div>
  )
}
