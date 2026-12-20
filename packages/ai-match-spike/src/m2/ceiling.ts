// The most each method family reached over every setting in grid.ts when scored on the
// whole real set, check half included. Not a fair result (it has seen every answer); it
// shows whether any setting searched could reach the bar at all. Throwaway spike code (#206).
import { metrics, type Metrics } from './cases.ts'
import { allRows, type Row } from './grid.ts'

const pct = (x: number) => (Number.isNaN(x) ? '–' : `${Math.round(100 * x)}%`)
const pr = (m: Metrics) => `${pct(m.precision)} / ${pct(m.recall)}`
const byFamily = new Map<string, Row[]>()
for (const row of allRows()) byFamily.set(row.family, [...(byFamily.get(row.family) ?? []), row])

console.log('# Over the settings searched, scored on all real drafts (unfair: tuned on the answers)\n')
console.log('| family | settings | highest precision, all (P / R) | highest precision, pages (P / R) | best recall at 90% precision on all and pages |')
console.log('|---|---|---|---|---|')
for (const [family, rows] of byFamily) {
  const scored = rows.map((r) => ({ r, all: metrics(r.cases), pages: metrics(r.cases.filter((c) => c.kind === 'page')) }))
  const valid = (m: Metrics) => (Number.isNaN(m.precision) ? -1 : m.precision)
  // Ties on precision go to the higher recall.
  const top = (key: 'all' | 'pages') => [...scored].sort((a, b) => valid(b[key]) - valid(a[key]) || b[key].recall - a[key].recall)[0][key]
  const meeting = scored.filter((s) => s.all.precision >= 0.9 && s.pages.precision >= 0.9).sort((a, b) => Math.min(b.all.recall, b.pages.recall) - Math.min(a.all.recall, a.pages.recall))[0]
  console.log(`| ${family} | ${rows.length} | ${pr(top('all'))} | ${pr(top('pages'))} | ${meeting ? `all ${pr(meeting.all)}, pages ${pr(meeting.pages)}` : 'never'} |`)
}
