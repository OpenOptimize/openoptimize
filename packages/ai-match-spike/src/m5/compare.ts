// The score against the judges, and how each part spreads (#208).
//   BLOCKS=... node --experimental-strip-types src/m5/compare.ts practice|final [first]
// "first" scores by the rules as first written, before the practice fixes.
import { saved, trial, type Part, type Ticks, type Trial } from './drafts.ts'
import { agreement, correlation, judged } from './judged.ts'
import { DEFAULT, parts, score as scored, total, type Rules, type Weights } from './score.ts'

const part = process.argv[2] as Part
const rules: Rules = process.argv[3] === 'first' ? 'first' : 'frozen'
const score = (d: Trial, t: Ticks, w: Weights = DEFAULT) => scored(d, t, w, d.facts, rules)
const all = trial(part), j = judged(part), gemini = saved(part)
const pages = all.filter((d) => d.kind === 'page')
const pct = (x: number) => (100 * x).toFixed(0)
const words = (d: Trial) => d.text.split(/\s+/).filter(Boolean).length

console.log('judges with each other, pages: correlation', correlation(pages.map((d) => j[d.id].each[0]), pages.map((d) => j[d.id].each[1])).toFixed(2))
const line = (name: string, value: (d: Trial) => number, set = pages) => {
  const v = new Map(set.map((d) => [d.id, value(d)]))
  const a = agreement(set, j, (id) => v.get(id)!)
  console.log(`  ${name.padEnd(34)} order ${a.right}/${a.pairs} = ${pct(a.right / a.pairs)}% (${a.all} pairs in all), correlation ${correlation(set.map((d) => v.get(d.id)!), set.map((d) => j[d.id].grade)).toFixed(2)}`)
}
const from = (name: string, ticks: (d: Trial) => Ticks) => {
  console.log(`\n${name}, pages`)
  line('score 60/20/20', (d) => score(d, ticks(d)).total)
  for (const g of ['coverage', 'structure', 'citability'] as const) line(`${g} alone`, (d) => score(d, ticks(d)).groups[g])
}
from("Gemini's ticks", (d) => gemini[d.id])
line('word count alone', words)
from('settled labels', (d) => d.labels)
console.log('\nwith the written drafts, Gemini\'s ticks')
line('score 60/20/20', (d) => score(d, gemini[d.id]).total, all)

console.log("\neach part on pages, Gemini's ticks: mean, share of pages at 90%+, at 10% or less; correlation with judges, with coverage; order")
const rows = pages.map((d) => parts(d, gemini[d.id], d.facts, rules))
for (const [i, p] of rows[0].entries()) {
  const v = rows.map((r) => r[i].plain).map((x) => x ?? NaN)
  const ok = v.filter((x) => !Number.isNaN(x)), at = pages.filter((_, k) => !Number.isNaN(v[k]))
  const high = ok.filter((x) => x >= 0.9).length / ok.length, low = ok.filter((x) => x <= 0.1).length / ok.length
  const by = new Map(pages.map((d, k) => [d.id, v[k]]))
  const a = agreement(at, j, (id) => by.get(id)!)
  console.log(`  ${p.id.padEnd(12)} n ${ok.length} mean ${pct(ok.reduce((x, y) => x + y, 0) / ok.length)}% high ${pct(high)}% low ${pct(low)}% ${high > 0.7 || low > 0.7 ? 'FLAT' : 'spreads'} | judges ${correlation(ok, at.map((d) => j[d.id].grade)).toFixed(2)} coverage ${correlation(ok, at.map((d) => rows[pages.indexOf(d)][0].share!)).toFixed(2)} | order ${a.right}/${a.pairs}`)
}

console.log('\nother weights, pages: pairs on one keyword whose order changes from 60/20/20')
const splits: [string, Weights][] = [['70/15/15', { coverage: 70, structure: 15, citability: 15 }], ['50/25/25', { coverage: 50, structure: 25, citability: 25 }], ['40/30/30', { coverage: 40, structure: 30, citability: 30 }]]
for (const [name, w] of splits) {
  let moved = 0, n = 0
  const gap: number[] = []
  for (const [i, a] of pages.entries()) {
    gap.push(Math.abs(total(rows[i], w).total - total(rows[i], DEFAULT).total))
    for (const [k, b] of pages.entries()) if (k > i && a.keyword === b.keyword) {
      n++
      const way = (x: Weights) => Math.sign(total(rows[i], x).total - total(rows[k], x).total)
      if (way(w) !== way(DEFAULT)) moved++
    }
  }
  console.log(`  ${name}: ${moved} of ${n}; score moves ${(gap.reduce((x, y) => x + y, 0) / gap.length).toFixed(1)} on average, ${Math.max(...gap)} at most`)
  line(name, (d) => score(d, gemini[d.id], w).total)
}
console.log('\ndraft | judges | score | groups % | parts % (facts, up front, headings, sections, alone, short, specifics) | by labels')
for (const d of [...all].sort((a, b) => j[b.id].grade - j[a.id].grade)) {
  const s = score(d, gemini[d.id])
  console.log(`  ${d.id} | ${j[d.id].grade} (${j[d.id].each}) | ${s.total} | ${Object.values(s.groups).map(pct).join(' ')} | ${s.parts.map((p) => (p.share === null ? '-' : pct(p.share))).join(' ')} | ${score(d, d.labels).total} | ${words(d)} words, contradicted ${Object.values(d.labels).filter((l) => l.label === 'contradicted').length}`)
}
