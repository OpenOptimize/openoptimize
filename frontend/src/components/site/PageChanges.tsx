// How a site's pages changed, from one read to the next (decision 0172).
import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import { ChevronDown } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { textRuns } from '@/lib/changes'
import { googleDay } from '@/lib/marks'
import { blocksOf, lineOf, PARTS } from '@/lib/page-changes'
import { useCan } from '@/lib/session'
import { count, daysName, plural, shortAddress } from '@/lib/sites'
import type { PageChange, PageChangeDetail, PageChangeList, PageChangePart, Rereading, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Blank, Foot, Pick } from './bits'

const dateOf = (at: string) => new Date(at).toLocaleDateString('en-CA')
const day = (at: string) => daysName(dateOf(at), dateOf(at))

/** When it happened, as far as is known: some time between two reads. */
const whenOf = (row: PageChange) => daysName(googleDay(row.since ?? row.found), googleDay(row.found))

/** What changed, in a line. */
function said(row: PageChange): string {
  return row.changed.map((part) => {
    if (part === 'status' && row.status !== null) return `Status now ${row.status}`
    if (part === 'blocked') return row.blocked ? 'robots.txt no longer allows it' : 'robots.txt allows it again'
    if (part === 'redirect') return row.redirect ? 'Now redirects' : 'No longer redirects'
    if (part === 'text' && row.words !== null && row.words_before !== null && row.words !== row.words_before) return `Text, ${count(row.words_before)} to ${plural(row.words, 'word')}`
    return PARTS[part]
  }).join(' · ')
}

export function PageChanges({ site, params, change }: { site: Site; params: URLSearchParams; change: (to: Record<string, string>) => void }) {
  const [what, only, open] = [params.get('what') ?? '', params.get('of') ?? '', params.get('open') ?? '']
  const asked = new URLSearchParams({ ...(what && { what }), ...(only && { page_id: only }), page: params.get('page') || '1' })
  const { data, error, fresh, reload } = useLoad(() => api.get<PageChangeList>(`/sites/${site.id}/page-changes?${asked}`), [site.id, asked.toString()])
  return (
    <>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6 max-sm:px-4">
        <Weekly site={site} />
        {error && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
        {!data ? !error && <p className="text-muted-foreground">Loading…</p> : (
          <>
            {(data.total > 0 || what || only) && (
              <div className="mb-1 flex flex-wrap items-center gap-3">
                <Pick label="What changed" value={what} set={(value) => change({ what: value, page: '', open: '' })} options={[['', 'Any change'], ...(Object.entries(PARTS) as [string, string][])]} />
                {only && <button className="btn" onClick={() => change({ of: '', page: '', open: '' })}>Show every page</button>}
              </div>
            )}
            {data.rows.length === 0
              ? <Blank title={what || only ? 'No changes like this' : data.recorded === 0 ? 'No pages recorded yet' : 'No page has changed yet'}>
                  {!what && !only && <p className="max-w-[44ch] text-muted-foreground">{data.recorded === 0 ? 'Read the site’s pages from Pages. The next read is compared with it.' : `${plural(data.recorded, 'page is', 'pages are')} recorded. Each read is compared with the one before.`}</p>}
                </Blank>
              : <ul className={`divide-y ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>{data.rows.map((row) => <Row key={row.id} site={site} row={row} open={open === row.id} flip={() => change({ open: open === row.id ? '' : row.id })} />)}</ul>}
          </>
        )}
      </div>
      {data && <Foot total={data.total} page={data.page} size={data.page_size} set={(n) => change({ page: n > 1 ? String(n) : '', open: '' })} />}
    </>
  )
}

function Row({ site, row, open, flip }: { site: Site; row: PageChange; open: boolean; flip: () => void }) {
  const name = row.page.title || shortAddress(row.page.address, site.home)
  return (
    <li>
      <button type="button" aria-expanded={open} onClick={flip} className="flex w-full gap-x-4 gap-y-1 rounded-md py-3 text-left hover:bg-accent max-sm:flex-wrap">
        <span title="It changed between these two reads. Days are Google’s, as in Search Console." className="w-44 flex-none tabular-nums text-muted-foreground max-sm:basis-full">{whenOf(row)}</span>
        <span className="min-w-0 flex-1"><span title={row.page.address} className="block font-medium wrap-anywhere">{name}</span><span className="block text-muted-foreground">{said(row)}</span></span>
        <ChevronDown aria-hidden className={`mt-0.5 size-4 flex-none text-muted-foreground ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && <Difference site={site} row={row} />}
    </li>
  )
}

function Difference({ site, row }: { site: Site; row: PageChange }) {
  const { data, error, reload } = useLoad(() => api.get<PageChangeDetail>(`/sites/${site.id}/page-changes/${row.id}`), [row.id])
  if (!data) return <p className="pb-4 text-muted-foreground">{error ? <>{error.message} <button className="font-medium text-foreground underline underline-offset-2" onClick={() => void reload()}>Try again</button></> : 'Loading…'}</p>
  return (
    <div className="pb-6 pt-1">
      <dl className="grid gap-4">
        {row.changed.map((part) => (
          <div key={part} className="grid gap-1">
            <dt className="text-[12.5px] text-muted-foreground">{PARTS[part]}</dt>
            <dd className="min-w-0 max-w-[80ch] wrap-anywhere"><Part data={data} part={part} /></dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 flex flex-wrap gap-x-4 gap-y-1 font-medium">
        <Link className="hover:underline" to={`/sites/${site.id}/pages?${new URLSearchParams({ q: new URL(row.page.address).pathname, open: row.page.id ?? '' })}`}>See the page’s figures</Link>
        <a className="hover:underline" href={row.page.address} target="_blank" rel="noreferrer">Open the page</a>
      </p>
    </div>
  )
}

const Runs = ({ was, is }: { was: string; is: string }) => (
  <>{textRuns(was, is).map(({ kind, text }, i) => (kind === 'same' ? <span key={i}>{text}</span> : kind === 'added' ? <ins key={i} className="change-added">{text}</ins> : <del key={i} className="change-removed">{text}</del>))}</>
)

function Part({ data, part }: { data: PageChangeDetail; part: PageChangePart }) {
  if (part !== 'headings' && part !== 'text' && part !== 'links') {
    const [was, is] = [lineOf(data.was, part), lineOf(data.now, part)]
    return part === 'title' || part === 'description' ? <Runs was={was} is={is} /> : <><del className="change-removed">{was}</del> <ins className="change-added">{is}</ins></>
  }
  return <Blocks data={data} part={part} />
}

function Blocks({ data, part }: { data: PageChangeDetail; part: PageChangePart }) {
  const blocks = useMemo(() => blocksOf(data.was, data.now, part), [data, part])
  return (
    <div className="space-y-2">
      {blocks.map((block, i) => ('same' in block
        ? <p key={i} className="text-[12.5px] text-muted-foreground">{count(block.same)} unchanged</p>
        : <p key={i}>{block.was === null ? <ins className="change-added">{block.is}</ins> : block.is === null ? <del className="change-removed">{block.was}</del> : <Runs was={block.was} is={block.is} />}</p>))}
    </div>
  )
}

/** Reading the pages again each week, with what it asks of the site said before it is turned on. */
function Weekly({ site }: { site: Site }) {
  const can = useCan()
  const { data, reload } = useLoad(() => api.get<Rereading>(`/sites/${site.id}/rereading`), [site.id])
  const [wrong, setWrong] = useState('')
  const [saving, setSaving] = useState(false)
  if (!data?.ready) return null
  const flip = async () => {
    setSaving(true)
    setWrong('')
    try {
      await api.put(`/sites/${site.id}/rereading`, { on: !data.on })
      await reload()
    } catch (e) {
      setWrong(e instanceof Error ? e.message : 'That didn’t save. Try again.')
    }
    setSaving(false)
  }
  const pages = plural(data.pages, 'page')
  return (
    <div className="mb-4 rounded-xl border px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p title={`At the site’s own reading speed, and by its robots.txt. It never pays for a page.${data.paid ? ` ${plural(data.paid, 'page')} only a paid read can get ${data.paid === 1 ? 'is' : 'are'} left out.` : ''}`}>
          {data.reading ? 'Reading the pages now.' : data.on ? `Reads ${pages} again every week, free.${data.next ? ` Next ${day(data.next)}.` : ''}` : `Not reading the pages again. Turned on, it reads ${pages} every week, free.`}
          {data.last && !data.reading && <span className="text-muted-foreground"> Last read {day(data.last)}.</span>}
          {data.paid > 0 && <span className="text-muted-foreground"> {plural(data.paid, 'page needs', 'pages need')} a paid read and {data.paid === 1 ? 'is' : 'are'} left out.</span>}
        </p>
        {can('manage') && <button type="button" className="btn max-sm:h-10" disabled={saving} onClick={() => void flip()}>{data.on ? 'Turn off' : 'Turn on'}</button>}
      </div>
      {wrong && <p role="alert" className="mt-2 text-over">{wrong}</p>}
    </div>
  )
}

/** The page's own last few changes, for its panel. */
export function OwnChanges({ site, pageId }: { site: Site; pageId: string }) {
  const { data } = useLoad(() => api.get<PageChangeList>(`/sites/${site.id}/page-changes?${new URLSearchParams({ page_id: pageId })}`), [site.id, pageId])
  if (!data || data.total === 0) return null
  const at = `/sites/${site.id}/changes?${new URLSearchParams({ kind: 'page', of: pageId })}`
  return (
    <section aria-label="What changed">
      <h3 className="mb-1 font-medium">What changed</h3>
      <ul>
        {data.rows.slice(0, 3).map((row) => (
          <li key={row.id}><Link to={`${at}&open=${row.id}`} className="-mx-2 flex gap-3 rounded-md px-2 py-1.5 hover:bg-accent"><span className="flex-none tabular-nums text-muted-foreground">{daysName(googleDay(row.found), googleDay(row.found))}</span><span className="min-w-0 flex-1">{said(row)}</span></Link></li>
        ))}
      </ul>
      {data.total > 3 && <p className="pt-1"><Link to={at} className="font-medium hover:underline">See all {count(data.total)}</Link></p>}
    </section>
  )
}
