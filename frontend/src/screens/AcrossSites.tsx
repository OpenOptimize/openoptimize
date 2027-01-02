// Searches and pages across several sites: what rose and fell most in all of them together, and the
// searches two of them compete for (docs/decisions/0225).
import { useState } from 'react'
import { Link } from 'react-router'
import { ChevronRight, Search } from 'lucide-react'
import { Head, Notice } from '@/components/Head'
import { SiteMark } from '@/components/SiteIcon'
import { Blank, Foot } from '@/components/site/bits'
import { Dates } from '@/components/site/Dates'
import { Counted, PickGroup } from '@/components/site/SiteGroups'
import { howMany, nothing, toSite, WHATS, type Way, type What } from '@/lib/across'
import { api } from '@/lib/api'
import { countryName } from '@/lib/keywords'
import { useAddress, useTitle } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, plural, shown, useSites } from '@/lib/sites'
import type { AcrossSites, OfSite, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

export function AcrossSitesScreen() {
  const can = useCan()
  const { sites } = useSites()
  useTitle('Across sites')
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins see data across sites" /></div>
  return sites ? <Report sites={sites} /> : <div className="card h-full"><Head title="Across sites" /></div>
}

function Report({ sites }: { sites: Site[] }) {
  const [params, change] = useAddress()
  const what = WHATS.find(([w]) => w === params.get('what'))?.[0] ?? 'searches'
  const way: Way = params.get('way') === 'rose' ? 'rose' : 'fell'
  const q = params.get('q') ?? ''
  const [text, setText] = useState(q)
  // Back and Forward change what is asked for too.
  const [was, setWas] = useState(q)
  if (q !== was) {
    setWas(q)
    setText(q)
  }
  const asked = new URLSearchParams({ what, way })
  for (const key of ['range', 'compare', 'group', 'q', 'page']) if (params.get(key)) asked.set(key, params.get(key)!)
  const [every, setEvery] = useState<number | null>(null)
  const { data, error, fresh, reload } = useLoad(async () => ({ ...(await api.get<AcrossSites>(`/all-sites/across?${asked}`)), what, way, q }), [asked.toString(), sites.length], every)
  const next = data?.counting ? 10_000 : null
  if (next !== every) setEvery(next)
  const group = data?.groups.find((g) => g.id === params.get('group')) ?? null
  // An answer to another question says nothing of this one, dimmed or not.
  const same = data?.what === what && (what === 'competing' || data.way === way)
  const rows = data ? (what === 'competing' ? data.shared.length : data.moved.length) : 0
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="Across sites">
        {data?.dates && <Dates search={{ ...data.dates, empty: [] }} asked={params} change={change} />}
      </Head>
      <div className="flex flex-none flex-wrap items-center gap-2 px-6 pb-3 max-sm:px-4">
        <span role="group" aria-label="Show" className="seg">
          {WHATS.map(([w, label]) => <button key={w} type="button" aria-pressed={what === w} className="max-sm:h-9!" onClick={() => change({ what: w === 'searches' ? '' : w })}>{label}</button>)}
        </span>
        {what !== 'competing' && (
          <span role="group" aria-label="Which way" className="seg">
            {(['fell', 'rose'] as const).map((w) => <button key={w} type="button" aria-pressed={way === w} className="max-sm:h-9!" onClick={() => change({ way: w === 'fell' ? '' : w })}>{w === 'fell' ? 'Declining' : 'Growing'}</button>)}
          </span>
        )}
        {data && <PickGroup groups={data.groups} value={group} set={(id) => change({ group: id })} />}
        <form className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10" onSubmit={(e) => { e.preventDefault(); change({ q: text.trim() }) }}>
          <Search aria-hidden className="size-3.5 flex-none" />
          <input value={text} onChange={(e) => setText(e.target.value)} onBlur={() => { if (text.trim() !== q) change({ q: text.trim() }) }} enterKeyHint="search" placeholder={what === 'pages' ? 'Search pages' : 'Search searches'} aria-label={what === 'pages' ? 'Search pages' : 'Search searches'} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
        </form>
      </div>
      <div className={`min-h-0 flex-1 space-y-3 overflow-y-auto px-6 pb-6 max-sm:px-4 ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
        {error && <Notice tone="over">{error.message} <button type="button" className="font-medium underline underline-offset-2" onClick={() => (error.status === 404 ? change({ group: '' }) : void reload())}>{error.status === 404 ? 'See all sites' : 'Try again'}</button></Notice>}
        {!same && !error && <p className="text-muted-foreground">Calculating…</p>}
        {data && same && (
          <>
            {data.counted.length + data.left.length > 0 && (
              <Counted counted={data.counted} left={data.left} sites={sites} title="Added up from pages, so a number can differ a little from a site’s own total.">
                {what !== 'pages' && '. Anonymized queries aren’t included'}{data.partial && '. Some days are missing or cut short'}
              </Counted>
            )}
            {what === 'competing' && data.counted.length > 0 && (
              <p className="text-[12.5px] text-muted-foreground">
                Searches where two or more of your sites each get at least 20% of impressions in one country. Minimum 100 impressions.
                {data.top > 0 && ` ${plural(data.top, 'more is', 'more are')} left out, as every site there averages position 3 or better.`}
              </p>
            )}
            {!rows ? <Blank title={nothing(data, what, way, data.q)} />
              : what === 'competing' ? <Competing data={data} sites={sites} /> : <Moved key={asked.toString()} data={data} sites={sites} what={what} way={way} />}
          </>
        )}
      </div>
      {data && same && <Foot total={data.total} page={data.page} size={data.size} set={(n) => change({ page: n > 1 ? String(n) : '' })} />}
    </div>
  )
}

const head = 'px-2 py-2 font-medium first:pl-0 last:pr-0'
const cell = 'px-2 py-2.5 first:pl-0 last:pr-0'

/** A site by name, which opens its own figures for the row. */
function Of({ of, sites, to }: { of: OfSite; sites: Site[]; to: string }) {
  const site = sites.find((s) => s.id === of.site_id)
  if (!site) return <span className="text-muted-foreground">A site</span>
  return <Link to={to} className="inline-flex max-w-full items-center gap-1.5 hover:underline max-sm:min-h-8"><SiteMark site={site} size={16} /><span className="truncate">{site.name}</span></Link>
}

const by = (now: number, before: number) => <span className={`whitespace-nowrap font-medium ${now < before ? 'text-over' : now > before ? 'text-good' : 'text-muted-foreground'}`}>{now === before ? '0' : `${now < before ? '−' : '+'}${count(Math.abs(now - before))}`}</span>

function Moved({ data, sites, what, way }: { data: AcrossSites; sites: Site[]; what: What; way: Way }) {
  const [open, setOpen] = useState<string | null>(null)
  return (
    <table className="w-full table-fixed text-left tabular-nums">
      <thead className="border-b text-[12.5px] text-muted-foreground">
        <tr>
          <th scope="col" className={head}>{what === 'pages' ? 'Page' : 'Search'}</th>
          <th scope="col" className={`${head} w-[92px] text-right max-sm:hidden`}><span className="sr-only">Clicks </span>Before</th>
          <th scope="col" className={`${head} w-[92px] text-right max-sm:w-[64px]`}>Clicks</th>
          <th scope="col" className={`${head} w-[92px] text-right max-sm:w-[72px]`}>Change</th>
        </tr>
      </thead>
      {data.moved.map((row) => {
        const one = row.sites.length === 1 ? row.sites[0]! : null
        const shownAll = open === row.name
        const name = what === 'pages' ? row.name.replace(/^https?:\/\//, '') : row.name
        return (
          <tbody key={row.name} className="border-b last:border-0">
            <tr className="align-top">
              <td className={cell}>
                {one ? <Link to={toSite(one.site_id, row.name, what, data.dates)} title={row.name} className="block wrap-anywhere font-medium hover:underline">{name}</Link>
                  : <button type="button" aria-expanded={shownAll} className="flex w-full items-start gap-1 text-left font-medium" onClick={() => setOpen(shownAll ? null : row.name)}><span className="min-w-0 wrap-anywhere">{name}</span><ChevronRight aria-hidden className={`mt-1 size-3.5 flex-none text-muted-foreground transition-transform ${shownAll ? 'rotate-90' : ''}`} /></button>}
                {!(one && what === 'pages') && <span className="block min-w-0 text-[12.5px] text-muted-foreground">{one ? <Of of={one} sites={sites} to={toSite(one.site_id, row.name, what, data.dates)} /> : howMany(row.sites, way)}</span>}
              </td>
              <td className={`${cell} text-right max-sm:hidden`}>{count(row.before)}</td>
              <td className={`${cell} text-right`}>{count(row.now)}</td>
              <td className={`${cell} text-right`}>{by(row.now, row.before)}</td>
            </tr>
            {shownAll && row.sites.map((of) => (
              <tr key={of.site_id} className="text-[12.5px]">
                <td className="py-1 pl-3 pr-2 last:pb-2"><Of of={of} sites={sites} to={toSite(of.site_id, row.name, what, data.dates)} /></td>
                <td className="px-2 py-1 text-right max-sm:hidden">{count(of.before?.clicks ?? 0)}</td>
                <td className="px-2 py-1 text-right">{count(of.now.clicks)}</td>
                <td className="py-1 pl-2 text-right">{by(of.now.clicks, of.before?.clicks ?? 0)}</td>
              </tr>
            ))}
          </tbody>
        )
      })}
    </table>
  )
}

function Competing({ data, sites }: { data: AcrossSites; sites: Site[] }) {
  return (
    <table className="w-full table-fixed text-left tabular-nums">
      <thead className="border-b text-[12.5px] text-muted-foreground">
        <tr>
          <th scope="col" className={head}>Search</th>
          <th scope="col" className={`${head} w-[84px] text-right max-sm:w-[64px]`}>Position</th>
          <th scope="col" className={`${head} w-[104px] text-right max-sm:hidden`}>Impressions</th>
          <th scope="col" className={`${head} w-[84px] text-right max-sm:w-[60px]`}>Clicks</th>
        </tr>
      </thead>
      {data.shared.map((row) => (
        <tbody key={`${row.name} ${row.country}`} className="border-b last:border-0">
          <tr className="align-top">
            <th scope="rowgroup" className={`${cell} pb-1 font-medium`}><span className="wrap-anywhere">{row.name}</span> <span className="whitespace-nowrap text-[12.5px] font-normal text-muted-foreground">{row.short ? countryName(row.short) : 'Unknown country'}</span></th>
            <td />
            <td className={`${cell} pb-1 text-right max-sm:hidden`}>{count(row.impressions)}</td>
            <td className={`${cell} pb-1 text-right`}>{count(row.clicks)}</td>
          </tr>
          {row.sites.map((of) => (
            <tr key={of.site_id} className="text-[12.5px] text-muted-foreground last:[&>td]:pb-2.5">
              <td className="py-1 pr-2 text-foreground"><Of of={of} sites={sites} to={toSite(of.site_id, row.name, 'competing', data.dates, row.country)} /></td>
              <td className="px-2 py-1 text-right">{shown(of.now.position, 'position')}</td>
              <td className="px-2 py-1 text-right max-sm:hidden">{count(of.now.impressions)}</td>
              <td className="py-1 pl-2 text-right">{count(of.now.clicks)}</td>
            </tr>
          ))}
        </tbody>
      ))}
    </table>
  )
}
