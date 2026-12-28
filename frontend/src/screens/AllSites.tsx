import { Link, Navigate } from 'react-router'
import { Plus } from 'lucide-react'
import { Head } from '@/components/Head'
import { Blank, primary, SiteMark } from '@/components/site/bits'
import { api } from '@/lib/api'
import { useCan } from '@/lib/session'
import { count, daysName, loadSites, useSites } from '@/lib/sites'
import type { SearchFigures, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

export function AllSites() {
  const can = useCan()
  const { sites, failed } = useSites()
  const manage = can('manage')
  const add = <Link to="/settings/sites?add=" className={primary}><Plus aria-hidden className="size-3.5" />Add site</Link>
  // One site has nothing to choose from.
  if (sites?.length === 1) return <Navigate to={`/sites/${sites[0]!.id}/pages`} replace />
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
                <th scope="col" className="px-3 py-2 text-right font-medium">Pages</th>
                {manage && <><th scope="col" className="px-3 py-2 text-right font-medium">Clicks</th><th scope="col" className="px-3 py-2 text-right font-medium">Impressions</th></>}
              </tr>
            </thead>
            <tbody>{sites.map((site) => <SiteLine key={site.id} site={site} figures={manage} />)}</tbody>
          </table>
          {manage && <p className="px-3 pt-2 text-[12.5px] text-muted-foreground">Clicks and impressions are for the last 28 days.</p>}
        </div>
      )}
    </div>
  )
}

function SiteLine({ site, figures }: { site: Site; figures: boolean }) {
  const { data } = useLoad(() => (figures ? api.get<SearchFigures>(`/sites/${site.id}/search-console/figures`) : Promise.resolve(null)), [site.id, figures])
  const cell = 'px-3 py-2.5 text-right tabular-nums'
  const has = data?.first && data.last
  return (
    <tr className="hover:bg-muted [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]">
      <td className="px-3 py-2.5">
        <span className="flex items-center gap-2.5">
          <SiteMark name={site.name} size={22} />
          <span className="min-w-0">
            <Link to={`/sites/${site.id}/pages`} className="block font-medium hover:underline">{site.name}</Link>
            <span className="block wrap-anywhere text-[12.5px] text-muted-foreground">{site.home.replace(/^https?:\/\//, '').replace(/\/$/, '')}</span>
          </span>
        </span>
      </td>
      <td className={cell}>{count(site.page_count)}</td>
      {figures && <><td className={cell} title={has ? daysName(data.first!, data.last!) : undefined}>{has ? count(data.clicks) : '–'}</td><td className={cell}>{has ? count(data.impressions) : '–'}</td></>}
    </tr>
  )
}
