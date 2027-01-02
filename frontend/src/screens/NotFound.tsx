// The addresses people land on that a site has no page at, and where each could lead (decision 0146).
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ArrowLeft, Download, ExternalLink, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Foot, Pick, primary, SiteHead } from '@/components/site/bits'
import { Dates } from '@/components/site/Dates'
import { SearchStatus } from '@/components/site/SearchStatus'
import { WithSite } from '@/components/site/WithSite'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { evenly } from '@/lib/days'
import { useAddress } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, plural, shortAddress } from '@/lib/sites'
import type { NotFoundList, NotFoundRow, NotFoundTitles, Site } from '@/lib/types'
import { useImport } from '@/components/ImportNow'
import { useLoad } from '@/lib/useLoad'

export function NotFound() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Analytics"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Screen key={site.id} site={site} />}</WithSite>
}

function Screen({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const [text, setText] = useState(get('q'))
  const [choosing, setChoosing] = useState(false)
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])

  const asked = new URLSearchParams()
  for (const key of ['range', 'compare', 'q', 'show']) if (get(key)) asked.set(key, get(key))
  const listed = asked.toString()
  if (get('page')) asked.set('page', get('page'))
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<NotFoundList>(`/sites/${site.id}/not-found?${asked}`), [asked.toString()], moving ? 10_000 : null)
  const importing = data?.search.importing ?? false
  // New words are read from every day, which goes on after the screen has loaded.
  const waits = importing || !!data?.search.updating || (!!data?.coming && data.absent)
  if (waits !== moving) setMoving(waits)
  const fetching = useImport(`/sites/${site.id}/analytics/import`, {}, data?.search, reload)
  const narrowed = !!q || !!get('show')
  const words = <button className="btn max-sm:h-10" onClick={() => setChoosing(true)}>Change the wording</button>

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Pages not found" count={data?.search.period && !data.absent ? count(data.total) : undefined}>{data && <Dates search={data.search} asked={params} change={change} />}</SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : data.search.state === 'connect' ? (
        <Blank title="See which missing pages people land on"><Link to="/settings/sites" className={primary}>Connect Google Analytics</Link></Blank>
      ) : (
        <div className="@container min-h-0 flex-1 overflow-auto">
          <div className="space-y-4 px-6 pb-4 max-sm:px-4">
            {error && <Notice tone="over">{error.message}</Notice>}
            <SearchStatus search={data.search} />
            <div className="flex flex-wrap items-center gap-2">
              <Link to={`/sites/${site.id}/analytics`} className="btn max-sm:h-10"><ArrowLeft aria-hidden className="size-3.5" />Analytics</Link>
              <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                <Search aria-hidden className="size-3.5 flex-none" />
                <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search addresses" aria-label="Search addresses" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
              </label>
              <Pick label="Show" value={get('show')} set={(v) => change({ show: v })} options={[['', 'All addresses'], ['ai', 'From AI tools'], ['was_page', 'Have been pages here']]} />
              {words}
              <a className="btn ml-auto max-sm:ml-0 max-sm:h-10" href={`/api/sites/${site.id}/not-found.csv?${listed}`} download><Download aria-hidden className="size-3.5" />Export</a>
            </div>
            <p className="text-[12.5px] text-muted-foreground">Pages whose title says there is nothing there, such as “{data.titles[0]}”. Google Analytics doesn’t say how a page answered, so one with another title isn’t here. To fix an address, send it to a page that helps, or put the page back.</p>
            {data.missing > 0 && !data.absent && !importing && <p className="text-[12.5px] text-muted-foreground">{plural(data.missing, 'day')} of these dates {data.missing === 1 ? 'isn’t' : 'aren’t'} in, so views can be too low.</p>}
            {!!data.search.before && !data.absent && !data.compared && <p className="text-[12.5px] text-muted-foreground">Some days of either period aren’t in, so views aren’t compared.</p>}
            {data.partial && !data.absent && <p className="text-[12.5px] text-muted-foreground">Google estimated some of these figures or left small numbers out.</p>}
          </div>
          <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
            {!data.search.period ? null : data.absent ? (
              data.refused ? <Blank title="Google won’t give these figures for this site" /> : !data.coming ? <Blank title="Pages not found haven’t come in yet"><p className="max-w-[420px] text-muted-foreground">They come with the next import.</p>{fetching.button}{fetching.problem}</Blank> : <Blank title="Pages not found are still coming in"><p className="max-w-[420px] text-muted-foreground">Google is asked for each day on its own, the newest first. This screen looks again by itself.</p></Blank>
            ) : data.rows.length === 0 ? (
              narrowed ? <Blank title="No addresses match"><button className="btn" onClick={() => { setText(''); change({ q: '', show: '' }) }}>Clear</button></Blank>
                : <Blank title="Nobody landed on a missing page"><p className="max-w-[420px] text-muted-foreground">If your missing pages have another title, say what it is.</p>{words}</Blank>
            ) : <ul className="divide-y border-t">{data.rows.map((row) => <Row key={row.name} site={site} row={row} uneven={!!data.search.before && !evenly(data.search)} />)}</ul>}
          </div>
        </div>
      )}
      {data && <Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />}
      {choosing && data && <Words site={site} titles={data.titles} usual={data.usual} close={() => setChoosing(false)} saved={() => { setChoosing(false); void reload() }} />}
    </div>
  )
}

function Row({ site, row, uneven }: { site: Site; row: NotFoundRow; uneven: boolean }) {
  const from = (source: string) => (source ? shortAddress(`https://${source}`, site.home) : 'Unknown')
  const moved = row.before === null ? null : row.views - row.before
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-6 gap-y-2 px-6 py-3 max-sm:px-4 @4xl:grid-cols-[minmax(0,5fr)_minmax(0,4fr)_minmax(0,4fr)_72px]">
      <div className="min-w-0">
        <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="font-medium wrap-anywhere hover:underline">{shortAddress(row.address, site.home)}<ExternalLink aria-hidden className="ml-1 inline size-3 align-baseline text-muted-foreground" /></a>
        <span className="block truncate text-[12.5px] text-muted-foreground" title={row.title}>{row.title}</span>
        {row.made_up && <span className="block text-[12.5px] text-over" title="An AI tool sent someone here, and this site was never seen to have a page at this address.">Likely made up by {row.ai[0]!.source}</span>}
        {row.was_page && <span className="block text-[12.5px] text-over" title="This site has had a page at this address. If it still works, its title only sounds like a missing one.">Has been a page here</span>}
      </div>
      <div className="col-start-1 min-w-0 text-[12.5px] @4xl:col-start-auto">
        <span className="block text-muted-foreground">Came from</span>
        {row.came.map((one) => <span key={one.source} className="block truncate" title={one.source || 'Google doesn’t know'}>{from(one.source)} <span className="tabular-nums text-muted-foreground">{count(one.views)}</span></span>)}
        {row.more > 0 && <span className="block text-muted-foreground">and {count(row.more)} more</span>}
      </div>
      <div className="col-start-1 min-w-0 text-[12.5px] @4xl:col-start-auto">
        <span className="block text-muted-foreground">Closest page</span>
        {row.nearest ? <a href={row.nearest.address} target="_blank" rel="noreferrer" title={row.nearest.address} className="block wrap-anywhere font-medium hover:underline">{row.nearest.title || shortAddress(row.nearest.address, site.home)}</a> : <span>None with a similar address</span>}
      </div>
      <div className="col-start-2 row-start-1 text-right tabular-nums @4xl:col-start-4">
        <span className="block font-medium" title="Times this address was viewed">{count(row.views)}</span>
        {/* Fewer people on a missing page is the better way. */}
        {uneven && row.before !== null ? <span className="block text-[12.5px] text-muted-foreground">was {count(row.before)}</span> : moved !== null && moved !== 0 && <span title={`Was ${count(row.before!)}`} className={`block text-[12.5px] font-medium ${moved < 0 ? 'text-good' : 'text-over'}`}>{moved > 0 ? '+' : '−'}{count(Math.abs(moved))}</span>}
        <span className="block text-[12.5px] text-muted-foreground">{row.views === 1 ? 'view' : 'views'}</span>
      </div>
    </li>
  )
}

function Words({ site, titles, usual, close, saved }: { site: Site; titles: string[]; usual: boolean; close: () => void; saved: () => void }) {
  const [text, setText] = useState(titles.join('\n'))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const save = async (next: string[] | null) => {
    setBusy(true)
    setProblem('')
    try {
      await api.put<NotFoundTitles>(`/sites/${site.id}/not-found/titles`, { titles: next })
      saved()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  const phrases = text.split('\n').map((t) => t.trim()).filter(Boolean)
  return (
    <Dialog open onOpenChange={(open) => !open && !busy && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>What a missing page’s title says</DialogTitle>
          <DialogDescription>Open an address your site doesn’t have and copy a few words from the browser tab. New words are looked for in every day Google has, which can take a while.</DialogDescription>
        </DialogHeader>
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void save(phrases) }}>
          <label className="block space-y-1.5"><span className="font-medium">One phrase on each line</span>
            <textarea value={text} rows={7} disabled={busy} onChange={(e) => setText(e.target.value)} className="w-full rounded-lg border bg-transparent px-3 py-2 outline-none focus-visible:border-ring" />
          </label>
          {problem && <Notice tone="over">{problem}</Notice>}
          <DialogFooter>
            {!usual && <button type="button" className="btn justify-center max-sm:h-10 sm:mr-auto" disabled={busy} onClick={() => void save(null)}>Use the usual ones</button>}
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={!phrases.length || busy}>Save</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
