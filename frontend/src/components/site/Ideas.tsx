// Searches the site is shown for that none of its pages is about: the second list of Opportunities.
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ArrowDown, ArrowUp, Search, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { usd } from '@/lib/format'
import { useNarrow } from '@/lib/page'
import { count, plural, shortAddress, shown } from '@/lib/sites'
import type { BriefFull, Idea, IdeaList, Site, SiteSearch } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { BatchDialog } from './Batch'
import { Blank, Foot, Pick, primary, SiteHead } from './bits'
import { SearchStatus } from './SearchStatus'

type Sort = 'query' | 'impressions' | 'position'
const first = (sort: Sort) => (sort === 'impressions' ? 'desc' : 'asc')

/** What stands in the way of either list, or null. */
export function unready(site: Site, { pages, search }: { pages: number; search: SiteSearch }): ReactNode {
  if (pages === 0) return <Blank title="No pages yet"><Link to={`/sites/${site.id}/pages`} className={primary}>Find pages</Link></Blank>
  if (search.state === 'connect') return <Blank title="See what to work on next"><Link to="/settings/sites" className={primary}>Connect Search Console</Link></Blank>
  return null
}

export function Ideas({ site, tabs }: { site: Site; tabs: ReactNode }) {
  const [params, setParams] = useSearchParams()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set())
  const [making, setMaking] = useState<Idea | null>(null)
  const [batch, setBatch] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const change = (next: Record<string, string>) => setParams((p) => {
    for (const [key, value] of Object.entries(next)) {
      if (value) p.set(key, value)
      else p.delete(key)
    }
    if (!('page' in next)) p.delete('page')
    return p
  }, { replace: true })
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])

  const asked = new URLSearchParams()
  for (const key of ['q', 'sort', 'direction', 'dismissed', 'page']) if (get(key)) asked.set(key, get(key))
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<IdeaList>(`/sites/${site.id}/ideas?${asked}`), [asked.toString()], moving ? 10_000 : null)
  const importing = data?.search.importing ?? false
  if (importing !== moving) setMoving(importing)

  const list = useNarrow(1000)
  const away = get('dismissed') === 'true'
  const sort = (get('sort') || 'impressions') as Sort
  const direction = get('direction') || first(sort)
  const tick = (keywords: string[], on: boolean) => setTicked((old) => {
    const next = new Set(old)
    for (const k of keywords) {
      if (on) next.add(k)
      else next.delete(k)
    }
    return next
  })
  const move = async (back: boolean) => {
    setBusy(true)
    setProblem('')
    try {
      await api.post(`/sites/${site.id}/ideas/dismiss`, { ideas: [...ticked], back })
      setTicked(new Set())
      // Nothing is left there to go back from.
      if (back && data && ticked.size >= data.dismissed) change({ dismissed: '' })
      else await reload()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  const box = (row: Idea, look: string) => <input type="checkbox" aria-label={`Select ${row.keyword}`} className={`${look} size-4 flex-none accent-(--brand)`} checked={ticked.has(row.keyword)} onChange={(e) => tick([row.keyword], e.target.checked)} />
  const next = (row: Idea) => (row.brief
    ? <Link to={`/briefs/${row.brief}`} className="btn max-sm:h-10" aria-label={`Open the brief for ${row.keyword}`}>Open brief</Link>
    : <button className="btn max-sm:h-10" aria-label={`Create brief for ${row.keyword}`} onClick={() => setMaking(row)}>Create brief</button>)
  const page = (row: Idea) => {
    if (!row.address) return <>–</>
    const name = row.title || shortAddress(row.address, site.home)
    return row.page ? <Link to={`/sites/${site.id}/pages?q=${encodeURIComponent(new URL(row.address).pathname)}&open=${row.page}`} title={row.address} className="block truncate hover:underline">{name}</Link>
      : <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate hover:underline">{name}</a>
  }
  const sorter = (key: Sort, label: string, right = false) => (
    <th scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const blank = data && unready(site, data)
  const figures = !!data && !blank && !!data.search.period

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Opportunities" count={figures ? count(data.total) : undefined}>{figures && <span className="text-muted-foreground max-sm:w-full">Last 28 days</span>}</SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : blank ?? (!figures ? <div className="space-y-3 px-6 max-sm:px-4"><SearchStatus search={data.search} /></div> : (
        <>
          <div className="flex-none space-y-3 px-6 pb-3 max-sm:px-4">
            {error && <Notice tone="over">{error.message}</Notice>}
            {problem && <Notice tone="over">{problem}</Notice>}
            <SearchStatus search={data.search} />
            <div className="flex min-h-8 flex-wrap items-center gap-2">
              {ticked.size > 0 ? (
                <>
                  <b className="mr-1 font-semibold" role="status">{count(ticked.size)} selected</b>
                  {!away && <button className={primary} disabled={busy} onClick={() => setBatch(true)}>Create briefs</button>}
                  <button className="btn max-sm:h-10" disabled={busy} onClick={() => void move(away)}>{away ? 'Bring back' : 'Dismiss'}</button>
                  <button aria-label="Clear selection" className="tool tool-touch" onClick={() => setTicked(new Set())}><X className="size-4" /></button>
                </>
              ) : (
                <>
                  {tabs}
                  <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                    <Search aria-hidden className="size-3.5 flex-none" />
                    <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search ideas" aria-label="Search ideas" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                  </label>
                  {list && <Pick label="Sort by" value={sort} set={(s) => change({ sort: s, direction: first(s as Sort) })} options={[['impressions', 'Impressions'], ['position', 'Position'], ['query', 'Query']]} />}
                  {(away || data.dismissed > 0) && <button className="btn max-sm:h-10" onClick={() => { setTicked(new Set()); change({ dismissed: away ? '' : 'true' }) }}>{away ? 'Back to list' : `Dismissed ${count(data.dismissed)}`}</button>}
                </>
              )}
            </div>
            <p className="text-[12.5px] text-muted-foreground">Queries you’re shown for below position 20, with no page about them. Google hides rare queries, so there may be more.</p>
          </div>
          <div className={`relative min-h-0 min-w-0 flex-1 overflow-auto ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
            {data.rows.length === 0 ? (
              data.all > 0 ? <Blank title="No ideas match"><button className="btn" onClick={() => { setText(''); change({ q: '' }) }}>Clear</button></Blank> : <Blank title={away ? 'Nothing is dismissed' : 'No ideas right now'} />
            ) : list ? (
              <ul className="divide-y">
                {data.rows.map((row) => (
                  <li key={row.keyword} className="flex items-start gap-3 px-6 py-3 max-sm:px-4">
                    {box(row, 'mt-0.5')}
                    <div className="min-w-0 flex-1">
                      <span className="line-clamp-2 wrap-anywhere font-medium">{row.keyword}</span>
                      <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground"><span>{plural(row.impressions, 'impression')}</span><span>position {shown(row.position, 'position')}</span></span>
                      <div className="text-[12.5px] text-muted-foreground">{page(row)}</div>
                    </div>
                    {next(row)}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="px-3 pb-4">
                <table className="w-full table-fixed text-left">
                  <colgroup><col style={{ width: 36 }} /><col /><col style={{ width: 134 }} /><col style={{ width: '32%' }} /><col style={{ width: 116 }} /><col style={{ width: 96 }} /></colgroup>
                  <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                    <tr>
                      <th scope="col" className="pl-3"><input type="checkbox" aria-label="Select every idea listed" className="block size-4 accent-(--brand)" checked={data.rows.every((r) => ticked.has(r.keyword))} onChange={(e) => tick(data.rows.map((r) => r.keyword), e.target.checked)} /></th>
                      {sorter('query', 'Query')}
                      <th scope="col"><span className="sr-only">Next step</span></th>
                      <th scope="col" className="px-3 py-2 font-medium">Page Google shows now</th>
                      {sorter('impressions', 'Impressions', true)}{sorter('position', 'Position', true)}
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((row) => (
                      <tr key={row.keyword} className="hover:bg-muted [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]">
                        <td className="pl-3">{box(row, 'block')}</td>
                        <td className="px-3 py-2.5"><span className="line-clamp-2 wrap-anywhere font-medium">{row.keyword}</span></td>
                        <td className="px-3 py-1.5">{next(row)}</td>
                        <td className="px-3 py-2.5">{page(row)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{count(row.impressions)}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{shown(row.position, 'position')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          <Foot total={data.total} page={data.page} size={data.page_size} set={(n) => change({ page: n > 1 ? String(n) : '' })} />
        </>
      ))}
      {making && data && <NewDialog site={site} idea={making} cost={making.paid ? 0 : data.cost} close={() => setMaking(null)} />}
      {batch && <BatchDialog body={{ ideas: [...ticked] }} cost={`/sites/${site.id}/ideas/cost`} start={`/sites/${site.id}/ideas/briefs`} page={false} close={() => setBatch(false)} started={() => { setTicked(new Set()); void reload() }} />}
    </div>
  )
}

function NewDialog({ site, idea, cost, close }: { site: Site; idea: Idea; cost: number; close: () => void }) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const market = site.markets.find((m) => m.is_primary) ?? site.markets[0]
  const build = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const brief = await api.post<BriefFull>('/briefs', { keyword: idea.keyword, ...(market && { country: market.country, language: market.language }), site: site.id })
      navigate(`/briefs/${brief.id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[400px]">
        <form onSubmit={(e) => void build(e)} className="contents">
          <DialogHeader>
            <DialogTitle className="wrap-anywhere pr-8 text-[16px] font-semibold leading-snug">Build a brief for “{idea.keyword}”?</DialogTitle>
            <DialogDescription>{cost ? `Up to ${usd(cost)}.` : 'No extra cost. It was paid for when a page was scored.'}</DialogDescription>
          </DialogHeader>
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={busy}>{busy ? 'Building…' : 'Build brief'}</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
