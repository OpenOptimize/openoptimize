import { Notice } from '@/components/Head'
import { PerformanceChart } from '@/components/site/PerformanceChart'
import { api } from '@/lib/api'
import { useNarrow } from '@/lib/page'
import type { SharedChart, SharedView } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { narrowedTo } from './narrowed'
import { whole, type Part } from './part'
import { Failed, Notes } from './bits'

export function Chart({ view, id, from, dates }: Part) {
  const phone = useNarrow(640)
  const { data, error, fresh, reload } = useLoad(() => api.get<SharedChart>(`${from}/screens/${id}?${dates}`), [from, id, dates])
  if (error && !fresh) return <Failed error={error} reload={reload} />
  if (!data) return <p className="py-10 text-muted-foreground">Loading…</p>
  return <Drawn view={view} data={data} old={!fresh} phone={phone} />
}

/** The chart itself, for a link's screen and for a report. */
export function Drawn({ view, data, title = 'Google Search performance', hidden, old = false, phone }: { view: Pick<SharedView, 'site' | 'home' | 'measures' | 'type' | 'country' | 'device' | 'only' | 'period' | 'before'>; data: SharedChart; title?: string; hidden?: string; old?: boolean; phone: boolean }) {
  if (data.absent || !data.now) return <Notice>{data.notes.join(' ')}</Notice>
  return (
    <div className={`space-y-2 ${old ? 'opacity-60' : ''}`} aria-busy={old}>
      <PerformanceChart
        subject={{ title, hidden, site: { name: view.site, home: view.home }, about: narrowedTo(view), hiddenAbout: narrowedTo(view, true), notes: data.notes, old }}
        measures={view.measures} now={whole(data.now)} before={whole(data.before)}
        points={data.points.map((p) => ({ ...p, now: whole(p.now), before: whole(p.before) }))}
        changing={data.changing.map((d) => ({ day: d.day, ...whole(d.now) }))}
        period={view.period!} compared={view.before} height={phone ? 180 : 240}
      />
      <Notes notes={data.notes} />
    </div>
  )
}
