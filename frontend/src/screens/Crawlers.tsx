// Which search engines and AI tools ask a site for its pages, and what they are given (decision 0187).
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { ArrowDown, ArrowUp, Download, Plus, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Foot, Pick, primary, SiteHead, SortBy } from '@/components/site/bits'
import { CrawlerChart } from '@/components/site/CrawlerChart'
import { CrawlerData } from '@/components/site/CrawlerData'
import { Answer } from '@/components/site/CrawlerHistory'
import { CrawlerPanel } from '@/components/site/CrawlerPanel'
import { Dates } from '@/components/site/Dates'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { answerName, asSearch, gaps, kindName, KINDS, kindsOf, momentName } from '@/lib/crawlers'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, dayName, plural, shortAddress } from '@/lib/sites'
import type { AiReads, AiStep, Crawled, CrawledAddresses, CrawlerRow, MissedPages, Site, UnknownAddresses } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

/** Why a page with no visits found may have had some. */
function lacking(v: AiReads['visits']): string {
  if (v.complete) return ''
  const said = [
    v.missing > 0 && `${plural(v.missing, 'day')} of its figures ${v.missing === 1 ? 'is' : 'are'} missing.`,
    v.unfinished > 0 && `Google may not have finished counting ${plural(v.unfinished, 'day')}.`,
    v.sampled > 0 && `Google worked out ${plural(v.sampled, 'day')} from a sample.`,
    v.held_back > 0 && `Google held back small figures on ${plural(v.held_back, 'day')}.`,
    v.rolled_up > 0 && `Google put its smallest rows together on ${plural(v.rolled_up, 'day')}.`,
  ].filter(Boolean)
  return ` ${said.join(' ')} So a dash is a page with none found, not a page with none.`
}

const LISTS = { crawlers: 'Crawlers', pages: 'Pages', statuses: 'Status codes', missed: 'Not visited', ai: 'Read by AI', unknown: 'Not found' } as const
const STEPS: Record<AiStep, string> = { read: 'Read', asked: 'Asked for, not given', never: 'Not asked for' }
type List = keyof typeof LISTS
type Sort = 'requests' | 'reads' | 'visits' | 'last' | 'crawlers' | 'address'
const SORTS: Record<Sort, string> = { requests: 'Requests', reads: 'Times read', visits: 'Visits from AI', last: 'Last visit', crawlers: 'Crawlers', address: 'Page' }

export function Crawlers() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see crawlers"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Screen key={site.id} site={site} />}</WithSite>
}

const Was = ({ n }: { n: number | null }) => (n === null ? null : <span className="block whitespace-nowrap text-[12.5px] text-muted-foreground">was {count(n)}</span>)

/** How many of a crawler's requests came from it, as far as anyone can tell. */
function Checked({ checks, fakes }: { checks: CrawlerRow['checks']; fakes: () => void }) {
  const all = checks.verified + checks.failed + checks.none
  const said = [checks.verified && `${count(checks.verified)} verified`, checks.failed && `${count(checks.failed)} not from it`, checks.none && `${count(checks.none)} can’t be checked`].filter(Boolean).join(', ')
  if (!all) return <span className="text-muted-foreground">–</span>
  if (checks.none === all) return <span className="text-muted-foreground" title="Its maker gives no way to check, or the log had no address to check.">Can’t be checked</span>
  // Never rounded up to all of them, or down to none.
  const part = (100 * checks.verified) / all
  const percent = checks.verified === all ? 100 : checks.verified ? Math.min(99, Math.max(1, Math.round(part))) : 0
  return <span title={said}>{percent}% verified{checks.failed > 0 && <button className="block text-[12.5px] text-over hover:underline" title="Pages asked for by someone else in its name" onClick={fakes}>{count(checks.failed)} not from it</button>}</span>
}

function Screen({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => {
    const said = params.get(key) ?? ''
    // This list is only ever about AI, and so is all that is shown with it.
    return key === 'kind' && params.get('list') === 'ai' && !said.startsWith('ai') ? 'ai' : said
  }
  const [adding, setAdding] = useState(false)
  const [text, setText] = useState(get('q'))
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])

  const top = new URLSearchParams()
  for (const key of ['range', 'compare', 'kind', 'crawler', 'check', 'files']) if (get(key)) top.set(key, get(key))
  const asked = top.toString()
  const [waiting, setWaiting] = useState(false)
  const loaded = useLoad(async () => ({ crawled: await api.get<Crawled>(`/sites/${site.id}/crawlers?${asked}`), kind: get('kind'), crawler: get('crawler') }), [asked], waiting || adding ? 10_000 : null)
  const { error, fresh, reload } = loaded, data = loaded.data?.crawled
  const more = !!data && (data.state !== 'ready' || data.counting)
  if (more !== waiting) setWaiting(more)

  const list = (get('list') in LISTS ? get('list') : 'crawlers') as List
  const sorts: Sort[] = list === 'ai' ? ['reads', 'visits', 'last', 'address'] : ['requests', 'last', 'crawlers', 'address']
  const sort = sorts.find((s) => s === get('sort')) ?? sorts[0]!
  const direction = get('direction') || (sort === 'address' ? 'asc' : 'desc')
  const table = new URLSearchParams(top)
  const searched = list === 'pages' || list === 'missed' || list === 'ai' || list === 'unknown'
  if (searched) for (const key of { pages: ['q', 'status', 'sort', 'direction'], missed: ['q'], ai: ['q', 'step', 'visited', 'sort', 'direction'], unknown: ['q', 'sort', 'direction'] }[list]) if (get(key)) table.set(key, get(key))
  const listed = table.toString()
  if (get('page')) table.set('page', get('page'))
  const ready = data?.state === 'ready'
  const rows = useLoad<{ list: List; pages?: CrawledAddresses; missed?: MissedPages; ai?: AiReads; unknown?: UnknownAddresses } | null>(async () => {
    if (!ready || !searched) return null
    if (list === 'unknown') return { list, unknown: await api.get<UnknownAddresses>(`/sites/${site.id}/crawlers/unknown?${table}`) }
    if (list === 'ai') return { list, ai: await api.get<AiReads>(`/sites/${site.id}/crawlers/ai?${table}`) }
    if (list === 'pages') return { list, pages: await api.get<CrawledAddresses>(`/sites/${site.id}/crawlers/pages?${table}`) }
    return { list, missed: await api.get<MissedPages>(`/sites/${site.id}/crawlers/missed?${table}`) }
  }, [table.toString(), list, ready, data?.kept_at, data?.counting])
  const found = rows.data?.list === list ? rows.data : null
  const pages = found?.pages, missed = found?.missed, ai = found?.ai, unknown = found?.unknown

  const narrow = useNarrow(1000)
  const over = useNarrow(1280)
  const phone = useNarrow(640)
  const opener = useRef<HTMLElement | null>(null)
  const open = get('open')
  const [openTitle, setOpenTitle] = useState('')
  const show = (key: string, title: string, from: HTMLElement) => {
    opener.current = from
    setOpenTitle(title)
    change({ open: key })
  }
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const beside = !!open && !over
  const go = (next: List, more: Record<string, string> = {}) => {
    setText('')
    const others = next === 'ai' && !get('kind').startsWith('ai')
    change({ list: next === 'crawlers' ? '' : next, q: '', status: '', step: '', visited: '', sort: '', direction: '', open: '', ...(others && { kind: 'ai', crawler: '' }), ...more })
  }
  const clear = () => {
    setText('')
    change({ kind: list === 'ai' ? 'ai' : '', crawler: '', check: '', files: '', q: '', status: '', step: '', visited: '', open: '' })
  }
  const filtered = (get('kind') && !(list === 'ai' && get('kind') === 'ai')) || ['crawler', 'check', 'files'].some((k) => get(k))
  const narrowed = filtered || (list === 'pages' && !!get('status')) || (list === 'ai' && (!!get('step') || !!get('visited'))) || (searched && !!q)
  const reading = data?.dates && fresh ? data : null

  const nameOf = (address: string, title: string) => title || shortAddress(address, site.home)
  const name = (key: string, address: string, title: string) => {
    const said = nameOf(address, title), short = shortAddress(address, site.home)
    return (
      <>
        <button className="block w-full truncate text-left font-medium hover:underline" title={said} aria-expanded={open === key} onClick={(e) => show(key, said, e.currentTarget)}>{said}</button>
        {said !== short && <a href={address} target="_blank" rel="noreferrer" title={address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{short}</a>}
      </>
    )
  }
  const who = (row: Pick<CrawledAddresses['rows'][number], 'crawlers' | 'of'>) => `${row.crawlers.map((c) => c.name).join(', ')}${row.of > row.crawlers.length ? ` and ${row.of - row.crawlers.length} more` : ''}`
  const sortName = (key: Sort) => (key === 'address' && list === 'unknown' ? 'Address' : SORTS[key])
  const heading = (key: Sort, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : '' })}>
        {key === 'last' ? 'Last visit, in UTC' : sortName(key)}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const plain = (label: string, right = true) => <th key={label} scope="col" className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>{label}</th>
  /** The same table for each list: the first column takes what the others leave. */
  const drawn = (widths: number[], head: ReactNode, children: ReactNode) => (
    <div className="px-3 pb-4">
      <table className="w-full table-fixed text-left" style={{ minWidth: 240 + widths.reduce((a, b) => a + b, 0) }}>
        <colgroup><col />{widths.map((w, n) => <col key={n} style={{ width: w }} />)}</colgroup>
        <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground"><tr>{head}</tr></thead>
        <tbody className="tabular-nums [&>tr]:align-top [&_td:first-child]:rounded-l-[10px] [&_td:last-child]:rounded-r-[10px] [&_td]:px-3 [&_td]:py-2.5">{children}</tbody>
      </table>
    </div>
  )
  const line = (key: string, main: ReactNode, facts: ReactNode[]) => (
    <li key={key} className="px-6 py-3 max-sm:px-4">
      {main}
      <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">{facts.filter(Boolean).map((f, n) => <span key={n} className="min-w-0 max-w-full">{f}</span>)}</span>
    </li>
  )
  const fakes = (c: CrawlerRow) => () => go('pages', { crawler: c.id, check: 'failed' })
  const checked = (c: CrawlerRow) => <Checked key="c" checks={c.checks} fakes={fakes(c)} />
  // One that only came before these dates has no pages to go to.
  const crawler = (c: CrawlerRow) => (
    <>
      {c.now || c.checks.failed ? <button className="block w-full truncate text-left font-medium hover:underline" title={`Pages ${c.name} asked for`} onClick={c.now ? () => go('pages', { crawler: c.id }) : fakes(c)}>{c.name}</button> : <span className="block truncate font-medium">{c.name}</span>}
      <span className="block truncate text-[12.5px] text-muted-foreground">{kindName(c.kind)}{c.maker && c.maker !== c.name && `, ${c.maker}`}{c.about && <>. <a href={c.about} target="_blank" rel="noreferrer" className="hover:text-foreground hover:underline" aria-label={`About ${c.name}`}>About</a></>}</span>
    </>
  )
  const answer = (s: Crawled['statuses'][number]) => {
    const said = <><Answer status={s.status} /> <span className="font-normal text-muted-foreground">{answerName(s.status)}</span></>
    return s.pages ? <button className="block w-full truncate text-left font-medium hover:underline" title={`Pages answered with ${s.status}`} onClick={() => go('pages', { status: String(s.status) })}>{said}</button> : <span className="block truncate font-medium">{said}</span>
  }
  const noted = (reason: string) => <Blank title={reason}>{narrowed && <button className="btn" onClick={clear}>Clear</button>}</Blank>

  const body = () => {
    if (!data) return null
    // Every list would be empty, or every page not visited, for want of a log and not of crawlers.
    // Google Analytics can still have visits on dates the log has nothing for.
    if (!data.chart?.now && !(list === 'ai' && (!found || ai?.visits.state === 'held'))) return <Blank title="Nothing came in on these dates" />
    if (list === 'crawlers') {
      if (!data.crawlers.length) return noted(narrowed ? 'No crawlers match' : 'No crawler came on these dates')
      return narrow ? <ul className="divide-y">{data.crawlers.map((c) => line(c.id, crawler(c), [plural(c.now, 'request'), c.before !== null && `was ${count(c.before)}`, checked(c), plural(c.pages, 'page'), c.errors > 0 && <span className="text-over">{plural(c.errors, 'error')}</span>, c.last && `last ${momentName(c.last)} UTC`]))}</ul> : drawn([110, 150, 90, 90, 170], <>{plain('Crawler', false)}{plain('Requests')}{plain('Checked', false)}{plain('Pages')}{plain('Errors')}{plain('Last visit, in UTC')}</>,
          data.crawlers.map((c) => (
            <tr key={c.id} className="hover:bg-muted">
              <td>{crawler(c)}</td><td className="text-right">{count(c.now)}<Was n={c.before} /></td><td>{checked(c)}</td><td className="text-right">{count(c.pages)}</td>
              <td className="text-right">{c.errors ? <button className="text-over hover:underline" title="Pages answered with an error" onClick={() => go('pages', { crawler: c.id, status: 'errors' })}>{count(c.errors)}</button> : 0}</td>
              <td className="text-right">{c.last ? momentName(c.last) : '–'}</td>
            </tr>
          )))
    }
    if (list === 'statuses') {
      if (!data.statuses.length) return noted(narrowed ? 'Nothing matches' : 'No crawler came on these dates')
      return narrow ? <ul className="divide-y">{data.statuses.map((s) => line(String(s.status), answer(s), [plural(s.now, 'request'), s.before !== null && `was ${count(s.before)}`, plural(s.pages, 'page')]))}</ul> : drawn([130, 110], <>{plain('Status code', false)}{plain('Requests')}{plain('Pages')}</>,
          data.statuses.map((s) => <tr key={s.status} className="hover:bg-muted"><td>{answer(s)}</td><td className="text-right">{count(s.now)}<Was n={s.before} /></td><td className="text-right">{count(s.pages)}</td></tr>))
    }
    if (!found) {
      return rows.error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{rows.error.message}</p><button className="btn" onClick={() => void rows.reload()}>Try again</button></Blank>
        : <p className="px-6 pb-6 text-muted-foreground max-sm:px-4">Loading…</p>
    }
    if (pages) {
      if (!pages.rows.length) return noted(narrowed ? 'No pages match' : 'No crawler came on these dates')
      const mark = (r: { page: string | null; at: string }) => r.page ?? `at:${r.at}`
      return narrow ? <ul className="divide-y">{pages.rows.map((r) => line(r.at, name(mark(r), r.address, r.title), [plural(r.now, 'request'), r.before !== null && `was ${count(r.before)}`, who(r), <Answer key="s" status={r.status} />, `last ${momentName(r.last)} UTC`]))}</ul> : drawn(beside ? [100, 80] : [100, 220, 170, 80], <>{heading('address')}{heading('requests', true)}{!beside && heading('crawlers')}{!beside && heading('last', true)}{plain('Answer')}</>,
          pages.rows.map((r) => (
            <tr key={r.at} className={open === mark(r) ? 'bg-muted' : 'hover:bg-muted'}>
              <td>{name(mark(r), r.address, r.title)}</td><td className="text-right">{count(r.now)}<Was n={r.before} /></td>
              {!beside && <td title={who(r)}><span className="line-clamp-2">{who(r)}</span></td>}{!beside && <td className="text-right">{momentName(r.last)}</td>}<td className="text-right"><Answer status={r.status} /></td>
            </tr>
          )))
    }
    if (unknown) {
      if (!unknown.rows.length) return noted(narrowed ? 'No addresses match' : 'No crawler asked for a page that was never there')
      const near = (r: UnknownAddresses['rows'][number]) => r.closest && <button className="block min-w-0 max-w-full truncate text-left hover:underline" title={r.closest.address} aria-expanded={open === r.closest.page} onClick={(e) => show(r.closest!.page, nameOf(r.closest!.address, r.closest!.title), e.currentTarget)}>{nameOf(r.closest.address, r.closest.title)}</button>
      return narrow ? <ul className="divide-y">{unknown.rows.map((r) => line(r.at, name(`at:${r.at}`, r.address, ''), [plural(r.now, 'request'), r.before !== null && `was ${count(r.before)}`, who(r), <Answer key="s" status={r.status} />, `last ${momentName(r.last)} UTC`, r.closest && <span key="c" className="flex min-w-0 gap-1">closest: {near(r)}</span>]))}</ul> : drawn(beside ? [220, 100] : [220, 100, 200, 170], <>{heading('address')}{plain('Closest page', false)}{heading('requests', true)}{!beside && heading('crawlers')}{!beside && heading('last', true)}</>,
          unknown.rows.map((r) => (
            <tr key={r.at} className={open === `at:${r.at}` ? 'bg-muted' : 'hover:bg-muted'}>
              <td>{name(`at:${r.at}`, r.address, '')}</td><td>{near(r) ?? <span className="text-muted-foreground">None is close</span>}</td><td className="text-right">{count(r.now)}<Was n={r.before} /></td>
              {!beside && <td title={who(r)}><span className="line-clamp-2">{who(r)}</span></td>}{!beside && <td className="text-right">{momentName(r.last)}</td>}
            </tr>
          )))
    }
    if (ai) {
      if (!ai.rows.length) return ai.steps && !(ai.steps.read + ai.steps.asked + ai.steps.never) ? <Blank title="This site has no pages yet"><Link to="/settings/sites" className="btn">Find its pages</Link></Blank> : noted('No pages match')
      // One it wasn't always given says how often it asked.
      const asks = (r: AiReads['rows'][number]) => (r.asks ?? 0) > (r.reads ?? 0) && `asked ${plural(r.asks ?? 0, 'time')}`
      const came = ai.visits.state !== 'none', unsure = ai.visits.state === 'held' ? 'None found, but Google’s figures for these dates aren’t whole' : 'Not known'
      return narrow ? <ul className="divide-y">{ai.rows.map((r) => line(r.page, name(r.page, r.address, r.title), [r.step === 'unknown' ? null : r.step === 'read' ? `read ${plural(r.reads ?? 0, 'time')}` : STEPS[r.step], asks(r), r.visits !== null && `${plural(r.visits, 'visit')} from AI`, who(r), r.status !== null && <Answer key="s" status={r.status} />, r.last && `last ${momentName(r.last)} UTC`]))}</ul> : drawn([170, ...(came ? [130] : []), ...(beside ? [] : [220, 170, 80])], <>{heading('address')}{heading('reads')}{came && heading('visits', true)}{!beside && plain('Crawlers', false)}{!beside && heading('last', true)}{!beside && plain('Answer')}</>,
          ai.rows.map((r) => (
            <tr key={r.page} className={open === r.page ? 'bg-muted' : 'hover:bg-muted'}>
              <td>{name(r.page, r.address, r.title)}</td>
              <td>{r.step === 'unknown' ? <span title="Not known: no log came in on these dates">–</span> : r.step === 'read' ? count(r.reads ?? 0) : <span className={r.step === 'asked' ? 'text-over' : 'text-muted-foreground'}>{STEPS[r.step]}</span>}{asks(r) && <span className="block text-[12.5px] text-muted-foreground">{asks(r)}</span>}</td>
              {came && <td className="text-right">{r.visits === null ? <span title={unsure}>–</span> : count(r.visits)}</td>}
              {!beside && <td title={who(r)}><span className="line-clamp-2">{who(r) || '–'}</span></td>}{!beside && <td className="text-right">{r.last ? momentName(r.last) : '–'}</td>}{!beside && <td className="text-right">{r.status === null ? '–' : <Answer status={r.status} />}</td>}
            </tr>
          )))
    }
    if (!missed?.rows.length) return !missed?.all ? <Blank title="This site has no pages yet"><Link to="/settings/sites" className="btn">Find its pages</Link></Blank> : noted(q ? 'No pages match' : 'Every page was asked for')
    const last = (iso: string | null) => (iso ? dayName(iso, true) : 'Never seen')
    return narrow ? <ul className="divide-y">{missed.rows.map((r) => line(r.page, name(r.page, r.address, r.title), [r.last ? `Last ${last(r.last)}` : last(null)]))}</ul> : drawn([170], <>{plain('Page', false)}{plain('Last visit')}</>,
        missed.rows.map((r) => <tr key={r.page} className={open === r.page ? 'bg-muted' : 'hover:bg-muted'}><td>{name(r.page, r.address, r.title)}</td><td className="text-right text-muted-foreground">{last(r.last)}</td></tr>))
  }

  // Whose requests are counted, as the filters have it.
  const whose = get('crawler') || get('kind') !== 'ai' ? 'The crawlers chosen' : 'AI crawlers'
  const given = {
    failed: 'Requests that weren’t from the AI crawler they named were given',
    verified: `${whose}, in requests known to be theirs, were given`,
    all: `${whose}, and others using their names, were given`,
  }[get('check')] ?? `${whose} were given`
  const save = <a className="btn ml-auto max-sm:ml-0 max-sm:h-10" href={`/api/sites/${site.id}/${list === 'ai' || list === 'unknown' ? `crawlers/${list}.csv?` : `crawlers.csv?by=${list}&`}${listed}`} download><Download aria-hidden className="size-3.5" />Export</a>
  const add = <button className="btn max-sm:h-10" onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" />Add data</button>
  const shown = pages ?? missed ?? ai ?? unknown
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Crawlers">{data?.dates && <>{add}<Dates search={asSearch(data.dates)} asked={params} change={(next) => change({ ...next, open: '' })} /></>}</SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : !data.chart ? (
        <Blank title={data.state === 'none' ? 'See which search engines and AI tools read this site' : 'Nothing from a crawler yet'}>
          <p className="max-w-[460px] text-muted-foreground">{data.state === 'none' ? 'It comes from your server’s log, as most crawlers never run a script on the page.' : 'This screen fills in by itself once a crawler’s visit comes in.'}</p>
          {data.lost > 0 && <p className="text-muted-foreground">{plural(data.lost, 'request')} came in and couldn’t be counted.</p>}
          <button className={primary} onClick={() => setAdding(true)}>{data.state === 'none' ? 'Add data' : 'See what has arrived'}</button>
        </Blank>
      ) : (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="@container min-h-0 flex-1 overflow-auto">
              <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
                {error && <Notice tone="over">{error.message}</Notice>}
                {data.suspect && <Notice>Nearly every check on who sent these failed. The log probably has the address of a proxy in front of the site, and not the visitor’s.{get('check') !== 'all' && <button className="ml-2 font-semibold underline underline-offset-2" onClick={() => change({ check: 'all', open: '' })}>Show every request</button>}</Notice>}
                <div className="flex flex-wrap items-center gap-2">
                  <Pick label="Kind" value={get('kind')} set={(v) => change({ kind: v, crawler: '', open: '' })} options={list === 'ai' ? [['ai', 'AI, both kinds'], ...kindsOf('ai').map((k): [string, string] => [k.id, k.label])] : [['', 'All kinds'], ['search', 'Search'], ['ai', 'AI, both kinds'], ...KINDS.slice(1).map((k): [string, string] => [k.id, k.label])]} />
                  <Pick label="Crawler" value={get('crawler')} set={(v) => change({ crawler: v, open: '' })} className="max-w-[200px]" options={[['', 'All crawlers'], ...data.known.filter((c) => kindsOf(get('kind')).some((k) => k.id === c.kind)).map((c): [string, string] => [c.id, c.name])]} />
                  <Pick label="Check" value={get('check')} set={(v) => change({ check: v, open: '' })} options={[['', 'All but fakes'], ['verified', 'Verified only'], ['failed', 'Fakes only'], ['all', 'Every request']]} />
                  <Pick label="Files" value={get('files')} set={(v) => change({ files: v, open: '' })} options={[['', 'Pages only'], ['true', 'Pages and files']]} />
                  {filtered && <button className="btn max-sm:h-10" onClick={() => change({ kind: list === 'ai' ? 'ai' : '', crawler: '', check: '', files: '', open: '' })}>Clear</button>}
                </div>
                <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}><CrawlerChart now={data.chart.now} before={data.chart.before} points={data.chart.points} height={phone ? 180 : 230} kind={loaded.data?.crawler ? data.known.find((c) => c.id === loaded.data?.crawler)?.kind : loaded.data?.kind} /></div>
                <div className="flex flex-wrap items-center gap-2">
                  <span role="group" aria-label="List" className="seg max-sm:flex-wrap">{(Object.keys(LISTS) as List[]).map((l) => <button key={l} aria-pressed={list === l} className="max-sm:h-9!" onClick={() => go(l)}>{LISTS[l]}</button>)}</span>
                  {!searched && save}
                </div>
                {searched && <div className="flex min-h-8 flex-wrap items-center gap-2">
                    <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                      <Search aria-hidden className="size-3.5 flex-none" />
                      <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search URLs" aria-label="Search URLs" maxLength={1000} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                    </label>
                  {list === 'pages' && <Pick label="Status code" value={get('status')} set={(v) => change({ status: v })} options={[['', 'Any answer'], ['2', '2xx, OK'], ['3', '3xx, sent elsewhere'], ['errors', 'Any error'], ['4', '4xx, refused or missing'], ['5', '5xx, server error'], ...(/^\d{3}$/.test(get('status')) ? [[get('status'), `${get('status')}, ${answerName(Number(get('status')))}`] as [string, string]] : [])]} />}
                  {list === 'ai' && (ai?.visits.state === 'held' || !!get('visited')) && <Pick label="Visits" value={get('visited')} set={(v) => change({ visited: v, open: '' })} options={[['', 'Visits or none'], ['yes', 'Visited from AI'], ...(ai?.visits.complete || get('visited') === 'no' ? [['no', 'No visits from AI'] as [string, string]] : []), ...((ai?.visits.state === 'held' && !ai.visits.complete) || get('visited') === 'unsure' ? [['unsure', 'None found, not certain'] as [string, string]] : [])]} />}
                  {list === 'ai' && <Pick label="Step" value={get('step')} set={(v) => change({ step: v, open: '' })} options={[['', `All pages${ai?.steps ? `, ${count(ai.steps.read + ai.steps.asked + ai.steps.never)}` : ''}`], ...(Object.keys(STEPS) as AiStep[]).map((s): [string, string] => [s, `${STEPS[s]}${ai?.steps ? `, ${count(ai.steps[s])}` : ''}`])]} />}
                  {(list === 'pages' || list === 'ai' || list === 'unknown') && narrow && <SortBy value={sort} set={(s) => change({ sort: s, direction: '' })} options={sorts.map((s) => [s, sortName(s)])} />}
                  {save}
                </div>}
                {rows.error && found && <Notice tone="over">{rows.error.message}</Notice>}
                {list === 'missed' && !!missed?.all && missed.total > 0 && <p className="text-[12.5px] text-muted-foreground">{count(missed.total)} of {plural(missed.all, 'page')} not asked for on these dates{get('kind') || get('crawler') ? ' by the crawlers chosen' : ''}.</p>}
                {ai?.steps && ai.total > 0 && <p className="text-[12.5px] text-muted-foreground">{given} {count(ai.steps.read)} of {plural(ai.steps.read + ai.steps.asked + ai.steps.never, 'page')} on these dates. That doesn’t show whether a page was used in an answer.</p>}
                {ai && !ai.steps && ai.total > 0 && <p className="text-[12.5px] text-muted-foreground">No log came in on these dates, so what AI crawlers read isn’t known.</p>}
                {ai && (ai.total > 0 || ai.visits.state === 'held') && <p className="text-[12.5px] text-muted-foreground">
                  {ai.visits.state === 'none' ? <><Link to="/settings/sites" className="font-semibold underline underline-offset-2">Connect Google Analytics</Link> to see which pages people came to from AI tools.</>
                    : ai.visits.state === 'absent' ? 'Google Analytics has no figures for visits from AI tools on these dates.'
                      : <><Link to={`/sites/${site.id}/analytics?cut=ai`} className="font-semibold underline underline-offset-2">Links in AI tools</Link> brought {plural(ai.visits.sessions, 'visit')} to {plural(ai.visits.pages, 'page')}, by Google Analytics. The real number is higher, as many arrive with no source.{lacking(ai.visits)}</>}
                </p>}
                {searched && reading && reading.elsewhere > 0 && <p className="text-[12.5px] text-muted-foreground">{plural(reading.elsewhere, 'request')} for more addresses than can be listed {reading.elsewhere === 1 ? 'is' : 'are'} only in the totals{(list === 'ai' || list === 'missed') && ', so a page here may have been asked for'}.</p>}
                {!!unknown?.total && <p className="text-[12.5px] text-muted-foreground">Addresses that never worked in this log and aren’t pages of this site. Redirect one to its closest page if that is what was meant.</p>}
                {data.counting && <p role="status" className="text-[12.5px] text-muted-foreground">Still counting a log file. These figures go up until it’s done.</p>}
                {data.dates && gaps(data.dates) && <p className="text-[12.5px] text-muted-foreground">{gaps(data.dates)}</p>}
                {data.lost > 0 && <p className="text-[12.5px] text-muted-foreground">{plural(data.lost, 'request')} came in and couldn’t be counted.</p>}
              </div>
              <div className={(searched ? rows.fresh : fresh) ? '' : 'opacity-60'} aria-busy={searched ? !rows.fresh : !fresh}>{body()}</div>
            </div>
            {shown && <Foot total={shown.total} page={shown.page} size={shown.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} />}
          </div>
          {open && <CrawlerPanel site={site} open={open.startsWith('at:') ? { at: open.slice(3) } : { page: open }} title={openTitle || (open.startsWith('at:') ? open.slice(3) : 'Page')} asked={asked} over={over} close={close} />}
        </div>
      )}
      {adding && <CrawlerData site={site} close={() => { setAdding(false); void reload() }} />}
    </div>
  )
}
