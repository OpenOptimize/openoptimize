// What each of Google's search updates did to the site's clicks, pages and searches (decision 0171).
import { useState } from 'react'
import { Link } from 'react-router'
import { ChevronDown, ExternalLink } from 'lucide-react'
import { api } from '@/lib/api'
import { count, daysName, plural, shortAddress } from '@/lib/sites'
import type { PerformanceList, PerformanceRow, PerformanceTable, SearchUpdate, SearchUpdates, Site } from '@/lib/types'
import { between, percent, verdict } from '@/lib/updates'
import { useLoad } from '@/lib/useLoad'
import { spelled } from '@/lib/days'
import { Blank, Figure } from './bits'

const ROWS = 5

export function Updates({ site, open, set }: { site: Site; open: string; set: (id: string) => void }) {
  const { data, error, reload } = useLoad(() => api.get<SearchUpdates>(`/sites/${site.id}/search-updates`), [site.id])
  if (!data) {
    return error
      ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
      : <p className="text-muted-foreground">Loading…</p>
  }
  const read = data.read && new Date(data.read).toLocaleDateString('en-CA')
  return (
    <>
      {!data.on && <p className="mb-2 text-muted-foreground">Reading Google’s list is turned off on this server, so newer updates, and when the last one finished, may be missing.</p>}
      {data.on && data.failed && <p className="mb-2 text-muted-foreground">Google’s list couldn’t be read just now, so the newest may be missing.{read && ` Last read ${daysName(read, read)}.`}</p>}
      {data.updates.length === 0 ? <Blank title="No updates since your data begins" /> : (
        <ul className="divide-y">
          {data.updates.map((update) => <Row key={update.id} site={site} update={update} open={open === update.id} flip={() => set(open === update.id ? '' : update.id)} />)}
        </ul>
      )}
    </>
  )
}

function Row({ site, update, open, flip }: { site: Site; update: SearchUpdate; open: boolean; flip: () => void }) {
  const said = verdict(update)
  const compared = update.before && update.after
  const when = !update.start ? (update.announced ? `Announced ${daysName(update.announced, update.announced)}` : 'Announced') : update.end ? daysName(update.start, update.end) : `Since ${daysName(update.start, update.start)}`
  const line = (
    <>
      <span className="w-44 flex-none tabular-nums text-muted-foreground max-sm:basis-full">{when}</span>
      <span className="min-w-0 flex-1 font-medium wrap-anywhere">{update.name}</span>
      <span className="flex-none text-right max-sm:basis-full max-sm:text-left">
        <span className={`block font-medium ${said.tone === 'good' ? 'text-good' : said.tone === 'over' ? 'text-over' : ''}`}>{said.text}</span>
        {said.why && <span className="block text-[12.5px] text-muted-foreground">{said.why}</span>}
        {compared && update.also.length > 0 && <span className="block text-[12.5px] text-muted-foreground">{plural(update.also.length, 'other update')} in the same weeks</span>}
      </span>
    </>
  )
  const look = 'flex w-full gap-x-4 gap-y-1 py-3 text-left max-sm:flex-wrap'
  return (
    <li>
      {compared
        ? <button type="button" aria-expanded={open} className={`${look} relative -mx-2 w-[calc(100%+1rem)]! rounded-md px-2 hover:bg-accent`} onClick={flip}>{line}<ChevronDown aria-hidden className={`mt-0.5 size-4 flex-none text-muted-foreground max-sm:absolute max-sm:right-2 max-sm:top-3 ${open ? 'rotate-180' : ''}`} /></button>
        : <div className={`${look} sm:pr-8`}>{line}</div>}
      {open && compared && <Report site={site} update={update} />}
    </li>
  )
}

function Report({ site, update }: { site: Site; update: SearchUpdate }) {
  const [before, after] = [update.before!, update.after!]
  const named = update.source === 'web'
  return (
    <div className="space-y-5 pb-6 pt-1">
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 [&>dt]:text-muted-foreground">
        <dt>{update.source === 'discover' ? 'Discover clicks' : 'Clicks'}</dt>
        <dd className="tabular-nums">
          {update.clicks_before === null || update.clicks_after === null ? 'Some of these days have no data'
            : <>{plural(update.clicks_before, 'click')} before, {count(update.clicks_after)} after{update.change !== null && ` (${percent(update.change)})`}</>}
        </dd>
        <dt>Dates compared</dt>
        <dd className="tabular-nums">{daysName(before.start, before.end)} with {daysName(after.start, after.end)}</dd>
        {update.ordinary && <>
          <dt>Normal range</dt>
          <dd>{between(update.ordinary)} <span className="text-muted-foreground">based on the same comparison at {count(update.ordinary.count)} other times, widened by half</span></dd>
        </>}
        {update.also.length > 0 && <><dt>Overlaps with</dt><dd>{update.also.join(', ')}. Their effects can’t be told apart.</dd></>}
      </dl>
      {/* With days unknown, every page would look as if it had lost clicks. */}
      {update.state !== 'missing' && (
        <div className="grid gap-5 xl:grid-cols-2">
          <Moved site={site} update={update} by="pages" />
          {named && <Moved site={site} update={update} by="queries" />}
        </div>
      )}
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-muted-foreground">
        <span>It happened at the same time, which doesn’t prove Google’s update caused it.</span>
        <a href={update.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-foreground hover:underline">Google’s notice<ExternalLink aria-hidden className="size-3" /></a>
      </p>
    </div>
  )
}

const WORDS = { pages: { title: 'Pages', one: 'page' }, queries: { title: 'Searches', one: 'search' } }

/** The pages or searches that gained or lost the most, from the same table as the Search Console screen. */
function Moved({ site, update, by }: { site: Site; update: SearchUpdate; by: Extract<PerformanceList, 'pages' | 'queries'> }) {
  const [show, setShow] = useState<'declining' | 'growing'>(update.change !== null && update.change > 0 ? 'growing' : 'declining')
  const asked = new URLSearchParams({ ...(update.source !== 'web' && { type: update.source }), range: spelled(update.after!), compare: spelled(update.before!), by, show })
  const { data, error, fresh, reload } = useLoad(() => api.get<PerformanceTable>(`/sites/${site.id}/performance/table?${asked}`), [site.id, asked.toString()])
  const { title, one } = WORDS[by]
  const at = `/sites/${site.id}/search-console?${asked}`
  const name = (row: PerformanceRow) => (by === 'pages' ? row.page?.title || shortAddress(row.name, site.home) : row.name)
  return (
    <section aria-label={title} className="min-w-0 rounded-xl border">
      <div className="flex items-center justify-between gap-3 px-4 pb-2 pt-3">
        <h3 className="font-semibold">{title}</h3>
        <span role="group" aria-label={`Which ${title.toLowerCase()}`} className="seg">
          <button type="button" aria-pressed={show === 'declining'} className="max-sm:h-9!" onClick={() => setShow('declining')}>Fewer clicks</button>
          <button type="button" aria-pressed={show === 'growing'} className="max-sm:h-9!" onClick={() => setShow('growing')}>More clicks</button>
        </span>
      </div>
      {!data ? (
        <p className="px-4 pb-4 text-muted-foreground">{error ? <>{error.message} <button type="button" className="font-medium text-foreground underline underline-offset-2" onClick={() => void reload()}>Try again</button></> : 'Loading…'}</p>
      ) : data.absent ? <p className="px-4 pb-4 text-muted-foreground">Google gave no list for these days.</p>
        : data.rows.length === 0 ? <p className="px-4 pb-4 text-muted-foreground">None</p> : (
          <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
            <ul className="px-2">
              {data.rows.slice(0, ROWS).map((row) => (
                <li key={row.name}>
                  <Link to={`${at}&${new URLSearchParams({ open: row.name })}`} title={row.name} className="flex gap-3 rounded-md px-2 py-1.5 hover:bg-accent">
                    <span className="min-w-0 flex-1 truncate">{name(row)}</span>
                    <span className="flex flex-none items-baseline gap-2 tabular-nums [&>span]:inline"><Figure now={row.now} before={row.before} of="clicks" /></span>
                  </Link>
                </li>
              ))}
            </ul>
            <p className="px-4 pb-3 pt-1.5"><Link to={at} className="font-medium hover:underline">See {data.total === 1 ? `the ${one}` : `all ${count(data.total)}`}</Link></p>
          </div>
        )}
      {by === 'queries' && <p className="border-t px-4 py-2 text-[12.5px] text-muted-foreground">Google doesn’t name rare searches, so these don’t add up to all clicks.</p>}
    </section>
  )
}
