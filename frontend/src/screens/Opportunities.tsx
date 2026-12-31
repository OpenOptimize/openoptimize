import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { ArrowDown, ArrowUp, Search, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { BatchDialog } from '@/components/site/Batch'
import { Blank, Change, Figure, Foot, Pick, primary, SiteHead, SortBy } from '@/components/site/bits'
import { ExportMenu } from '@/components/site/ExportMenu'
import { Chips, Filters, readFilters, ready, type Field, type Filter } from '@/components/site/filters'
import { Ideas, unready } from '@/components/site/Ideas'
import { Keyword, KeywordDialog } from '@/components/site/Keyword'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { PagePanel } from '@/components/site/PagePanel'
import { REASONS, reasonsLine, WhyWork } from '@/components/site/Reasons'
import { Score, ScoreDialog, ScoreStatus } from '@/components/site/Scoring'
import { SearchStatus } from '@/components/site/SearchStatus'
import { ReadTitles, TitlesToggle, useTitles } from '@/components/site/Titles'
import { WithSite } from '@/components/site/WithSite'
import { api, ApiError } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, plural, shortAddress, shown } from '@/lib/sites'
import type { Opportunity, OpportunityList, People, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

type Column = 'why' | 'potential' | 'score' | 'clicks' | 'impressions' | 'position'
type Sort = 'title' | 'keyword' | Column
const COLUMNS: [Column, string, number][] = [['why', 'Why', 132], ['potential', 'Potential clicks', 128], ['score', 'Content score', 124], ['clicks', 'Clicks', 80], ['impressions', 'Impressions', 108], ['position', 'Position', 88]]
const first = (sort: Sort) => (['title', 'keyword', 'why', 'position'].includes(sort) ? 'asc' : 'desc')
const FIELDS: Field[] = ['address', 'title', 'keyword', 'step', 'score', 'score_state', 'clicks', 'clicks_change', 'impressions', 'ctr', 'position', 'keyword_position']

export function Opportunities() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Opportunities"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Lists key={site.id} site={site} />}</WithSite>
}

function Lists({ site }: { site: Site }) {
  const [params, setParams] = useSearchParams()
  const ideas = params.get('tab') === 'ideas'
  // Each list has its own search, order and page.
  const tabs = (
    <span className="seg mr-1" role="group" aria-label="List">
      {([[false, 'Pages to optimize'], [true, 'Content ideas']] as const).map(([v, label]) => <button key={label} aria-pressed={ideas === v} className="max-sm:h-9!" onClick={() => setParams(v ? { tab: 'ideas' } : {})}>{label}</button>)}
    </span>
  )
  return ideas ? <Ideas site={site} tabs={tabs} /> : <Best site={site} tabs={tabs} />
}

function Best({ site, tabs }: { site: Site; tabs: ReactNode }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
  const [filters, setFilters] = useState<Filter[]>(() => readFilters(params.get('filters')))
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set())
  const [optimizing, setOptimizing] = useState<Opportunity | null>(null)
  const [choosing, setChoosing] = useState<Opportunity | null>(null)
  const [scoring, setScoring] = useState<Opportunity | null>(null)
  const [titles, flipTitles] = useTitles()
  const [batch, setBatch] = useState<'build' | 'assign' | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const people = useLoad(() => api.get<People>('/people'), [])
  const writers = (people.data?.members ?? []).filter((m) => m.role === 'guest')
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

  const asked = new URLSearchParams()
  for (const key of ['q', 'filters', 'why', 'sort', 'direction', 'dismissed', 'page']) if (get(key)) asked.set(key, get(key))
  const list = useNarrow(1000)
  if (!titles && !list) asked.set('titles', 'false')
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<OpportunityList>(`/sites/${site.id}/opportunities?${asked}`), [asked.toString()], moving ? 4000 : null)
  const run = data?.scoring ?? null
  const running = run?.state === 'queued' || run?.state === 'running'
  const changes = running || (data?.search.importing ?? false)
  if (changes !== moving) setMoving(changes)

  const over = useNarrow(1280)
  const tight = useNarrow(1560)
  const away = get('dismissed') === 'true'
  const search = data?.search ?? null
  const open = data?.rows.find((r) => r.id === get('open'))
  const beside = !!open && !over
  const apart = !tight && !beside
  const offered = COLUMNS.filter(([c]) => c !== 'potential' || data?.rate != null)
  const columns = offered.filter(([c]) => !beside || c === 'why' || c === 'clicks' || c === 'position')
  const usual: Sort = data?.rate != null ? 'potential' : 'impressions'
  const sort = (get('sort') || usual) as Sort
  const direction = get('direction') || first(sort)
  const opener = useRef<HTMLElement | null>(null)
  const show = (row: Opportunity, from: HTMLElement) => {
    opener.current = from
    change({ open: row.id })
  }
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const tick = (ids: string[], on: boolean) => setTicked((old) => {
    const next = new Set(old)
    for (const id of ids) {
      if (on) next.add(id)
      else next.delete(id)
    }
    return next
  })
  const move = async (back: boolean) => {
    setBusy(true)
    setProblem('')
    try {
      await api.post(`/sites/${site.id}/opportunities/dismiss`, { pages: [...ticked], back })
      setTicked(new Set())
      // Nothing is left there to go back from.
      if (back && data && ticked.size >= data.dismissed) change({ dismissed: '' })
      else await reload()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  const clear = () => {
    setText('')
    setFilters([])
    change({ q: '', filters: '', why: '' })
  }
  const names = (row: Opportunity) => {
    const address = shortAddress(row.address, site.home)
    return { address, title: titles || list ? titleOf(row, address) : address }
  }
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const box = (row: Opportunity, title: string, look: string) => <input type="checkbox" aria-label={`Select ${title}`} className={`${look} size-4 flex-none accent-(--brand)`} checked={ticked.has(row.id)} onChange={(e) => tick([row.id], e.target.checked)} />
  const untitled = !!data && data.pages > 0 && data.unread === data.pages
  const blank = data && unready(site, data)
  const figures = !!data && !blank && !!data.search.period

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Opportunities" count={figures ? count(data.total) : undefined}>{figures && <span className="text-muted-foreground max-sm:w-full">Last 28 days</span>}</SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : blank ? <><div className="px-6 max-sm:px-4"><ReadTitles site={site} none={false} changed={() => void reload()} /></div>{blank}</> : (!figures ? <div className="space-y-3 px-6 max-sm:px-4"><SearchStatus search={data.search} /><ReadTitles site={site} none={false} changed={() => void reload()} /></div> : (
        <>
          <div className="flex-none space-y-3 px-6 pb-3 max-sm:px-4">
            {error && <Notice tone="over">{error.message}</Notice>}
            {problem && <Notice tone="over">{problem}</Notice>}
            <SearchStatus search={data.search} />
            {run && <ScoreStatus site={site} run={run} changed={() => void reload()} />}
            <ReadTitles site={site} none={untitled} changed={() => void reload()} />
            <div className="flex min-h-8 flex-wrap items-center gap-2">
              {ticked.size > 0 ? (
                <>
                  <b className="mr-1 font-semibold" role="status">{count(ticked.size)} selected</b>
                  {!away && <button className={primary} disabled={busy} onClick={() => setBatch('build')}>Optimize</button>}
                  {!away && writers.length > 0 && <button className="btn max-sm:h-10" disabled={busy} onClick={() => setBatch('assign')}>Assign</button>}
                  <button className="btn max-sm:h-10" disabled={busy} onClick={() => void move(away)}>{away ? 'Bring back' : 'Dismiss'}</button>
                  <button aria-label="Clear selection" className="tool tool-touch" onClick={() => setTicked(new Set())}><X className="size-4" /></button>
                </>
              ) : (
                <>
                  {tabs}
                  <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                    <Search aria-hidden className="size-3.5 flex-none" />
                    <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search pages" aria-label="Search pages" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                  </label>
                  <Pick label="Why" value={get('why')} set={(why) => change({ why })} options={[['', 'All reasons'], ...Object.entries(REASONS)]} />
                  <Filters list={filters} set={putFilters} figures compared={!!search?.before} offer={FIELDS} />
                  {!list && !untitled && <TitlesToggle on={titles} flip={flipTitles} />}
                  {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: first(s as Sort) })} options={[...offered.map(([c, label]): [string, string] => [c, label]), ['title', 'Title'], ['keyword', 'Target keyword']]} />}
                  {(away || data.dismissed > 0) && <button className="btn max-sm:h-10" onClick={() => { setTicked(new Set()); change({ dismissed: away ? '' : 'true', open: '' }) }}>{away ? 'Back to list' : `Dismissed ${count(data.dismissed)}`}</button>}
                  {data.all > 0 && <ExportMenu path={`/sites/${site.id}/opportunities`} asked={asked} />}
                </>
              )}
            </div>
            <Chips list={filters} set={putFilters} />
          </div>
          <div className="flex min-h-0 flex-1">
            <div className={`relative min-w-0 flex-1 overflow-auto ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
              {data.rows.length === 0 ? (
                data.all > 0 ? <Blank title="No pages match"><button className="btn" onClick={clear}>Clear</button></Blank> : <Blank title={away ? 'Nothing is dismissed' : 'Nothing needs work right now'} />
              ) : list ? (
                <ul className="divide-y">
                  {data.rows.map((row) => {
                    const { address, title } = names(row)
                    return (
                      <li key={row.id} className="flex items-start gap-3 px-6 py-3 max-sm:px-4">
                        {box(row, title, 'mt-0.5')}
                        <div className="min-w-0 flex-1">
                          <button className="block w-full text-left" onClick={(e) => show(row, e.currentTarget)}>
                            <span className="line-clamp-2 wrap-anywhere font-medium">{title}</span>
                            {row.title && <span className="block truncate text-[12.5px] text-muted-foreground">{address}</span>}
                            <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                              <span className="text-foreground">{reasonsLine(row.why)}</span>
                              {row.estimate && <span>{plural(row.estimate.clicks, 'potential click')}</span>}
                              <span>{plural(row.now!.clicks, 'click')} {row.before && <Change now={row.now!} before={row.before} of="clicks" />}</span>
                              <span>{plural(row.now!.impressions, 'impression')}</span>
                              <span>position {shown(row.now!.position, 'position')}</span>
                            </span>
                          </button>
                          <div className="mt-1 text-[12.5px]"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></div>
                          {(row.score !== null || row.score_error) && <div className="mt-1"><Score row={row} title={title} ask={() => setScoring(row)} busy={running} /></div>}
                        </div>
                        <NextStep row={row} title={title} onOptimize={() => setOptimizing(row)} />
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <div className="px-3 pb-4">
                  <table className="w-full table-fixed text-left" style={{ minWidth: 340 + (apart ? 190 : 0) + columns.reduce((n, c) => n + c[2], 0) }}>
                    <colgroup><col style={{ width: 36 }} /><col />{apart && <col style={{ width: 190 }} />}{!beside && <col style={{ width: 116 }} />}{columns.map(([c, , width]) => <col key={c} style={{ width }} />)}</colgroup>
                    <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                      <tr>
                        <th scope="col" className="pl-3"><input type="checkbox" aria-label="Select every page listed" className="block size-4 accent-(--brand)" checked={data.rows.every((r) => ticked.has(r.id))} onChange={(e) => tick(data.rows.map((r) => r.id), e.target.checked)} /></th>
                        {sorter('title', 'Page')}{apart && sorter('keyword', 'Target keyword')}{!beside && <th scope="col"><span className="sr-only">Next step</span></th>}{columns.map(([c, label]) => sorter(c, label, c !== 'score' && c !== 'why'))}
                      </tr>
                    </thead>
                    <tbody>
                      {data.rows.map((row) => {
                        const { address, title } = names(row)
                        return (
                          <tr key={row.id} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                            <td className="pl-3 pt-3">{box(row, title, 'block')}</td>
                            <td className="px-3 py-2.5">
                              <button className="block w-full truncate text-left font-medium hover:underline" title={title} aria-expanded={row === open} onClick={(e) => show(row, e.currentTarget)}>{title}</button>
                              {titles && row.title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
                              {!apart && <div className="mt-0.5 text-[12.5px]"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></div>}
                            </td>
                            {apart && <td className="px-3 py-2"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></td>}
                            {!beside && <td className="px-3 py-2.5 align-middle"><NextStep row={row} title={title} onOptimize={() => setOptimizing(row)} /></td>}
                            {columns.map(([c]) => c === 'why' ? <td key={c} className="px-3 py-2.5">{row.why.map((w) => <span key={w} className="block">{REASONS[w]}</span>)}</td>
                              : c === 'score' ? <td key={c} className="px-3 py-2.5"><Score row={row} title={title} ask={() => setScoring(row)} busy={running} /></td> : (
                                <td key={c} className="px-3 py-2.5 text-right tabular-nums">{c === 'potential' ? (row.estimate ? count(row.estimate.clicks) : '–') : <Figure now={row.now!} before={row.before} of={c} />}</td>
                              ))}
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            {open && <PagePanel site={site} row={open} search={search} over={over} close={close} onOptimize={() => setOptimizing(open)} onKeyword={() => setChoosing(open)} onScore={running ? undefined : () => setScoring(open)} why={<WhyWork row={open} rate={data.rate} />} />}
          </div>
          <Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />
        </>
      ))}
      {choosing && <KeywordDialog site={site} row={choosing} title={names(choosing).title} search={search} close={() => setChoosing(null)} saved={() => void reload()} />}
      {scoring && <ScoreDialog site={site} pages={[scoring.id]} pick={() => setChoosing(scoring)} close={() => setScoring(null)} started={() => void reload()} />}
      {batch && <BatchDialog body={{ pages: [...ticked] }} cost={`/sites/${site.id}/optimise/cost`} start={`/sites/${site.id}/optimise`} writers={batch === 'assign' ? writers : undefined} close={() => setBatch(null)} started={() => { setTicked(new Set()); void reload() }} />}
      {optimizing && data && <OptimizeDialog site={site} row={optimizing} title={names(optimizing).title} cost={data.cost} paid={data.cost_paid} close={() => setOptimizing(null)} />}
    </div>
  )
}
