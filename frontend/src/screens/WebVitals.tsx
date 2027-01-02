// How fast real people found a site and its pages, and what part of its clicks goes to those that pass (decision 0199).
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ArrowDown, ArrowUp, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Foot, Pick, primary, SiteHead, SortBy } from '@/components/site/bits'
import { Explain } from '@/components/site/Explain'
import { FORMS, VitalsPanel } from '@/components/site/VitalsPanel'
import { AboutFigures, dot, Figures, tone } from '@/components/site/VitalsParts'
import { WithSite } from '@/components/site/WithSite'
import { api, ApiError } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, plural, shortAddress } from '@/lib/sites'
import type { Site, VitalsForm, VitalsList, VitalsMetric, VitalsRow, VitalsStanding, VitalsState } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { figure, isEmpty, METRIC_KEYS, METRICS, part, PROBLEMS, RATINGS, STATE_KEYS, STATES } from '@/lib/vitals'

type Sort = 'title' | 'clicks' | VitalsMetric
const first = (sort: Sort) => (sort === 'title' ? 'asc' : 'desc')
const FILL: Record<VitalsState, string> = { passes: 'bg-good', fails: 'bg-over', unsure: 'bg-warn', none: 'bg-muted-foreground', unknown: 'bg-track' }
const GUIDE = 'https://docs.openoptimize.io/web-vitals/'

export function WebVitals() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Core Web Vitals"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <Screen key={site.id} site={site} />}</WithSite>
}

function Screen({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  const form: VitalsForm = get('form') === 'desktop' ? 'desktop' : 'phone'
  const [text, setText] = useState(get('q'))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [reading, setReading] = useState(false)
  const [paused, setPaused] = useState(false)
  const changing = useRef(change)
  changing.current = change
  const q = get('q')
  useEffect(() => {
    if (text.trim() === q) return
    const timer = window.setTimeout(() => changing.current({ q: text.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [text, q])
  const asked = new URLSearchParams({ form })
  for (const key of ['q', 'state', 'sort', 'direction', 'page']) if (get(key)) asked.set(key, get(key))
  const base = `/sites/${site.id}/web-vitals`
  // A pause ends by itself, some minutes on.
  const every = reading ? 5000 : paused ? 60_000 : null
  const standing = useLoad(() => api.get<VitalsStanding>(base), [], every)
  const pages = useLoad(() => api.get<VitalsList>(`${base}/pages?${asked}`), [asked.toString()], every)
  const state = standing.data
  const data = pages.data
  const now = !!state?.reading
  const reload = useRef(pages.reload)
  reload.current = pages.reload
  useEffect(() => {
    setReading((was) => {
      // The last answers can come after the list was last loaded.
      if (was && !now) void reload.current()
      return now
    })
  }, [now])

  useEffect(() => setPaused(state?.problem === 'quota'), [state?.problem])

  const list = useNarrow(1000)
  const over = useNarrow(1280)
  const phone = useNarrow(640)
  const open = get('open')
  const beside = !!open && !over
  const opener = useRef<HTMLElement | null>(null)
  const show = (row: VitalsRow, from: HTMLElement) => {
    opener.current = from
    change({ open: row.id })
  }
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  const send = async (work: () => Promise<VitalsStanding>) => {
    setBusy(true)
    setProblem('')
    try {
      standing.set(await work())
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  const automatic = (on: boolean) => void send(() => api.put<VitalsStanding>(`${base}/automatic`, { on }))
  const figures = !!state && state.shares[form].clicks !== null
  const sort = (get('sort') || (figures ? 'clicks' : 'title')) as Sort
  const direction = get('direction') || first(sort)
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const started = !!state && (state.on || state.site.phone.checked !== null || state.site.desktop.checked !== null || state.shares.phone.pages.unknown < state.pages)
  const failed = standing.error && !state ? standing.error : pages.error && !data ? pages.error : null
  const start = <button className={primary} disabled={busy} onClick={() => automatic(true)}>Start checking</button>

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Core Web Vitals">
        {started && state.on && <button className="btn max-sm:h-10" disabled={busy} onClick={() => automatic(false)}>Stop checking</button>}
        {started && !state.on && state.ready && start}
      </SiteHead>
      {!state || !data ? (
        failed ? <Blank title="This didn’t load"><p className="text-muted-foreground">{failed.message}</p><button className="btn" onClick={() => { void standing.reload(); void pages.reload() }}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : !started && !state.ready ? (
        <Blank title="See how fast people find your pages">
          <p className="max-w-[420px] text-muted-foreground">Google publishes this for free, from people using Chrome. Whoever runs this install has to add a Google key first.</p>
          <a href={GUIDE} target="_blank" rel="noreferrer" className={primary}>How to add the key</a>
        </Blank>
      ) : !started ? (
        <Blank title="See how fast people find your pages">
          <p className="max-w-[420px] text-muted-foreground">Google is asked about your site and each page once a week, for free. It has figures only for pages enough people visit in Chrome.</p>
          {problem && <Notice tone="over">{problem}</Notice>}
          {start}
        </Blank>
      ) : (
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="@container min-h-0 flex-1 overflow-auto">
              <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
                {(standing.error || pages.error) && <Notice tone="over">{(standing.error ?? pages.error)!.message}</Notice>}
                {problem && <Notice tone="over">{problem}</Notice>}
                {!state.ready && <Notice>This install no longer has a Google key for this, so nothing new comes in.<a href={GUIDE} target="_blank" rel="noreferrer" className="ml-1.5 font-semibold underline underline-offset-2">How to add it</a></Notice>}
                {state.ready && state.problem && <Notice tone={state.problem === 'key' || state.problem === 'api-off' ? 'over' : 'low'}>{PROBLEMS[state.problem]}{state.problem !== 'quota' && !state.reading && <button disabled={busy} className="ml-1.5 font-semibold underline underline-offset-2" onClick={() => void send(() => api.post<VitalsStanding>(`${base}/again`, {}))}>Try again now</button>}</Notice>}
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <span className="seg" role="group" aria-label="Device">
                    {(Object.keys(FORMS) as VitalsForm[]).map((f) => <button key={f} aria-pressed={form === f} onClick={() => change({ form: f === 'phone' ? '' : f })}>{FORMS[f]}</button>)}
                  </span>
                  {state.reading && <span role="status" className="text-muted-foreground">Asking Google. {state.shares[form].pages.unknown > 0 && `${plural(state.shares[form].pages.unknown, 'page')} to go.`}</span>}
                </div>
                <div className="grid gap-4 @[900px]:grid-cols-2">
                  <section aria-label="Whole site" className="min-w-0 rounded-[12px] border p-4">
                    <h2 className="flex items-center font-medium text-muted-foreground">All of {state.origin.replace(/^https?:\/\//, '')}<AboutFigures /></h2>
                    <Figures key={form} of={state.site[form]} height={phone ? 100 : 120} />
                    {isEmpty(state.site[form]) && state.site[form].state === 'none' && <p className="mt-1 text-muted-foreground">Google has no figures for this site on {form === 'phone' ? 'phones' : 'computers'}.</p>}
                  </section>
                  <Share state={state} form={form} picked={get('state')} pick={(s) => change({ state: get('state') === s ? '' : s })} />
                </div>
                <div className="flex min-h-8 flex-wrap items-center gap-2">
                  <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
                    <Search aria-hidden className="size-3.5 flex-none" />
                    <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search pages" aria-label="Search pages" className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
                  </label>
                  <Pick label="Result" value={get('state')} set={(s) => change({ state: s })} options={[['', 'Any result'], ...STATE_KEYS.map((s): [string, string] => [s, `${STATES[s][0]} (${count(state.shares[form].pages[s])})`])]} />
                  {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: first(s as Sort) })} options={[...(figures ? [['clicks', 'Clicks'] as [string, string]] : []), ...METRIC_KEYS.map((m): [string, string] => [m, METRICS[m].name]), ['title', 'Title']]} />}
                </div>
              </div>
              <div className={pages.fresh ? '' : 'opacity-60'} aria-busy={!pages.fresh}>
                {data.rows.length === 0 ? (
                  state.pages === 0 ? <Blank title="Find this site’s pages first"><Link to={`/sites/${site.id}/pages`} className={primary}>Open Pages</Link></Blank>
                    : <Blank title="No pages match"><button className="btn" onClick={() => { setText(''); change({ q: '', state: '' }) }}>Clear</button></Blank>
                ) : list ? (
                  <ul className="divide-y">
                    {data.rows.map((row) => {
                      const address = shortAddress(row.address, site.home)
                      return (
                        <li key={row.id}>
                          <button className="w-full px-6 py-3 text-left max-sm:px-4" onClick={(e) => show(row, e.currentTarget)}>
                            <span className="line-clamp-2 wrap-anywhere font-medium">{row.title || address}</span>
                            {row.title && <span className="block truncate text-[12.5px] text-muted-foreground">{address}</span>}
                            <span className={`mt-0.5 block font-medium ${tone(row.state)}`}>{STATES[row.state][0]}</span>
                            <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                              {METRIC_KEYS.map((m) => row[m] !== null && <span key={m} className="inline-flex items-center gap-1.5">{dot(row.ratings[m])}{METRICS[m].name} {figure(m, row[m])}{row.ratings[m] && <span className="sr-only">, {RATINGS[row.ratings[m]][0]}</span>}</span>)}
                              {row.clicks !== null && <span>{plural(row.clicks, 'click')}</span>}
                            </span>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                ) : (
                  <div className="px-3 pb-4">
                    <table className="w-full table-fixed text-left" style={{ minWidth: 680 }}>
                      <colgroup><col /><col style={{ width: 150 }} />{METRIC_KEYS.map((m) => <col key={m} style={{ width: beside ? 90 : 116 }} />)}{figures && <col style={{ width: 90 }} />}</colgroup>
                      <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                        <tr>{sorter('title', 'Page')}<th scope="col" className="px-3 py-2 font-medium">Result</th>{METRIC_KEYS.map((m) => sorter(m, METRICS[m].name, true))}{figures && sorter('clicks', 'Clicks', true)}</tr>
                      </thead>
                      <tbody>
                        {data.rows.map((row) => {
                          const address = shortAddress(row.address, site.home)
                          const title = row.title || address
                          return (
                            <tr key={row.id} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row.id === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                              <td className="px-3 py-2.5">
                                <button className="block w-full truncate text-left font-medium hover:underline" title={title} aria-expanded={row.id === open} onClick={(e) => show(row, e.currentTarget)}>{title}</button>
                                {row.title && <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate text-[12.5px] text-muted-foreground hover:text-foreground hover:underline">{address}</a>}
                              </td>
                              <td className={`px-3 py-2.5 ${tone(row.state)}`}>{STATES[row.state][0]}</td>
                              {METRIC_KEYS.map((m) => <td key={m} className="px-3 py-2.5 text-right tabular-nums"><span className="inline-flex items-center gap-1.5">{dot(row.ratings[m])}{figure(m, row[m])}{row.ratings[m] && <span className="sr-only">, {RATINGS[row.ratings[m]][0]}</span>}</span></td>)}
                              {figures && <td className="px-3 py-2.5 text-right tabular-nums">{row.clicks === null ? '–' : count(row.clicks)}</td>}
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
          {open && <VitalsPanel site={site} id={open} form={form} over={over} every={every} close={close} />}
        </div>
      )}
    </div>
  )
}

/** What part of the site's clicks, or of its pages when nobody knows the clicks, goes to pages that pass. */
function Share({ state, form, picked, pick }: { state: VitalsStanding; form: VitalsForm; picked: string; pick: (state: VitalsState) => void }) {
  const { pages, clicks } = state.shares[form]
  const of = clicks ?? pages
  const all = STATE_KEYS.reduce((n, s) => n + of[s], 0)
  return (
    <section aria-label="Pages that pass" className="min-w-0 rounded-[12px] border p-4">
      <h2 className="flex items-center font-medium text-muted-foreground">
        {clicks ? 'Clicks to pages that pass' : 'Pages that pass'}
        <Explain of="pages that pass">
          {clicks ? <p>Clicks from Google search in the last 28 days with figures, from every kind of device, to the pages in this site’s list. Clicks to other addresses aren’t counted.</p> : <p>Connect Search Console to see what part of your clicks goes to them.</p>}
          <p>Pages without data are kept apart, as nobody knows whether they pass.</p>
        </Explain>
      </h2>
      <b className="block text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{of.passes + of.fails > 0 ? part(of.passes, all) : '–'}</b>
      <div aria-hidden className="mt-3 flex h-2 gap-px overflow-hidden rounded-full bg-track">
        {STATE_KEYS.filter((s) => of[s] > 0).map((s) => <span key={s} className={FILL[s]} style={{ width: `${(of[s] / all) * 100}%` }} />)}
      </div>
      <ul className="-mx-2 mt-3">
        {STATE_KEYS.filter((s) => pages[s] > 0 || of[s] > 0).map((s) => (
          <li key={s} className={`flex items-center rounded-lg ${picked === s ? 'bg-muted' : 'hover:bg-muted'}`}>
            <button aria-pressed={picked === s} className="flex min-w-0 flex-1 items-center gap-2 px-2 py-1.5 text-left" onClick={() => pick(s)}>
              <span aria-hidden className={`size-1.5 flex-none rounded-full ${FILL[s]}`} />
              <span className="min-w-0 flex-1">{STATES[s][0]}</span>
              <span className="tabular-nums text-muted-foreground">{plural(pages[s], 'page')}</span>
              {clicks && <b className="w-[72px] text-right font-semibold tabular-nums">{part(clicks[s], all)}</b>}
            </button>
            <Explain of={STATES[s][0]}>{STATES[s][1]}</Explain>
          </li>
        ))}
      </ul>
    </section>
  )
}
