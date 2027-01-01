// What Bing showed of a page, under Google's figures for it (decision 0183).
import { api } from '@/lib/api'
import { count, daysName, plural, shown } from '@/lib/sites'
import type { BingOnPage as Found, DayRange } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

export function BingOnPage({ site, page, period }: { site: string; page: string; period: DayRange | null }) {
  const dates = period ? `?start=${period.start}&end=${period.end}` : ''
  const { data, fresh } = useLoad(() => api.get<Found>(`/sites/${site}/bing/pages/${page}${dates}`), [site, page, dates])
  // Never the page before's figures under this one.
  const bing = fresh ? data?.bing : null
  if (!bing) return null
  return (
    <section aria-label="On Bing">
      <h3 className="font-medium">On Bing</h3>
      <p className="text-[12.5px] text-muted-foreground">{daysName(bing.start, bing.end)}</p>
      {!bing.now ? <p className="mt-1 text-muted-foreground">Bing didn’t list this page on these dates.</p> : (
        <p className="mt-1 tabular-nums">{plural(bing.now.clicks, 'click')}, {plural(bing.now.impressions, 'impression')}{bing.now.position !== null && `, position ${shown(bing.now.position, 'position')}`}</p>
      )}
      {bing.searches.length > 0 && (
        <table className="ev-table">
          <thead><tr><th scope="col">Query</th><th scope="col" className="n">Clicks</th><th scope="col" className="n">Impressions</th><th scope="col" className="n">Position</th></tr></thead>
          <tbody>{bing.searches.map((s) => <tr key={s.query}><td className="wrap-anywhere">{s.query}</td><td className="n">{count(s.now.clicks)}</td><td className="n">{count(s.now.impressions)}</td><td className="n">{shown(s.now.position, 'position')}</td></tr>)}</tbody>
        </table>
      )}
    </section>
  )
}
