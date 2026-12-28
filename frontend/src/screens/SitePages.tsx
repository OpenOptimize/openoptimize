import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { ArrowDown, ArrowUp, Columns3, Ellipsis, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Change, Dates, Figure, Foot, Pick, primary, SiteHead } from '@/components/site/bits'
import { Chips, Filters, readFilters, ready, type Filter } from '@/components/site/filters'
import { Keyword, KeywordDialog } from '@/components/site/Keyword'
import { NextStep, OptimiseDialog, titleOf } from '@/components/site/Optimise'
import { PagePanel } from '@/components/site/PagePanel'
import { SearchStatus } from '@/components/site/SearchStatus'
import { WithSite } from '@/components/site/WithSite'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api, ApiError } from '@/lib/api'
import { useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, loadSites, plural, shortAddress, shown, valueOf, type Measure } from '@/lib/sites'
import type { Site, SitePageList, SitePageRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

type Column = Measure | 'queries' | 'keyword_position'
type Sort = 'title' | 'keyword' | Column
const COLUMNS: [Column, string, number][] = [['clicks', 'Clicks', 88], ['impressions', 'Impressions', 116], ['ctr', 'CTR', 84], ['position', 'Position', 96], ['queries', 'Queries', 96], ['keyword_position', 'Keyword position', 148]]
const SORTS: [Sort, string][] = [['clicks', 'Clicks'], ['impressions', 'Impressions'], ['ctr', 'CTR'], ['position', 'Position'], ['queries', 'Queries'], ['keyword_position', 'Keyword position'], ['title', 'Title'], ['keyword', 'Target keyword']]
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
  const [params, setParams] = useSearchParams()
  const [text, setText] = useState(params.get('q') ?? '')
  // Those half filled in are kept here. Only the ready ones reach the address, and the list.
  const [filters, setFilters] = useState<Filter[]>(() => readFilters(params.get('filters')))
  const [hidden, setHidden] = useState(readHidden)
  const [optimising, setOptimising] = useState<SitePageRow | null>(null)
  const [choosing, setChoosing] = useState<SitePageRow | null>(null)
  const [problem, setProblem] = useState('')
  const change = (next: Record<string, string>) => setParams((p) => {
    for (const [key, value] of Object.entries(next)) {
      if (value) p.set(key, value)
      else p.delete(key)
    }
    if (!('page' in next) && !('open' in next)) p.delete('page')
    return p
  }, { replace: true })
  const changing = useRef(change)
  changing.current = change

  const q = params.get('q') ?? ''
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])
  const putFilters = (list: Filter[]) => {
    setFilters(list)
    const used = list.filter(ready)
    const next = used.length ? JSON.stringify(used) : ''
    if (next !== (params.get('filters') ?? '')) change({ filters: next })
  }

  const asked = new URLSearchParams()
  for (const key of ['q', 'filters', 'sort', 'direction', 'range', 'compare']) {
    const value = params.get(key)
    if (value) asked.set(key, value)
  }
  const listed = asked.toString()
  if (params.get('page')) asked.set('page', params.get('page')!)
  const finding = site.find_status === 'queued' || site.find_status === 'finding'
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<SitePageList>(`/sites/${site.id}/pages?${asked}`), [asked.toString()], moving || finding ? 4000 : null)
  const importing = data?.search?.importing ?? false
  if (importing !== moving) setMoving(importing)
  useEffect(() => {
    if (!finding) return
    const timer = window.setInterval(() => void loadSites(), 3000)
    return () => window.clearInterval(timer)
  }, [finding])

  const phone = useNarrow(1000)
  const over = useNarrow(1280)
  // Without room for a column, the keyword sits under the title.
  const tight = useNarrow(1400)
  const search = data?.search ?? null
  const figures = !!search?.period
  const compared = !!search?.before
  const sort = (SORTS.find(([s]) => s === params.get('sort'))?.[0] ?? (figures ? 'clicks' : 'title')) as Sort
  const direction = params.get('direction') === 'asc' || params.get('direction') === 'desc' ? params.get('direction')! : first(sort)
  const open = data?.rows.find((r) => r.id === params.get('open'))
  const beside = !!open && !over
  const apart = !tight && !beside
  const columns = figures ? COLUMNS.filter(([c]) => !hidden.includes(c) && (!beside || c === 'clicks' || c === 'impressions' || c === 'position')) : []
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
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    void loadSites()
  }
  const clear = () => {
    setText('')
    setFilters([])
    change({ q: '', filters: '' })
  }

  const none = data?.all === 0
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Pages" count={data && !none ? (data.total === data.all ? count(data.all) : `${count(data.total)} of ${count(data.all)}`) : undefined}>
        {search && !none && <Dates search={search} change={change} />}
      </SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : (
        <>
          <div className="flex-none space-y-3 px-6 pb-3 max-sm:px-4">
            {error && <Notice tone="over">{error.message}</Notice>}
            {problem && <Notice tone="over">{problem}</Notice>}
            {finding && <Notice>Finding pages…</Notice>}
            {!finding && site.find_status === 'failed' && site.find_error && <Notice tone="over">{site.find_error}</Notice>}
            {!none && <SearchStatus search={search} />}
            {!none && data.unread === data.all && <Notice>Page titles aren’t loaded yet.{can('manage') && <Link to="/settings/sites" className="ml-1.5 font-semibold underline underline-offset-2">Read pages</Link>}</Notice>}
            {!none && (
              <div className="flex min-h-8 flex-wrap items-center gap-2">
                <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                  <Search aria-hidden className="size-3.5 flex-none" />
                  <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search pages" aria-label="Search pages" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                </label>
                <Filters list={filters} set={putFilters} figures={figures} compared={compared} />
                {!phone && figures && (
                  <Popover>
                    <PopoverTrigger render={<button className="btn" />}><Columns3 aria-hidden className="size-3.5" />Columns</PopoverTrigger>
                    <PopoverContent align="start" className="w-52 gap-0 p-1 text-[13.5px]">
                      {COLUMNS.map(([c, label]) => <label key={c} className="nav-item cursor-pointer text-foreground!"><input type="checkbox" className="size-4 accent-(--brand)" checked={!hidden.includes(c)} onChange={() => hide(c)} />{label}</label>)}
                    </PopoverContent>
                  </Popover>
                )}
                {phone && figures && <Pick label="Sort by" value={sort} set={(s) => change({ sort: s, direction: first(s as Sort) })} options={SORTS} />}
                <span className="ml-auto">
                  <Popover>
                    <PopoverTrigger render={<button aria-label="More" className="tool tool-touch" />}><Ellipsis className="size-4" /></PopoverTrigger>
                    <PopoverContent align="end" className="w-48 gap-0 p-1 text-[13.5px]">
                      {can('manage') && <button className="nav-item max-sm:h-10" disabled={finding} onClick={() => void find()}>Find new pages</button>}
                      <a className="nav-item max-sm:h-10" href={`/api/sites/${site.id}/pages.csv?${listed}`} download>Export as CSV</a>
                    </PopoverContent>
                  </Popover>
                </span>
              </div>
            )}
            <Chips list={filters} set={putFilters} />
          </div>
          <div className="flex min-h-0 flex-1">
            <div className={`min-w-0 flex-1 overflow-auto ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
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
                        <div className="min-w-0 flex-1"><button className="block w-full text-left" onClick={(e) => show(row, e.currentTarget)}>
                          <span className="line-clamp-2 wrap-anywhere font-medium">{title}</span>
                          {row.title && <span className="block truncate text-[12.5px] text-muted-foreground">{address}</span>}
                          {row.now && row.now.impressions > 0 && (
                            <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                              <span>{plural(row.now.clicks, 'click')} {row.before && <Change now={row.now} before={row.before} of="clicks" />}</span>
                              <span>{plural(row.now.impressions, 'impression')}</span>
                              <span>{shown(valueOf(row.now, 'ctr'), 'ctr')} CTR</span>
                              <span>position {shown(row.now.position, 'position')}</span>
                            </span>
                          )}
                        </button><div className="mt-1 text-[12.5px]"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></div></div>
                        <NextStep row={row} title={title} onOptimise={() => setOptimising(row)} />
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <div className="px-3 pb-4">
                  <table className="w-full table-fixed text-left" style={{ minWidth: 330 + (apart ? 190 : 0) + columns.reduce((n, c) => n + c[2], 0) }}>
                    <colgroup><col />{apart && <col style={{ width: 190 }} />}{!beside && <col style={{ width: 116 }} />}{columns.map(([c, , width]) => <col key={c} style={{ width }} />)}</colgroup>
                    <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                      <tr>{sorter('title', 'Page')}{apart && sorter('keyword', 'Target keyword')}{!beside && <th scope="col"><span className="sr-only">Next step</span></th>}{columns.map(([c, label]) => sorter(c, label, true))}</tr>
                    </thead>
                    <tbody>
                      {data.rows.map((row) => {
                        const address = shortAddress(row.address, site.home)
                        const title = titleOf(row, address)
                        return (
                          <tr key={row.id} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row.id === open?.id ? 'bg-muted' : 'hover:bg-muted'}`}>
                            <td className="px-3 py-2.5">
                              <button className="block w-full truncate text-left font-medium hover:underline" title={title} aria-expanded={row.id === open?.id} onClick={(e) => show(row, e.currentTarget)}>{title}</button>
                              {row.title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
                              {!apart && <div className="mt-0.5 text-[12.5px]"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></div>}
                            </td>
                            {apart && <td className="px-3 py-2"><Keyword row={row} title={title} pick={() => setChoosing(row)} /></td>}
                            {!beside && <td className="px-3 py-2.5 align-middle"><NextStep row={row} title={title} onOptimise={() => setOptimising(row)} /></td>}
                            {columns.map(([c]) => (
                              <td key={c} className="px-3 py-2.5 text-right tabular-nums">
                                {c === 'keyword_position' ? shown(row.keyword_position, 'position') : c === 'queries' ? (row.queries === null ? '–' : count(row.queries)) : row.now ? <Figure now={row.now} before={row.before} of={c} /> : '–'}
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
            {open && <PagePanel site={site} row={open} search={search} over={over} close={close} onOptimise={() => setOptimising(open)} onKeyword={() => setChoosing(open)} />}
          </div>
          <Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />
        </>
      )}
      {choosing && <KeywordDialog site={site} row={choosing} title={titleOf(choosing, shortAddress(choosing.address, site.home))} search={search} close={() => setChoosing(null)} saved={() => void reload()} />}
      {optimising && data && <OptimiseDialog site={site} row={optimising} title={titleOf(optimising, shortAddress(optimising.address, site.home))} cost={data.cost} close={() => setOptimising(null)} />}
    </div>
  )
}
