import { useState } from 'react'
import { Link, Navigate } from 'react-router'
import { Plus } from 'lucide-react'
import { Head } from '@/components/Head'
import { SiteMark } from '@/components/SiteIcon'
import { Blank, Figure, primary } from '@/components/site/bits'
import { api } from '@/lib/api'
import { useCan } from '@/lib/session'
import { count, dayName, loadSites, plural, useSites } from '@/lib/sites'
import type { Site, SiteSearch, SiteSummary } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

export function AllSites() {
  const can = useCan()
  const { sites, failed } = useSites()
  const manage = can('manage')
  const add = <Link to="/settings/sites?add=" className={primary}><Plus aria-hidden className="size-3.5" />Add site</Link>
  // One site has nothing to choose from.
  if (sites?.length === 1) return <Navigate to={`/sites/${sites[0]!.id}/overview`} replace />
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="All sites">{manage && !!sites?.length && add}</Head>
      {!sites ? (
        failed ? <Blank title="This didn’t load"><button className="btn" onClick={() => void loadSites()}>Try again</button></Blank> : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : sites.length === 0 ? (
        <Blank title="No sites yet">{manage && add}</Blank>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto px-3 pb-4 max-sm:px-1">
          <table className="w-full text-left">
            <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Site</th>
                <th scope="col" className="px-3 py-2 text-right font-medium max-sm:hidden">Pages</th>
                {manage && <><th scope="col" className="px-3 py-2 text-right font-medium" title="The last 28 days, and the change from the 28 days before">Clicks, 28 days</th><th scope="col" className="px-3 py-2 text-right font-medium">Opportunities</th><th scope="col" className="px-3 py-2 font-medium max-sm:hidden">Search Console</th></>}
              </tr>
            </thead>
            <tbody>{sites.map((site) => <SiteLine key={site.id} site={site} figures={manage} />)}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}

/** Where its figures stand, in a word or two. Settings has the rest. */
function Standing({ search }: { search: SiteSearch }) {
  const to = '/settings/sites'
  if (search.state === 'connect') return <Link to={to} className="font-medium underline underline-offset-2">Connect</Link>
  if (search.problem) return <Link to={to} title={search.problem} className="font-medium text-over underline underline-offset-2">Needs attention</Link>
  if (search.importing) return <>Importing{search.days_total > 0 && <span className="block text-[12.5px] tabular-nums text-muted-foreground">{count(search.days_done)} of {plural(search.days_total, 'day')}</span>}</>
  return <>{search.period ? `Up to ${dayName(search.period.end)}` : 'No figures yet'}</>
}

function SiteLine({ site, figures }: { site: Site; figures: boolean }) {
  const [moving, setMoving] = useState(false)
  const { data, error } = useLoad(() => (figures ? api.get<SiteSummary>(`/sites/${site.id}/summary`) : Promise.resolve(null)), [site.id, figures], moving ? 10_000 : null)
  const importing = data?.search?.importing ?? false
  if (importing !== moving) setMoving(importing)
  const cell = 'px-3 py-2.5 text-right tabular-nums'
  return (
    <tr className="align-top hover:bg-muted [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]">
      <td className="px-3 py-2.5">
        <span className="flex items-center gap-2.5">
          <SiteMark site={site} size={22} />
          <span className="min-w-0">
            <Link to={`/sites/${site.id}/overview`} className="block font-medium hover:underline">{site.name}</Link>
            <span className="block wrap-anywhere text-[12.5px] text-muted-foreground">{site.home.replace(/^https?:\/\//, '').replace(/\/$/, '')}</span>
            {/* A phone has no room for the last column, so only what needs doing or is still going is said here. */}
            {data?.search && (data.search.state === 'connect' || data.search.problem || data.search.importing) && <span className="block text-[12.5px] sm:hidden"><Standing search={data.search} /></span>}
          </span>
        </span>
      </td>
      <td className={`${cell} max-sm:hidden`}>{count(site.page_count)}</td>
      {figures && (
        <>
          <td className={cell}>{data?.now ? <Figure now={data.now} before={data.before} of="clicks" /> : '–'}</td>
          <td className={cell}>{data?.opportunities ? <Link to={`/sites/${site.id}/opportunities`} aria-label={`${count(data.opportunities)} opportunities for ${site.name}`} className="hover:underline">{count(data.opportunities)}</Link> : data?.opportunities ?? '–'}</td>
          <td className="px-3 py-2.5 max-sm:hidden">{data?.search ? <Standing search={data.search} /> : error ? 'Didn’t load' : ''}</td>
        </>
      )}
    </tr>
  )
}
