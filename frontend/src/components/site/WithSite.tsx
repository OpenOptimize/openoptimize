import { useEffect, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'
import { keepSite, loadSites, useSites } from '@/lib/sites'
import { useSession } from '@/lib/session'
import type { Site } from '@/lib/types'
import { Blank } from './bits'

/** A site's screen, once the site is known. Drawn afresh for each site. */
export function WithSite({ children }: { children: (site: Site) => ReactNode }) {
  const { id } = useParams()
  const { can } = useSession()
  const { sites, failed } = useSites()
  const site = sites?.find((s) => s.id === id)
  useEffect(() => {
    if (site) keepSite(site.id)
  }, [site?.id])
  if (site) return children(site)
  return (
    <div className="card h-full">
      {sites || !can('see_all') ? <Blank title="That site isn’t here"><Link to={can('see_all') ? '/sites' : '/briefs'} className="btn">{can('see_all') ? 'All sites' : 'Briefs'}</Link></Blank>
        : failed ? <Blank title="This didn’t load"><button className="btn" onClick={() => void loadSites()}>Try again</button></Blank>
          : <p className="px-6 py-6 text-muted-foreground max-sm:px-4">Loading…</p>}
    </div>
  )
}
