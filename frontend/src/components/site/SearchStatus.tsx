// What someone has to know about the figures on a site screen: only when something is wrong or on its way.
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { count, daysName, plural } from '@/lib/sites'
import type { SiteSearch } from '@/lib/types'

const act = 'ml-1.5 font-semibold underline underline-offset-2'

export function SearchStatus({ search }: { search: SiteSearch | null }) {
  if (!search) return null
  if (search.state === 'connect') {
    return <Notice>Connect Search Console to see clicks, impressions and positions.<Link to="/settings/sites" className={act}>Connect</Link></Notice>
  }
  return (
    <>
      {search.problem && <Notice tone="over">{search.problem}<Link to="/settings/sites" className={act}>Open settings</Link></Notice>}
      {search.importing && (
        <div role="status">
          <div className="flex justify-between gap-2">
            <span className="font-medium">Importing from Google</span>
            {search.days_total > 0 && <span className="tabular-nums text-muted-foreground">{count(search.days_done)} of {plural(search.days_total, 'day')}</span>}
          </div>
          <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-track" role="progressbar" aria-label="Import" aria-valuemin={0} aria-valuemax={search.days_total || 1} aria-valuenow={search.days_done}>
            <div className="h-full rounded-full bg-foreground" style={{ width: `${(100 * search.days_done) / (search.days_total || 1)}%` }} />
          </div>
        </div>
      )}
      {search.state === 'waiting' && !search.problem && <Notice>No figures from Google yet.<Link to="/settings/sites" className={act}>Import them</Link></Notice>}
      {/* An import still running explains both of these. */}
      {!search.importing && search.missing && (
        <Notice>
          {search.missing.days === 1 ? `${daysName(search.missing.first, search.missing.last)} is missing` : `${plural(search.missing.days, 'day')} between ${daysName(search.missing.first, search.missing.last).replace(' to ', ' and ')} are missing`}, so figures can be too low.
          <Link to="/settings/sites" className={act}>Import again</Link>
        </Notice>
      )}
      {!search.importing && !search.missing && search.partial && <Notice>Google left some pages out, so figures can be too low.</Notice>}
    </>
  )
}
