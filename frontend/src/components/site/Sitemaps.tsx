// The sitemaps Search Console knows of, how Google got on with each, and how the pages in it stand.
import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ExternalLink } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api, ApiError } from '@/lib/api'
import { shortDate } from '@/lib/format'
import { PROBLEMS } from '@/lib/indexing'
import { count, plural, shortAddress } from '@/lib/sites'
import type { IndexProblem, IndexSitemap, IndexSitemaps, IndexStatus, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Blank, primary } from './bits'
import { Explain } from './Explain'

const COLUMNS: [string, string, string][] = [
  ['Pages listed', 'How many addresses the file held when we last read it. Google’s own count is under it when it differs.', 'holds'],
  ['Indexed', 'Pages in it that Google has, by its last answer for each. Google no longer gives this for a sitemap, so we match the file to the site’s pages.', 'indexed'],
  ['Not indexed', 'Pages in it that Google doesn’t have, by its last answer for each.', 'not_indexed'],
  ['Not checked', 'Pages in it that Google hasn’t been asked about yet, or gave no answer for.', 'unknown'],
]
const NAMES: Record<string, string> = { rssFeed: 'RSS feed', atomFeed: 'Atom feed', urlList: 'List of addresses', patternSitemap: 'Old type', notSitemap: 'Not a sitemap' }

/** Indexes with what is in them right after, then the rest. */
function inOrder(rows: IndexSitemap[]): IndexSitemap[] {
  return rows.filter((r) => !r.within).flatMap((r) => [r, ...rows.filter((c) => c.within === r.id)])
}

/** Unlike the pages, these aren't asked for again until the next day. */
const LATER: Partial<Record<IndexProblem, string>> = {
  quota: 'Google says its limit is used up for now. Read them again tomorrow.',
  unreachable: 'Google isn’t answering. Read them again in a while.',
}

export function Sitemaps({ site, narrow, show }: { site: Site; narrow: boolean; show: (sitemap: IndexSitemap, status: IndexStatus | '') => void }) {
  const [reading, setReading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const at = `/sites/${site.id}/google-index/sitemaps`
  const { data, error, reload, set } = useLoad(() => api.get<IndexSitemaps>(at), [site.id], reading ? 4000 : null)
  const now = !!data?.reading
  useEffect(() => setReading(now), [now])
  const again = async () => {
    setBusy(true)
    setProblem('')
    try {
      set(await api.post<IndexSitemaps>(at, {}))
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  if (!data) return error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank> : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
  const rows = inOrder(data.sitemaps)
  const read = <button className={rows.length ? 'btn max-sm:h-10' : primary} disabled={busy || now} onClick={() => void again()}>{now ? 'Reading…' : rows.length ? 'Read again' : 'Read sitemaps'}</button>
  const notices = (
    <>
      {error && <Notice tone="over">{error.message}</Notice>}
      {problem && <Notice tone="over">{problem}</Notice>}
      {data.problem && <Notice tone={data.problem === 'quota' || data.problem === 'unreachable' ? 'low' : 'over'}>{LATER[data.problem] ?? PROBLEMS[data.problem]}{rows.length > 0 && ' These are from before.'}</Notice>}
    </>
  )
  if (rows.length === 0) {
    if (!data.connected) return <Blank title="See how Google reads your sitemaps"><Link to="/settings/sites" className={primary}>Connect Search Console</Link></Blank>
    return (
      <>
        <div className="space-y-4 px-6 max-sm:px-4">{notices}</div>
        <Blank title={data.checked ? 'Search Console has no sitemaps for this site' : 'See how Google reads your sitemaps'}>
          {data.checked && <p className="max-w-[420px] text-muted-foreground">Add one in Search Console, under Sitemaps. Then read them here.</p>}
          {read}
        </Blank>
      </>
    )
  }
  const figure = (row: IndexSitemap, key: string) => {
    const value = row[key as 'holds' | 'indexed' | 'not_indexed' | 'unknown']
    if (value === null) return <span className="text-muted-foreground">–</span>
    if (key === 'holds' || value === 0) return count(value)
    const status: IndexStatus = key === 'not_indexed' ? 'not-indexed' : (key as 'indexed' | 'unknown')
    return <button className="font-medium underline decoration-border underline-offset-4 hover:decoration-current" aria-label={`Show ${plural(value, 'page')} ${key === 'unknown' ? 'not checked' : key.replace('_', ' ')} in ${shortAddress(row.address, site.home)}`} onClick={() => show(row, status)}>{count(value)}</button>
  }
  return (
    <>
      <div className="sticky left-0 space-y-4 px-6 pb-4 max-sm:px-4">
        {notices}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          {read}
          <span className="text-muted-foreground" role="status">{now ? 'Asking Google, then reading each file' : data.checked ? `From Google on ${shortDate(data.checked)}` : ''}</span>
        </div>
      </div>
      {narrow ? (
        <ul className="divide-y">
          {rows.map((row) => (
            <li key={row.id} className={`py-3 pr-6 max-sm:pr-4 ${row.within ? 'pl-10' : 'pl-6 max-sm:pl-4'}`}>
              <Name row={row} site={site} />
              <span className="mt-1 block"><Health row={row} none="No errors" /></span>
              <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 tabular-nums">
                {COLUMNS.map(([label, , key]) => <div key={key} className="flex justify-between gap-2"><dt className="text-muted-foreground">{label}</dt><dd>{figure(row, key)}</dd></div>)}
              </dl>
              <Differs row={row} />
            </li>
          ))}
        </ul>
      ) : (
        <div className="px-3 pb-4">
          <table className="w-full min-w-[940px] table-fixed text-left">
            <colgroup><col /><col style={{ width: 130 }} />{COLUMNS.map(([, , key]) => <col key={key} style={{ width: 130 }} />)}<col style={{ width: 130 }} /></colgroup>
            <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Sitemap</th>
                <th scope="col" className="px-3 py-2 font-medium">Errors</th>
                {COLUMNS.map(([label, meaning, key]) => <th key={key} scope="col" className="px-3 py-2 text-right font-medium"><span className="inline-flex items-center gap-0.5 whitespace-nowrap">{label}<Explain of={label}>{meaning}</Explain></span></th>)}
                <th scope="col" className="px-3 py-2 text-right font-medium">Google read it</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t align-top">
                  <td className={`py-3 pr-3 ${row.within ? 'pl-8' : 'pl-3'}`}><Name row={row} site={site} /></td>
                  <td className="px-3 py-3"><Health row={row} /></td>
                  {COLUMNS.map(([, , key]) => <td key={key} className="px-3 py-3 text-right tabular-nums">{figure(row, key)}{key === 'holds' && <Differs row={row} />}</td>)}
                  <td className="px-3 py-3 text-right tabular-nums">{row.downloaded ? shortDate(row.downloaded) : <span className="text-muted-foreground">{row.pending ? 'Waiting' : 'Never'}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

function Name({ row, site }: { row: IndexSitemap; site: Site }) {
  const away = row.away ?? 0
  const about = [row.index ? 'Index of other sitemaps' : NAMES[row.kind], row.submitted && `submitted ${shortDate(row.submitted)}`].filter(Boolean).join(', ')
  return (
    <>
      <a href={row.address} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-1 font-medium hover:underline"><span className="wrap-anywhere">{shortAddress(row.address, site.home)}</span><ExternalLink aria-hidden className="size-3 flex-none text-muted-foreground" /></a>
      {about && <span className="block text-[12.5px] text-muted-foreground">{about[0]!.toUpperCase() + about.slice(1)}</span>}
      {row.error && <span className="block text-[12.5px]">We couldn’t read it. {row.error}{row.read && ` Its pages are from ${shortDate(row.read)}.`}</span>}
      {away > 0 && <Link to={`/sites/${site.id}/pages`} className="block w-fit text-[12.5px] text-muted-foreground underline underline-offset-2 hover:text-foreground">{count(away)} not in Pages</Link>}
    </>
  )
}

function Differs({ row }: { row: IndexSitemap }) {
  if (row.google_pages === null || row.google_pages === row.holds || row.index) return null
  return <span className="block text-[12.5px] text-muted-foreground">Google found {count(row.google_pages)}</span>
}

function Health({ row, none = 'None' }: { row: IndexSitemap; none?: string }) {
  const bad = [row.errors > 0 && plural(row.errors, 'error'), row.warnings > 0 && plural(row.warnings, 'warning')].filter(Boolean).join(', ')
  if (!bad) return <span className="text-muted-foreground">{row.pending ? 'Not read yet' : none}</span>
  return <a href={row.link} target="_blank" rel="noreferrer" title="See what they are in Search Console" className={`inline-flex items-center gap-1 underline-offset-2 hover:underline ${row.errors > 0 ? 'text-over' : ''}`}>{bad}<ExternalLink aria-hidden className="size-3 flex-none" /></a>
}
