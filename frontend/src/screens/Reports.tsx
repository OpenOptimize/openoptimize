// Every report on the site's figures, each with what it found in one line. See decision 0150.
import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { Blank, primary, SiteHead } from '@/components/site/bits'
import { SearchStatus } from '@/components/site/SearchStatus'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { RANGES } from '@/lib/days'
import { figure, queue, savedTo } from '@/lib/reports'
import { useCan } from '@/lib/session'
import type { ReportCard, ReportInfo, ReportList, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const AT_ONCE = 2
type Turn = ReturnType<typeof queue>

export function Reports() {
  const can = useCan()
  if (!can('manage')) return <div className="card h-full"><Blank title="Only owners and admins can see Reports"><Link to="/briefs" className="btn">Briefs</Link></Blank></div>
  return <WithSite>{(site) => <All key={site.id} site={site} />}</WithSite>
}

function All({ site }: { site: Site }) {
  const [moving, setMoving] = useState(false)
  const { data, error, reload } = useLoad(() => api.get<ReportList>(`/sites/${site.id}/reports`), [site.id], moving ? 10_000 : null)
  const importing = data?.search?.importing ?? false
  if (importing !== moving) setMoving(importing)
  // Not with every day that comes in: the cards would be asked for faster than they can answer.
  const held = `${data?.search?.first} ${data?.search?.last} ${importing} ${Math.floor((data?.search?.days_done ?? 0) / 28)}`
  const turn = useRef(queue(AT_ONCE)).current
  // One that needs no figures from Google can be made without them.
  const ready = !!data?.search?.period
  const made = (report: ReportInfo) => ready || !report.needs_search
  const saved = data?.saved.filter((s) => data.reports.some((r) => r.key === s.report && made(r))) ?? []
  const reports = data?.reports.filter(made) ?? []
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Reports">{ready && <span className="text-muted-foreground max-sm:w-full">Last 28 days</span>}<Link to={`/sites/${site.id}/site-reports`} className="btn max-sm:h-10">Built reports</Link></SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : reports.length === 0 && data.search?.state === 'connect' ? (
        <Blank title="See what this site’s searches say"><Link to="/settings/sites" className={primary}>Connect Search Console</Link></Blank>
      ) : (
        <div className="min-h-0 flex-1 space-y-6 overflow-auto px-6 pb-6 max-sm:px-4">
          {error && <Notice tone="over">{error.message}</Notice>}
          <SearchStatus search={data.search} />
          {saved.length > 0 && (
            <section aria-labelledby="saved-reports">
              <h2 id="saved-reports" className="mb-3 text-[15px] font-semibold">Saved</h2>
              <Grid>{saved.map((s) => <Card key={s.id} held={held} site={site} turn={turn} report={s.report} title={s.name} about={`${data.reports.find((r) => r.key === s.report)!.title}${s.range === '28' ? '' : `, ${(RANGES[s.range] ?? 'custom dates').toLowerCase()}`}`} to={savedTo(site.id, s)} asked={{ range: s.range, settings: JSON.stringify(s.settings) }} />)}</Grid>
            </section>
          )}
          {reports.length > 0 && (
            <section aria-labelledby={saved.length > 0 ? 'all-reports' : undefined} aria-label={saved.length > 0 ? undefined : 'All reports'}>
              {saved.length > 0 && <h2 id="all-reports" className="mb-3 text-[15px] font-semibold">All reports</h2>}
              <Grid>{reports.map((r) => <Card key={r.key} held={held} site={site} turn={turn} report={r.key} title={r.title} about={r.about} to={`/sites/${site.id}/reports/${r.key}`} asked={{}} />)}</Grid>
            </section>
          )}
        </div>
      )}
    </div>
  )
}

const Grid = ({ children }: { children: React.ReactNode }) => <ul className="grid gap-4 sm:grid-cols-[repeat(auto-fill,minmax(280px,1fr))]">{children}</ul>

function Card({ held, site, turn, report, title, about, to, asked }: { held: string; site: Site; turn: Turn; report: string; title: string; about: string; to: string; asked: Record<string, string> }) {
  const query = new URLSearchParams(asked).toString()
  const { data, error } = useLoad(() => turn(() => api.get<ReportCard>(`/sites/${site.id}/reports/${report}/card?${query}`)), [report, query, held])
  return (
    // The whole card opens the report, and its title is what a screen reader hears as the link.
    <li className="relative flex min-w-0 flex-col rounded-[12px] border p-4 hover:bg-muted">
      <h3 className="font-semibold"><Link to={to} className="after:absolute after:inset-0 after:rounded-[12px] wrap-anywhere">{title}</Link></h3>
      <p className="text-[12.5px] text-muted-foreground">{about}</p>
      <div className="mt-4 min-h-[68px]" aria-busy={!data && !error}>
        {data ? (
          <>
            <p className="flex flex-wrap items-baseline gap-x-2"><b className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{figure(data.value, data.kind)}</b> <span>{data.label}</span></p>
            <p className="mt-1 text-muted-foreground">{data.sentence}</p>
          </>
        ) : <p className="text-muted-foreground">{error ? error.message : 'Loading…'}</p>}
      </div>
    </li>
  )
}
