import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Columns3, Ellipsis, Search, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Change, Figure, Foot, primary, SiteHead, SortBy, Uneven } from '@/components/site/bits'
import { evenly } from '@/lib/days'
import { Dates } from '@/components/site/Dates'
import { files } from '@/components/site/ExportMenu'
import { Chips, ClearFilters, Filters, useFilters } from '@/components/site/filters'
import { Keyword, KeywordDialog } from '@/components/site/Keyword'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { PagePanel } from '@/components/site/PagePanel'
import { Score, ScoreDialog, ScoreStatus } from '@/components/site/Scoring'
import { SearchStatus } from '@/components/site/SearchStatus'
import { ReadTitles, TitlesToggle, useTitles } from '@/components/site/Titles'
import { VisitFigure, VisitsLack } from '@/components/site/Visits'
import { WithSite } from '@/components/site/WithSite'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { visitShown, VISITS, visitValue } from '@/lib/analytics'
import { api, ApiError } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, loadSites, plural, shortAddress, shown, valueOf, type Measure } from '@/lib/sites'
import type { Site, SitePageList, SitePageRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

type VisitColumn = 'sessions' | 'key_events' | 'revenue'
type Column = Measure | VisitColumn | 'queries' | 'keyword_position' | 'score'
type Sort = 'title' | 'keyword' | Column
/** Each with its width. The score is worked out here, and visits come from Google Analytics. The rest come from Search Console. */
const VISIT_COLUMNS: VisitColumn[] = ['sessions', 'key_events', 'revenue']
const isVisit = (c: string): c is VisitColumn => (VISIT_COLUMNS as string[]).includes(c)
const COLUMNS: [Column, string, number][] = [['score', 'Content score', 136], ['clicks', 'Clicks', 88], ['impressions', 'Impressions', 116], ['ctr', 'CTR', 84], ['position', 'Position', 96], ['sessions', 'Sessions', 96], ['key_events', 'Key events', 104], ['revenue', 'Revenue', 104], ['queries', 'Queries', 96], ['keyword_position', 'Keyword position', 148]]
const SORTS: [Sort, string][] = [['clicks', 'Clicks'], ['impressions', 'Impressions'], ['ctr', 'CTR'], ['position', 'Position'], ['sessions', 'Sessions'], ['key_events', 'Key events'], ['revenue', 'Revenue'], ['queries', 'Queries'], ['keyword_position', 'Keyword position'], ['score', 'Content score'], ['title', 'Title'], ['keyword', 'Target keyword']]
/** The way each is read first: most clicks, best position, A to Z. */
const first = (sort: Sort) => (['title', 'keyword', 'position', 'keyword_position'].includes(sort) ? 'asc' : 'desc')
const HIDDEN = 'openoptimize.pages.hidden'

function readHidden(): Column[] {
  try {
    const kept = (localStorage.getItem(HIDDEN) ?? 'keyword_position').split(',')
    return COLUMNS.map(([c]) => c).filter((c) => kept.includes(c))
  } catch {
    return []
  }
}

export function SitePages() {
  return <WithSite>{(site) => <Pages key={site.id} site={site} />}</WithSite>
}

function Pages({ site }: { site: Site }) {
  const can = useCan()
  const [params, change] = useAddress()
  const [text, setText] = useState(params.get('q') ?? '')
  const filters = useFilters(site.id, params, change)
  const [hidden, setHidden] = useState(readHidden)
  const [titles, flipTitles] = useTitles()
  const [optimizing, setOptimizing] = useState<SitePageRow | null>(null)
  const [choosing, setChoosing] = useState<SitePageRow | null>(null)
  const [problem, setProblem] = useState('')
  // The pages selected, kept while the list is paged or filtered.
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set())
  // Those to ask about scoring: some pages, or 'rest' for all not scored yet.
  const [scoring, setScoring] = useState<string[] | 'rest' | null>(null)
  const changing = useRef(change)
  changing.current = change

  const q = params.get('q') ?? ''
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])

  const asked = new URLSearchParams()
  for (const key of ['q', 'sort', 'direction', 'range', 'compare']) {
    const value = params.get(key)
    if (value) asked.set(key, value)
  }
  if (filters.asked) asked.set('filters', filters.asked)
  // The list is in order of what it shows, and a phone always shows titles.
  const phone = useNarrow(1000)
  if (!titles && !phone) asked.set('titles', 'false')
  const listed = asked.toString()
  // They take a moment to add up, so not while none of them shows.
  if (phone || VISIT_COLUMNS.some((c) => !hidden.includes(c))) asked.set('visits', 'true')
  if (params.get('page')) asked.set('page', params.get('page')!)
  const finding = site.find_status === 'queued' || site.find_status === 'finding'
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<SitePageList>(`/sites/${site.id}/pages?${asked}`), [asked.toString()], moving || finding ? 4000 : null)
  const run = data?.scoring ?? null
  const running = run?.state === 'queued' || run?.state === 'running'
  const changes = running || (data?.search?.importing ?? false)
  if (changes !== moving) setMoving(changes)

  const over = useNarrow(1280)
  // Without room for a column, the keyword sits under the title.
  const tight = useNarrow(1560)
  const search = data?.search ?? null
  const figures = !!search?.period
  const even = evenly(search)
  const sort = (SORTS.find(([s]) => s === params.get('sort'))?.[0] ?? (figures ? 'clicks' : 'title')) as Sort
  const direction = params.get('direction') === 'asc' || params.get('direction') === 'desc' ? params.get('direction')! : first(sort)
  const open = data?.rows.find((r) => r.id === params.get('open'))
  const beside = !!open && !over
  const apart = !tight && !beside
  const visits = data?.visits ?? null
  const offers = (c: Sort) => (isVisit(c) ? figures && !!data?.analytics && (!visits || visits.measures.includes(c)) : figures || c === 'score')
  const offered = COLUMNS.filter(([c]) => offers(c))
  const columns = offered.filter(([c]) => !hidden.includes(c) && (!beside || c === 'clicks' || c === 'impressions' || c === 'position'))
  const tick = (ids: string[], on: boolean) => setTicked((old) => {
    const next = new Set(old)
    for (const id of ids) {
      if (on) next.add(id)
      else next.delete(id)
    }
    return next
  })
  const opener = useRef<HTMLElement | null>(null)
  const show = (row: SitePageRow, from: HTMLElement) => {
    opener.current = from
    change({ open: row.id })
  }
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const hide = (column: Column) => setHidden((old) => {
    const next = old.includes(column) ? old.filter((c) => c !== column) : [...old, column]
    try {
      localStorage.setItem(HIDDEN, next.join(','))
    } catch {
      // Not kept for next time. It still holds until the page is left.
    }
    return next
  })
  const find = async () => {
    setProblem('')
    try {
      await api.post(`/sites/${site.id}/find-pages`, {})
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Couldn’t check for new pages. Try again.')
    }
    void loadSites()
  }
  const clear = () => {
    setText('')
    filters.reset()
    change({ q: '', filters: '' })
  }

  const none = data?.all === 0
  const scoreOne = (row: SitePageRow) => (can('change') ? () => setScoring([row.id]) : undefined)
  const alone = scoring !== 'rest' && scoring?.length === 1 ? data?.rows.find((r) => r.id === scoring[0]) : undefined
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button title={isVisit(key) ? `Google Analytics. ${VISITS[key].why.replace(/one of this site’s pages|these pages/, 'the page')} Visits from everywhere count, not only from search.` : undefined} className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  return (
    <Uneven value={!!search?.before && !even}><div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Pages" count={data && !none ? (data.total === data.all ? count(data.all) : `${count(data.total)} of ${count(data.all)}`) : undefined}>
        {search && !none && <Dates search={search} asked={params} change={change} />}
      </SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button><ClearFilters filters={filters} change={change} /></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : (
        <>
          <div className="flex-none space-y-3 px-6 pb-3 max-sm:px-4">
            {error && <Notice tone="over">{error.message}</Notice>}
            {problem && <Notice tone="over">{problem}</Notice>}
            {!finding && site.find_status === 'failed' && site.find_error && <Notice tone="over">{site.find_error}</Notice>}
            {!none && <SearchStatus search={search} />}
            {run && <ScoreStatus site={site} run={run} changed={() => void reload()} />}
            <ReadTitles site={site} none={!none && data.unread === data.all} changed={() => void reload()} />
            {!none && ticked.size > 0 && (
              <div className="flex min-h-8 flex-wrap items-center gap-2">
                <b className="mr-1 font-semibold" role="status">{count(ticked.size)} selected</b>
                <button className={primary} disabled={running} onClick={() => setScoring([...ticked])}>Score</button>
                <button aria-label="Clear selection" className="tool tool-touch" onClick={() => setTicked(new Set())}><X className="size-4" /></button>
              </div>
            )}
            {!none && ticked.size === 0 && (
              <div className="flex min-h-8 flex-wrap items-center gap-2">
                <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                  <Search aria-hidden className="size-3.5 flex-none" />
                  <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search pages" aria-label="Search pages" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                </label>
                <Filters filters={filters} figures={figures} compared={even} />
                {!phone && (
                  <Popover>
                    <PopoverTrigger render={<button className="btn" />}><Columns3 aria-hidden className="size-3.5" />Columns</PopoverTrigger>
                    <PopoverContent align="start" className="w-52 gap-0 p-1 text-[13.5px]">
                      {offered.map(([c, label]) => <label key={c} className="nav-item cursor-pointer text-foreground!"><input type="checkbox" className="size-4 accent-(--brand)" checked={!hidden.includes(c)} onChange={() => hide(c)} />{label}</label>)}
                    </PopoverContent>
                  </Popover>
                )}
                {!phone && data.unread < data.all && <TitlesToggle on={titles} flip={flipTitles} />}
                {phone && figures && <SortBy value={sort} set={(s) => change({ sort: s, direction: first(s as Sort) })} options={SORTS.filter(([s]) => s === 'title' || offers(s))} />}
                <span className="ml-auto flex items-center gap-1">
                  {can('change') && <button className="btn max-sm:hidden!" disabled={running} onClick={() => setScoring('rest')}>Score pages</button>}
                  <Popover>
                    <PopoverTrigger render={<button aria-label="More" className="tool tool-touch" />}><Ellipsis className="size-4" /></PopoverTrigger>
                    <PopoverContent align="end" className="w-48 gap-0 p-1 text-[13.5px]">
                      {can('change') && <button className="nav-item h-10 sm:hidden" disabled={running} onClick={() => setScoring('rest')}>Score pages</button>}
                      {can('manage') && <button className="nav-item max-sm:h-10" title="Checks your sitemap for new pages" disabled={finding} onClick={() => void find()}>Check for new pages</button>}
                      {files(`/sites/${site.id}/pages`, listed).map(([name, href]) => <a key={name} className="nav-item max-sm:h-10" href={href} download>Export to {name}</a>)}
                    </PopoverContent>
                  </Popover>
                </span>
              </div>
            )}
            {visits && search?.period && <VisitsLack about={visits} period={search.period} compared={!!search.before} revenue={visits.measures.includes('revenue')} />}
            <Chips filters={filters} compared={even} />
          </div>
          <div className="flex min-h-0 flex-1">
            <div className={`relative min-w-0 flex-1 overflow-auto ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
              {none ? (
                <Blank title={finding ? 'Finding your pages' : 'No pages yet'}>{can('manage') && !finding && <button className={primary} onClick={() => void find()}>Find pages</button>}</Blank>
              ) : data.rows.length === 0 ? (
                <Blank title="No pages match"><button className="btn" onClick={clear}>Clear</button></Blank>
              ) : phone ? (
                <ul className="divide-y">
                  {data.rows.map((row) => {
                    const address = shortAddress(row.address, site.home)
                    const title = titleOf(row, address)
                    return (
                      <li key={row.id} className="flex items-start gap-3 px-6 py-3 max-sm:px-4">
                        {can('change') && <input type="checkbox" aria-label={`Select ${title}`} className="mt-0.5 size-4 flex-none accent-(--brand)" checked={ticked.has(row.id)} onChange={(e) => tick([row.id], e.target.checked)} />}
                        <div className="min-w-0 flex-1"><button className="block w-full text-left" onClick={(e) => show(row, e.currentTarget)}>
                          <span className="line-clamp-2 wrap-anywhere font-medium">{title}</span>
                          {row.title && <span className="block truncate text-[12.5px] text-muted-foreground">{address}</span>}
                          {isVisit(sort) && row.visits && <span className="mt-0.5 block text-[12.5px] tabular-nums text-muted-foreground">{VISITS[sort].label} {visitShown(visitValue(row.visits, sort), sort, visits?.currency ?? '')}</span>}
                          {row.now && row.now.impressions > 0 && (
                            <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                              <span>{plural(row.now.clicks, 'click')} {row.before && <Change now={row.now} before={row.before} of="clicks" />}</span>
                              <span>{plural(row.now.impressions, 'impression')}</span>
                              <span>{shown(valueOf(row.now, 'ctr'), 'ctr')} CTR</span>
                              <span>position {shown(row.now.position, 'position')}</span>
                            </span>
                          )}
                        </button><div className="mt-1 text-[12.5px]"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></div>{(row.score !== null || row.score_error) && <div className="mt-1"><Score row={row} title={title} ask={scoreOne(row)} busy={running} /></div>}</div>
                        <NextStep row={row} title={title} onOptimize={() => setOptimizing(row)} />
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <div className="px-3 pb-4">
                  <table className="w-full table-fixed text-left" style={{ minWidth: 330 + (can('change') ? 36 : 0) + (apart ? 190 : 0) + columns.reduce((n, c) => n + c[2], 0) }}>
                    <colgroup>{can('change') && <col style={{ width: 36 }} />}<col />{apart && <col style={{ width: 190 }} />}{!beside && <col style={{ width: 116 }} />}{columns.map(([c, , width]) => <col key={c} style={{ width }} />)}</colgroup>
                    <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                      <tr>
                        {can('change') && <th scope="col" className="pl-3"><input type="checkbox" aria-label="Select every page listed" className="block size-4 accent-(--brand)" checked={data.rows.every((r) => ticked.has(r.id))} onChange={(e) => tick(data.rows.map((r) => r.id), e.target.checked)} /></th>}
                        {sorter('title', 'Page')}{apart && sorter('keyword', 'Target keyword')}{!beside && <th scope="col"><span className="sr-only">Next step</span></th>}{columns.map(([c, label]) => sorter(c, label, c !== 'score'))}
                      </tr>
                    </thead>
                    <tbody>
                      {data.rows.map((row) => {
                        const address = shortAddress(row.address, site.home)
                        const title = titles ? titleOf(row, address) : address
                        return (
                          <tr key={row.id} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row.id === open?.id ? 'bg-muted' : 'hover:bg-muted'}`}>
                            {can('change') && <td className="pl-3 pt-3"><input type="checkbox" aria-label={`Select ${title}`} className="block size-4 accent-(--brand)" checked={ticked.has(row.id)} onChange={(e) => tick([row.id], e.target.checked)} /></td>}
                            <td className="px-3 py-2.5">
                              <button className="block w-full truncate text-left font-medium hover:underline" title={title} aria-expanded={row.id === open?.id} onClick={(e) => show(row, e.currentTarget)}>{title}</button>
                              {titles && row.title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
                              {!apart && <div className="mt-0.5 text-[12.5px]"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></div>}
                            </td>
                            {apart && <td className="px-3 py-2"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></td>}
                            {!beside && <td className="px-3 py-2.5 align-middle"><NextStep row={row} title={title} onOptimize={() => setOptimizing(row)} /></td>}
                            {columns.map(([c]) => c === 'score' ? <td key={c} className="px-3 py-2.5"><Score row={row} title={title} ask={scoreOne(row)} busy={running} /></td> : (
                              <td key={c} className="px-3 py-2.5 text-right tabular-nums">
                                {isVisit(c) ? (row.visits ? <VisitFigure now={row.visits} before={row.visits_before ?? null} of={c} currency={visits?.currency ?? ''} /> : '–') : c === 'keyword_position' ? shown(row.keyword_position, 'position') : c === 'queries' ? (row.queries === null ? '–' : count(row.queries)) : row.now ? <Figure now={row.now} before={row.before} of={c} /> : '–'}
                              </td>
                            ))}
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            {open && <PagePanel site={site} row={open} search={search} over={over} close={close} onOptimize={() => setOptimizing(open)} onKeyword={() => setChoosing(open)} onScore={can('change') && !running ? () => setScoring([open.id]) : undefined} />}
          </div>
          <Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />
        </>
      )}
      {choosing && <KeywordDialog site={site} row={choosing} title={titleOf(choosing, shortAddress(choosing.address, site.home))} search={search} close={() => setChoosing(null)} saved={() => void reload()} />}
      {scoring && <ScoreDialog site={site} pages={scoring === 'rest' ? null : scoring} pick={alone && (() => setChoosing(alone))} close={() => setScoring(null)} started={() => { setTicked(new Set()); void reload() }} />}
      {optimizing && data && <OptimizeDialog site={site} row={optimizing} title={titleOf(optimizing, shortAddress(optimizing.address, site.home))} cost={data.cost} paid={data.cost_paid} close={() => setOptimizing(null)} />}
    </div></Uneven>
  )
}
