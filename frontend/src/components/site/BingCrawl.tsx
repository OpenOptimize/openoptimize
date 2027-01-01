// Bing's crawling of a site, and the pages other sites link to (decision 0182).
import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { lengthOf, plusDays } from '@/lib/days'
import { useAddress } from '@/lib/page'
import { count, dayName, plural, shortAddress } from '@/lib/sites'
import type { BingCrawl, BingIssues, BingLinks, BingSources, ChartPoint, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Blank, Foot, Pick } from './bits'
import { pageLink } from './BingPanel'
import { LineChart } from './LineChart'

const action = 'btn flex-none max-sm:h-10'
const small = 'block text-[12.5px] text-muted-foreground'
const CHARTS = [['in_index', 'Pages in Bing’s index'], ['crawled', 'Pages crawled'], ['errors', 'Crawl errors']] as const
const CODES = [
  ['code_2xx', 'OK (2xx)'], ['code_301', 'Moved (301)'], ['code_302', 'Moved (302)'], ['code_4xx', 'Client error (4xx)'], ['code_5xx', 'Server error (5xx)'],
  ['other_codes', 'Other codes'], ['blocked_by_robots', 'Blocked by robots.txt'], ['dns_failures', 'DNS failures'], ['timeouts', 'Timeouts'],
] as const
const day = (moment: string) => dayName(moment.slice(0, 10), true)

/** One point a day from the first to the last. A day Bing gave nothing for breaks the line. */
function points(days: BingCrawl['days'], key: (typeof CHARTS)[number][0]): ChartPoint[] {
  if (!days.length) return []
  const held = new Map(days.map((d) => [d.day, d[key]]))
  const first = days[0]!.day
  return Array.from({ length: lengthOf({ start: first, end: days.at(-1)!.day }) }, (_, n) => {
    const at = plusDays(first, n)
    const value = held.get(at) ?? null
    return { start: at, end: at, now: value === null ? null : { clicks: value, impressions: 0, ctr: null, position: null }, before: null, before_start: null, before_end: null, part: false }
  })
}

function Loading({ error, reload }: { error: { message: string } | null; reload: () => unknown }) {
  return error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
    : <p className="px-6 pb-6 text-muted-foreground max-sm:px-4">Loading…</p>
}

export function BingCrawlView({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const days = params.get('days') || '90'
  const page = params.get('page') || '1'
  const crawl = useLoad(() => api.get<BingCrawl>(`/sites/${site.id}/bing/crawl?days=${days}`), [days])
  const issues = useLoad(() => api.get<BingIssues>(`/sites/${site.id}/bing/crawl/issues?page=${page}`), [page])
  const data = crawl.data
  if (!data) return <Loading error={crawl.error} reload={crawl.reload} />
  return (
    <>
      <div className="@container min-h-0 flex-1 overflow-auto px-6 pb-6 max-sm:px-4">
        <div className="space-y-6">
          {data.days.length === 0 ? <Notice>{data.note || 'Bing has given no crawl figures for this site.'}</Notice> : (
            <section aria-label="Crawling" className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-muted-foreground">{dayName(data.days[0]!.day, true)} to {dayName(data.days.at(-1)!.day, true)}</p>
                <Pick label="Days" value={days} set={(v) => change({ days: v === '90' ? '' : v })} options={[['30', 'Last 30 days'], ['90', 'Last 90 days'], ['0', 'All days']]} />
              </div>
              <div className="grid gap-3 @min-[760px]:grid-cols-3">
                {CHARTS.map(([key, label]) => (
                  <div key={key} className="min-w-0 rounded-[12px] border px-4 py-3">
                    <h2 className="text-[12.5px] font-medium">{label}</h2>
                    <p className="mb-2 text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">
                      {key === 'in_index' ? (data.latest ? count(data.latest.in_index!) : '–') : data.totals[key] === null ? '–' : count(data.totals[key])}
                    </p>
                    <LineChart points={points(data.days, key)} of="clicks" label={label} height={90} />
                  </div>
                ))}
              </div>
              <dl className="grid grid-cols-2 gap-x-6 gap-y-2 @min-[640px]:grid-cols-3">
                {CODES.map(([key, label]) => (
                  <div key={key} className="flex justify-between gap-2 border-b pb-1">
                    <dt className="text-muted-foreground">{label}</dt>
                    <dd className="tabular-nums">
                      {data.totals[key] === null ? '–' : count(data.totals[key])}
                      {data.totals[key] !== null && data.given[key]! < data.days.length && <span className="text-muted-foreground" title={`Bing gave this for ${data.given[key]} of ${data.days.length} days`}> in {data.given[key]} days</span>}
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
          <section aria-labelledby="bing-issues">
            <h2 id="bing-issues" className="font-semibold">Addresses with problems{issues.data && issues.data.total > 0 && ` (${count(issues.data.total)})`}</h2>
            {!issues.data ? <Loading error={issues.error} reload={issues.reload} /> : issues.data.rows.length === 0 ? <p className="text-muted-foreground">{issues.data.note || 'Bing lists none.'}</p> : (
              <ul className="divide-y">
                {issues.data.rows.map((row) => (
                  <li key={row.address} className="flex flex-wrap items-center gap-2 py-2.5">
                    <span className="min-w-0 flex-1 max-sm:basis-full">
                      <a href={row.address} target="_blank" rel="noreferrer" title={row.address} className="block truncate font-medium hover:underline">{shortAddress(row.address, site.home)}</a>
                      <span className={small}>
                        {[...row.issues, row.http_code ? `status ${row.http_code}` : '', row.in_links === null ? '' : plural(row.in_links, 'link'), `first seen ${day(row.first_seen)}`].filter(Boolean).join(', ')}
                      </span>
                    </span>
                    {row.page_id && <Link className={action} to={pageLink(site, row.page_address ?? row.address, row.page_id)}>Open page</Link>}
                  </li>
                ))}
              </ul>
            )}
          </section>
          {data.sitemaps.length > 0 && (
            <section aria-labelledby="bing-sitemaps">
              <h2 id="bing-sitemaps" className="font-semibold">Sitemaps at Bing</h2>
              <ul className="divide-y">
                {data.sitemaps.map((s) => (
                  <li key={`${s.parent} ${s.url}`} className="py-2.5">
                    <a href={s.url} target="_blank" rel="noreferrer" className="block truncate font-medium hover:underline" title={s.url}>{shortAddress(s.url, site.home)}</a>
                    <span className={small}>{[s.status, s.url_count === null ? '' : plural(s.url_count, 'address', 'addresses'), s.last_crawled ? `read ${day(s.last_crawled)}` : ''].filter(Boolean).join(', ')}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
      {issues.data && <Foot total={issues.data.total} page={issues.data.page} size={issues.data.page_size} set={(p) => change({ page: p > 1 ? String(p) : '' })} />}
    </>
  )
}

export function BingLinksView({ site }: { site: Site }) {
  const [params, change] = useAddress()
  const page = params.get('page') || '1'
  const [open, setOpen] = useState('')
  const links = useLoad(() => api.get<BingLinks>(`/sites/${site.id}/bing/links?page=${page}`), [page])
  const data = links.data
  if (!data) return <Loading error={links.error} reload={links.reload} />
  return (
    <>
      <div className="min-h-0 flex-1 overflow-auto px-6 pb-6 max-sm:px-4">
        {data.rows.length === 0 ? <Blank title={data.note || 'Bing lists no links to this site'} /> : (
          <ul className="divide-y" aria-label="Pages other sites link to">
            {data.rows.map((row) => (
              <li key={row.address} className="py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <button className="flex min-w-0 flex-1 items-center gap-2 text-left max-sm:basis-full" aria-expanded={open === row.address} onClick={() => setOpen(open === row.address ? '' : row.address)}>
                    <ChevronDown aria-hidden className={`size-4 flex-none text-muted-foreground ${open === row.address ? '' : '-rotate-90'}`} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium" title={row.address}>{shortAddress(row.address, site.home)}</span>
                      <span className={small}>{plural(row.count, 'link')}</span>
                    </span>
                  </button>
                  {row.page_id && <Link className={action} to={pageLink(site, row.page_address ?? row.address, row.page_id)}>Open page</Link>}
                </div>
                {open === row.address && <Sources site={site} address={row.address} />}
              </li>
            ))}
          </ul>
        )}
      </div>
      <Foot total={data.total} page={data.page} size={data.page_size} set={(p) => change({ page: p > 1 ? String(p) : '' })} />
    </>
  )
}

function Sources({ site, address }: { site: Site; address: string }) {
  const { data, error, reload } = useLoad(() => api.get<BingSources>(`/sites/${site.id}/bing/links/one?${new URLSearchParams({ address })}`), [address])
  if (!data) return <Loading error={error} reload={reload} />
  if (!data.rows.length) return <p className="pl-6 pt-2 text-muted-foreground">Bing hasn’t given the links to this page.</p>
  return (
    <ul className="space-y-2 pl-6 pt-2">
      {data.rows.map((row) => (
        <li key={`${row.source} ${row.anchor}`}>
          <a href={row.source} target="_blank" rel="noreferrer nofollow" className="block truncate hover:underline" title={row.source}>{row.source}</a>
          <span className={small}>{row.anchor ? `“${row.anchor}”, ` : ''}first seen {day(row.first_seen)}, last {day(row.last_seen)}</span>
        </li>
      ))}
      {data.total > data.rows.length && <li className={small}>The {count(data.rows.length)} seen most recently of {count(data.total)}.</li>}
    </ul>
  )
}
