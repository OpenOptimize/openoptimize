// How the frozen settings in compare.ts were chosen: every setting in grid.ts, scored on
// the tuning half only (paint, sleep, tyre, kettle, drain), ranked by F0.5 for covered on
// all its drafts (precision counts twice as much as recall). The top setting of each
// family was frozen. Output is metrics only; m2-tune.txt is a saved run.
//
//   node --experimental-strip-types src/m2/tune.ts > m2-tune.txt
import { metrics } from './cases.ts'
import { allRows } from './grid.ts'

const pct = (x: number) => (Number.isNaN(x) ? '–' : `${Math.round(100 * x)}%`)
const f05 = (p: number, r: number) => {
  const f = (1.25 * p * r) / (0.25 * p + r)
  return Number.isFinite(f) ? f : 0
}
const byFamily = new Map<string, { f: number; line: string }[]>()
for (const row of allRows()) {
  const tune = row.cases.filter((c) => c.half === 'tune')
  const all = metrics(tune)
  const pages = metrics(tune.filter((c) => c.kind === 'page'))
  const f = f05(all.precision, all.recall)
  const line = `F0.5 ${f.toFixed(3)} | all ${pct(all.precision)} / ${pct(all.recall)} | pages ${pct(pages.precision)} / ${pct(pages.recall)} | ${row.label}`
  byFamily.set(row.family, [...(byFamily.get(row.family) ?? []), { f, line }])
}
console.log('# Tuning half only: covered precision / recall, top 5 settings per family by F0.5\n')
for (const [family, rows] of byFamily) {
  console.log(`## ${family} (${rows.length} settings)`)
  for (const r of rows.sort((a, b) => b.f - a.f).slice(0, 5)) console.log(`- ${r.line}`)
  console.log()
}
